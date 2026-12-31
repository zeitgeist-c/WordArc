"""Bundled TinyASR Turkish-only speech engine, run in a cancellable subprocess.

TinyASR runs strictly offline on CPU using the ~35 MB INT4 Zipformer pack
(``tr-az.tzf``) plus ``silero_vad.onnx`` shipped inside the bundle (no user
download, zero Python ML deps). Only Turkish (``tr`` or ``auto``) is accepted;
other languages fail loudly with an actionable message so non-Turkish audio is
never silently decoded with the Turkish acoustic model.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import tempfile
import time
import wave
from pathlib import Path

from brand import resource_path
from i18n import t

_log = logging.getLogger("wordarc.tinyasr")

MODEL_NAME = "tinyasr-tr"
EXE_FILE = "wordarc-tinyasr.exe"
MODEL_FILE = "tr-az.tzf"
VAD_FILE = "silero_vad.onnx"
REQUIRED_FILES = (EXE_FILE, MODEL_FILE, VAD_FILE)
SUPPORTED_LANGUAGES = ("tr",)


class TinyAsrError(Exception):
    """Subprocess, asset or language validation error; audio stays local."""


def bundle_dir() -> Path:
    return resource_path("models", "tinyasr-tr")


def _source_vendor_dir() -> Path:
    return Path(__file__).resolve().parent / "tools" / "vendor" / "tinyasr-tr"


def resolve_dir() -> Path:
    bundled = bundle_dir()
    if _ready_at(bundled):
        return bundled
    vendor = _source_vendor_dir()
    if _ready_at(vendor):
        return vendor
    return bundled


def _ready_at(root: Path) -> bool:
    try:
        return all((root / name).is_file() and (root / name).stat().st_size > 0
                   for name in REQUIRED_FILES)
    except OSError:
        return False


def installed() -> bool:
    return _ready_at(resolve_dir())


def bundled_size() -> int:
    root = resolve_dir()
    total = 0
    for name in REQUIRED_FILES:
        try:
            total += (root / name).stat().st_size
        except OSError:
            pass
    return total


def normalize_language(language: str | None) -> str:
    """Only Turkish is supported; empty/'auto' explicitly selects Turkish."""
    code = (language or "").strip().lower().replace("_", "-")
    if code in ("", "auto", "tr", "tr-tr"):
        return "tr"
    raise TinyAsrError(t(
        "TinyASR only supports Turkish. Choose Turkish in Speech language, "
        "or switch the local model to Whisper large-v3-turbo."))


def error_details(diagnostics: str, returncode: int) -> str:
    """Keep only explicit error lines; never leak transcript text."""
    lines = [line.strip() for line in diagnostics.splitlines()
             if line.strip().lower().startswith("error:")]
    return "\n".join(lines[-4:])[-800:] or f"TinyASR exit code: {returncode}"


def _parse_progress(line: str, on_progress) -> None:
    if on_progress is None or not line.startswith("progress "):
        return
    parts = line.split()
    if len(parts) != 3:
        return
    try:
        pos = float(parts[1])
        total = float(parts[2])
    except ValueError:
        return
    if total > 0:
        on_progress(min(total, max(0.0, pos)), total)


def transcribe(wav_path, language="", prompt="", should_stop=None,
               with_segments=False, on_progress=None, threads=None):
    """Transcribe a 16 kHz, 16-bit WAV file with the bundled Turkish TinyASR model."""
    import localspeech as stt

    stt._check_cancelled(should_stop)
    try:
        lang = normalize_language(language)
    except TinyAsrError as exc:
        raise stt.LocalSpeechError(str(exc)) from exc
    root = resolve_dir()
    if not _ready_at(root):
        raise stt.LocalSpeechError(t(
            "The built-in TinyASR Turkish model is missing. Reinstall WordArc to get it back."))
    try:
        with wave.open(str(wav_path), "rb") as wav:
            if wav.getnframes() == 0:
                raise stt.LocalSpeechError(t("The recording was empty."))
            rate, width = wav.getframerate(), wav.getsampwidth()
            if (rate, width) != (stt.RATE, 2):
                raise stt.LocalSpeechError(t(
                    "The local model reads {rate} kHz, 16-bit audio.", rate=16))
    except stt.LocalSpeechError:
        raise
    except (OSError, wave.Error) as exc:
        raise stt.LocalSpeechError(t("Local transcription failed: {error}", error=exc)) from exc

    exe = root / EXE_FILE
    model = root / MODEL_FILE
    vad = root / VAD_FILE
    worker_threads = max(1, int(threads or min(stt.THREADS, os.cpu_count() or 4)))
    env = dict(os.environ)
    env["PATH"] = os.path.join(env.get("SystemRoot", "C:\\Windows"), "System32")
    options = dict(env=env, cwd=str(root),
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    with tempfile.TemporaryDirectory(prefix="wordarc-tinyasr-") as scratch:
        out_path = Path(scratch) / "result.json"
        log_path = Path(scratch) / "tinyasr.log"
        args = [
            str(exe),
            "--model", str(model),
            "--vad", str(vad),
            "--wav", str(wav_path),
            "--out", str(out_path),
            "--lang", lang,
            "--threads", str(worker_threads),
        ]
        clean_prompt = (prompt or "").strip()
        if clean_prompt:
            prompt_path = Path(scratch) / "prompt.txt"
            prompt_path.write_text(clean_prompt, encoding="utf-8")
            args.extend(["--prompt-file", str(prompt_path)])

        started = time.monotonic()
        try:
            with open(log_path, "w+b") as log:
                process = subprocess.Popen(args, stdout=subprocess.DEVNULL,
                                           stderr=log, **options)
                read_pos = 0
                try:
                    while process.poll() is None:
                        stt._check_cancelled(should_stop)
                        if on_progress is not None:
                            log.flush()
                            log.seek(read_pos)
                            chunk = log.read()
                            if chunk:
                                complete = chunk.rfind(b"\n")
                                if complete >= 0:
                                    read_pos += complete + 1
                                    for line in chunk[:complete].decode("utf-8", "replace").splitlines():
                                        _parse_progress(line, on_progress)
                        time.sleep(0.05)
                finally:
                    if process.poll() is None:
                        process.kill()
                        process.wait(timeout=10)
                log.seek(0)
                diagnostics = log.read().decode("utf-8", "replace")
            if process.returncode:
                raise stt.LocalSpeechError(t(
                    "Local transcription failed: {error}",
                    error=error_details(diagnostics, process.returncode)))
            payload = json.loads(out_path.read_text(encoding="utf-8"))
            segments = [
                (float(row["start"]), float(row["end"]), str(row["text"]).strip())
                for row in payload.get("segments", [])
                if str(row.get("text", "")).strip()
            ]
            if on_progress is not None:
                for line in diagnostics.splitlines():
                    _parse_progress(line, on_progress)
            _log.info("local speech: tinyasr-tr, lang=%s, threads=%d, elapsed=%.2fs",
                      lang, worker_threads, time.monotonic() - started)
            return segments if with_segments else " ".join(row[2] for row in segments).strip()
        except stt.Cancelled:
            raise
        except stt.LocalSpeechError:
            raise
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise stt.LocalSpeechError(t("Local transcription failed: {error}", error=exc)) from exc
