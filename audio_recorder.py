"""Standalone audio recorder (microphone, system audio, or both) with pause."""

from __future__ import annotations

import array
import contextlib
import logging
import os
import pathlib
import queue
import subprocess
import tempfile
import threading
import time
import wave
from datetime import datetime

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

import audio
import config as cfg
import ffmpeg_path
from audio_capture import AudioCapture
from i18n import t

_log = logging.getLogger("wordarc.audio_recorder")

AUDIO_FORMATS = ("wav", "mp3", "opus")
AUDIO_SOURCES = ("mic", "system", "both")


def default_audio_dir(conf=None) -> pathlib.Path:
    custom = str((conf or {}).get("audio_record_directory", "") or "").strip()
    root = pathlib.Path(custom) if custom else pathlib.Path(cfg.AUDIO_RECORDINGS_DIR)
    root.mkdir(parents=True, exist_ok=True)
    return root


def list_recordings(directory: str | os.PathLike | None = None) -> list[dict]:
    """Return recorded audio files sorted newest first."""
    folder = pathlib.Path(directory) if directory else pathlib.Path(cfg.AUDIO_RECORDINGS_DIR)
    if not folder.is_dir():
        return []
    rows = []
    for entry in folder.iterdir():
        if not entry.is_file():
            continue
        if entry.suffix.lower() not in (".wav", ".mp3", ".opus", ".m4a", ".ogg"):
            continue
        try:
            st = entry.stat()
        except OSError:
            continue
        rows.append({
            "path": str(entry),
            "name": entry.name,
            "size": st.st_size,
            "mtime": st.st_mtime,
        })
    rows.sort(key=lambda r: r["mtime"], reverse=True)
    return rows


def publish_recording(source: str, target_path: str, overwrite: bool = False) -> str:
    if overwrite:
        os.replace(source, target_path)
        return str(target_path)

    target = pathlib.Path(target_path)
    candidate = target
    number = 2
    while True:
        try:
            with candidate.open("xb"):
                pass
        except FileExistsError:
            candidate = target.with_name(f"{target.stem}_{number}{target.suffix}")
            number += 1
        else:
            break
    try:
        os.replace(source, candidate)
    except OSError:
        with contextlib.suppress(OSError):
            candidate.unlink(missing_ok=True)
        raise
    return str(candidate)


def transcode_wav(wav_path: str, target_path: str, output_format: str,
                  *, overwrite: bool = True) -> str:
    """Convert a recorded WAV file to mp3 or opus using bundled ffmpeg."""
    fmt = (output_format or "wav").lower()
    if fmt == "wav":
        return publish_recording(wav_path, target_path, overwrite)
    exe = ffmpeg_path.ffmpeg()
    if fmt == "mp3":
        codec = ["-codec:a", "libmp3lame", "-b:a", "192k"]
    elif fmt == "opus":
        codec = ["-codec:a", "libopus", "-b:a", "96k"]
    else:
        raise ValueError(f"Unsupported audio format: {output_format}")
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    fd, encoded = tempfile.mkstemp(prefix="wordarc-encode-", suffix=f".{fmt}",
                                    dir=pathlib.Path(target_path).parent)
    os.close(fd)
    try:
        cmd = [exe, "-y", "-hide_banner", "-loglevel", "error", "-i", wav_path, *codec, encoded]
        proc = subprocess.run(
            cmd,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
            creationflags=creationflags,
        )
        if proc.returncode != 0 or os.path.getsize(encoded) == 0:
            raise OSError((proc.stderr or proc.stdout or f"ffmpeg exited {proc.returncode}").strip())
        return publish_recording(encoded, target_path, overwrite)
    finally:
        with contextlib.suppress(OSError):
            pathlib.Path(encoded).unlink(missing_ok=True)


class AudioRecorder(QObject):
    """Record microphone, system loopback, or mixed stereo into WAV/MP3/Opus."""

    levels = pyqtSignal(float, float)
    elapsed = pyqtSignal(float)
    paused_changed = pyqtSignal(bool)
    stopped = pyqtSignal(str, float)
    failed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._mic_stream = None
        self._sys_stream = None
        self._wav = None
        self._temp_wav_path = ""
        self._target_path = ""
        self._explicit_target = False
        self._format = "wav"
        self._source = "mic"
        self._frames = 0
        self._q: queue.Queue = queue.Queue(maxsize=256)
        self._stopped_evt = threading.Event()
        self._stop_complete = threading.Event()
        self._stop_complete.set()
        self._paused = False
        self._pause_epoch = 0
        self._cancelled = False
        self._error_reported = False
        self._error_lock = threading.Lock()
        self._writer_thread = None
        self._elapsed_base = 0.0
        self._segment_started = 0.0
        self._ticker = QTimer(self)
        self._ticker.setInterval(200)
        self._ticker.timeout.connect(self._emit_elapsed)

    @property
    def active(self) -> bool:
        return self._mic_stream is not None or self._sys_stream is not None

    @property
    def paused(self) -> bool:
        return self._paused

    def elapsed_seconds(self) -> float:
        if not self.active:
            return self._elapsed_base
        if self._paused:
            return self._elapsed_base
        return self._elapsed_base + max(0.0, time.monotonic() - self._segment_started)

    def _emit_elapsed(self) -> None:
        if self.active:
            self.elapsed.emit(self.elapsed_seconds())

    def start(
        self,
        source: str = "mic",
        mic_target: str = "",
        system_target: str = "",
        output_format: str = "wav",
        output_dir: str | os.PathLike | None = None,
        target_path: str = "",
    ) -> bool:
        if self.active or not self._stop_complete.is_set():
            return False
        src = source if source in AUDIO_SOURCES else "mic"
        fmt = (output_format or "wav").lower()
        if fmt not in AUDIO_FORMATS:
            fmt = "wav"

        try:
            if target_path:
                dest = pathlib.Path(target_path)
            else:
                folder = pathlib.Path(output_dir) if output_dir else default_audio_dir()
                stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                dest = folder / f"audio_{stamp}.{fmt}"
            dest.parent.mkdir(parents=True, exist_ok=True)
            fd, temp_wav = tempfile.mkstemp(prefix="wordarc-rec-", suffix=".wav",
                                             dir=dest.parent)
            os.close(fd)
        except OSError as exc:
            self.failed.emit(t("Could not start audio recording: {error}", error=exc))
            return False

        self._source = src
        self._format = fmt
        self._target_path = str(dest)
        self._explicit_target = bool(target_path)
        self._temp_wav_path = temp_wav
        self._frames = 0
        self._paused = False
        self._pause_epoch = 0
        self._cancelled = False
        self._error_reported = False
        self._stopped_evt.clear()
        self._q = queue.Queue(maxsize=256)
        self._elapsed_base = 0.0

        channels = 2 if src == "both" else 1
        try:
            self._wav = wave.open(temp_wav, "wb")
            self._wav.setnchannels(channels)
            self._wav.setsampwidth(audio.SAMPLE_WIDTH)
            self._wav.setframerate(audio.RATE)
        except (OSError, wave.Error) as exc:
            self._cleanup_wav()
            self._unlink(temp_wav)
            self.failed.emit(t("Could not start audio recording: {error}", error=exc))
            return False

        want_mic = src in ("mic", "both")
        want_sys = src in ("system", "both")

        if want_mic:
            mic_dev = audio._match_input_device(mic_target)
            try:
                self._mic_stream = audio._open_portaudio_stream(
                    samplerate=audio.RATE,
                    channels=1,
                    dtype="int16",
                    blocksize=audio.CHUNK_FRAMES,
                    device=mic_dev,
                    callback=self._mic_cb,
                )
            except Exception as exc:
                if mic_target:
                    try:
                        self._mic_stream = audio._open_portaudio_stream(
                            samplerate=audio.RATE,
                            channels=1,
                            dtype="int16",
                            blocksize=audio.CHUNK_FRAMES,
                            device=None,
                            callback=self._mic_cb,
                        )
                    except Exception as fb_exc:
                        exc = fb_exc
                if self._mic_stream is None:
                    self._cleanup_wav()
                    self._unlink(temp_wav)
                    self.failed.emit(t("Could not open the microphone: {error}", error=exc))
                    return False

        if want_sys:
            sys_dev = audio._match_loopback_device(system_target) if system_target else None
            if sys_dev is not None:
                try:
                    self._sys_stream = audio._open_portaudio_stream(
                        samplerate=audio.RATE,
                        channels=1,
                        dtype="int16",
                        blocksize=audio.CHUNK_FRAMES,
                        device=sys_dev,
                        callback=self._sys_cb,
                    )
                except Exception:
                    self._sys_stream = None
            if self._sys_stream is None:
                try:
                    self._sys_stream = AudioCapture(audio.RATE, audio.CHUNK_FRAMES).open_loopback(
                        self._fallback_sys_cb, system_target
                    )
                except Exception:
                    self._sys_stream = None
            if self._sys_stream is None:
                audio._close_stream(self._mic_stream)
                self._mic_stream = None
                self._cleanup_wav()
                self._unlink(temp_wav)
                self.failed.emit(t("Could not start the system loopback"))
                return False

        self._segment_started = time.monotonic()
        self._writer_thread = threading.Thread(target=self._writer, daemon=True, name="wordarc-audio-rec")
        self._writer_thread.start()
        self._ticker.start()
        self.paused_changed.emit(False)
        return True

    def pause(self) -> None:
        if not self.active or self._paused:
            return
        self._elapsed_base += max(0.0, time.monotonic() - self._segment_started)
        self._paused = True
        self._pause_epoch += 1
        self.paused_changed.emit(True)

    def resume(self) -> None:
        if not self.active or not self._paused:
            return
        self._segment_started = time.monotonic()
        self._paused = False
        self.paused_changed.emit(False)

    def toggle_pause(self) -> None:
        if self._paused:
            self.resume()
        else:
            self.pause()

    def _mic_cb(self, indata, frames, time_info, status):
        if status:
            self._report_error()
            return
        if self._paused:
            self.levels.emit(0.0, 0.0)
            return
        b = indata.tobytes()
        peak, _ = audio._peak_rms(b)
        self._enqueue("m", b, peak)

    def _sys_cb(self, indata, frames, time_info, status):
        if status:
            self._report_error()
            return
        if self._paused:
            return
        b = indata.tobytes()
        self._enqueue("s", b, audio._peak_only(b))

    def _fallback_sys_cb(self, data, error=None):
        if error is not None or data is None:
            self._report_error()
            return
        if self._paused:
            return
        self._enqueue("s", data, audio._peak_only(data))

    def _enqueue(self, channel: str, data: bytes, peak: float) -> None:
        try:
            self._q.put_nowait((channel, data, peak, self._pause_epoch))
        except queue.Full:
            self._report_error()

    def _report_error(self) -> None:
        with self._error_lock:
            if self._error_reported or self._stopped_evt.is_set():
                return
            self._error_reported = True
        self.failed.emit(t("The sound device stopped responding."))

    def _writer(self) -> None:
        pending_m, pending_s = b"", b""
        last_m, last_s = 0.0, 0.0
        wav = self._wav
        src = self._source
        try:
            while not self._stopped_evt.is_set() or not self._q.empty():
                draining = self._stopped_evt.is_set()
                try:
                    which, b, peak, epoch = self._q.get_nowait() if draining else self._q.get(timeout=0.1)
                except queue.Empty:
                    if draining:
                        break
                    continue
                if epoch != self._pause_epoch and self._paused:
                    continue
                if which == "m":
                    pending_m += b
                    last_m = peak
                else:
                    pending_s += b
                    last_s = peak

                if src == "mic":
                    n = len(pending_m) & ~1
                    if n:
                        wav.writeframes(pending_m[:n])
                        self._frames += n // 2
                        pending_m = pending_m[n:]
                        self.levels.emit(last_m, 0.0)
                elif src == "system":
                    n = len(pending_s) & ~1
                    if n:
                        wav.writeframes(pending_s[:n])
                        self._frames += n // 2
                        pending_s = pending_s[n:]
                        self.levels.emit(0.0, last_s)
                else:
                    n = min(len(pending_m), len(pending_s)) & ~1
                    if n:
                        left = array.array("h"); left.frombytes(pending_m[:n])
                        right = array.array("h"); right.frombytes(pending_s[:n])
                        stereo = array.array("h", bytes(len(left) * 4))
                        stereo[0::2] = left
                        stereo[1::2] = right
                        wav.writeframes(stereo.tobytes())
                        self._frames += n // 2
                        pending_m = pending_m[n:]
                        pending_s = pending_s[n:]
                        self.levels.emit(last_m, last_s)
        except Exception as exc:
            _log.warning("audio recorder writer error: %s", exc)
            self._report_error()

    def _cleanup_wav(self) -> None:
        if self._wav is not None:
            try:
                self._wav.close()
            except Exception:
                pass
            self._wav = None

    @staticmethod
    def _unlink(path: str) -> None:
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass

    def cancel(self, *, wait: bool = False) -> None:
        self._cancelled = True
        self.stop(wait=wait)

    def stop(self, *, wait: bool = False) -> None:
        if self._stopped_evt.is_set():
            if wait:
                self._stop_complete.wait()
            return
        self._ticker.stop()
        if not self._paused and self.active:
            self._elapsed_base += max(0.0, time.monotonic() - self._segment_started)
        self._paused = False
        self._stop_complete.clear()
        mic, self._mic_stream = self._mic_stream, None
        sys_stream, self._sys_stream = self._sys_stream, None
        audio._close_stream(mic)
        audio._close_stream(sys_stream)
        self._stopped_evt.set()
        writer = self._writer_thread
        if writer is not None:
            writer.join(timeout=None if wait else 0.2)
            if writer.is_alive():
                threading.Thread(target=self._finish_after_writer, args=(writer,), daemon=True).start()
                return
        self._finish_recording()

    def _finish_after_writer(self, writer: threading.Thread) -> None:
        writer.join()
        self._finish_recording()

    def wait_for_stop(self, timeout: float | None = None) -> bool:
        return self._stop_complete.wait(timeout)

    def _finish_recording(self) -> None:
        try:
            self._cleanup_wav()
            if self._cancelled:
                self._unlink(self._temp_wav_path)
                return
            if self._frames <= 0:
                self._unlink(self._temp_wav_path)
                if not self._error_reported:
                    self.failed.emit(t("Recording too short, no audio captured."))
                return
            duration = self._frames / float(audio.RATE)
            target = self._target_path
            fmt = self._format
            try:
                target = transcode_wav(self._temp_wav_path, target, fmt,
                                       overwrite=self._explicit_target)
            except Exception as exc:
                # Never throw away the user's audio if transcoding fails: fall back to WAV.
                _log.warning("audio transcode failed (%s); keeping WAV", exc)
                fallback = str(pathlib.Path(target).with_suffix(".wav"))
                try:
                    target = publish_recording(self._temp_wav_path, fallback)
                except OSError as save_error:
                    # Expose the original file for recovery even if the destination
                    # became unavailable after recording started.
                    self.failed.emit(f"{t('Audio recording')}: {save_error}\n"
                                     + t("Saved: {path}", path=self._temp_wav_path))
                    return
            else:
                if fmt != "wav":
                    self._unlink(self._temp_wav_path)
            self.stopped.emit(target, duration)
        finally:
            self._writer_thread = None
            self._stop_complete.set()
