"""TinyASR Turkish-only bundled STT contracts and legacy model migration."""
import json
import os
import wave
from pathlib import Path
from unittest import mock

import pytest

import config as cfg
import localspeech as stt
import tinyasr_speech as tiny
import tools.build_tinyasr as tiny_build


def _write_wav(path, seconds=0.5, rate=16000, width=2, channels=1):
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(width)
        wav.setframerate(rate)
        wav.writeframes(b"\x00" * (int(seconds * rate) * width * channels))
    return path


def test_payload_manifest_matches_vendored_turkish_only_files():
    assert tiny_build.verify()
    assert tiny.installed()
    assert tiny.bundled_size() > 35_000_000
    assert tiny.bundled_size() < 45_000_000
    names = {p.name for p in tiny_build.DEST.iterdir() if p.is_file()}
    assert names == {"wordarc-tinyasr.exe", "tr-az.tzf", "silero_vad.onnx", "LICENSE", "manifest.json"}


def test_language_guard_accepts_only_turkish_and_auto():
    assert tiny.normalize_language("") == "tr"
    assert tiny.normalize_language("auto") == "tr"
    assert tiny.normalize_language("tr") == "tr"
    assert tiny.normalize_language("tr-TR") == "tr"
    for rejected in ("en", "de", "fr", "es", "ar"):
        with pytest.raises(tiny.TinyAsrError, match="Turkish"):
            tiny.normalize_language(rejected)


def test_localspeech_routes_builtin_tinyasr_without_download_or_remove(tmp_path):
    assert stt.is_builtin("tinyasr-tr")
    assert stt.default_model() == "large-v3-turbo"
    assert stt.model_names() == ["large-v3-turbo", "tinyasr-tr"]
    assert stt.remove("tinyasr-tr", tmp_path) is False
    assert stt.download("tinyasr-tr", tmp_path) == tiny.bundled_size()
    assert stt.installed_size(tmp_path) == 0
    with pytest.raises(stt.LocalSpeechError, match="isolated"):
        stt.engine("tinyasr-tr", tmp_path)
    with mock.patch.object(tiny, "transcribe", return_value="merhaba") as run:
        assert stt.transcribe("tinyasr-tr", "sample.wav", "tr", "WordArc") == "merhaba"
    assert run.call_args.kwargs["language"] == "tr"
    assert run.call_args.kwargs["prompt"] == "WordArc"


def test_transcribe_rejects_non_turkish_and_bad_wav_without_spawning(tmp_path):
    wav = _write_wav(tmp_path / "ok.wav")
    with mock.patch.object(tiny.subprocess, "Popen") as popen:
        with pytest.raises(stt.LocalSpeechError, match="Turkish"):
            tiny.transcribe(wav, language="en")
        bad = _write_wav(tmp_path / "bad.wav", rate=8000)
        with pytest.raises(stt.LocalSpeechError, match="16 kHz"):
            tiny.transcribe(bad, language="tr")
        empty = _write_wav(tmp_path / "empty.wav", seconds=0)
        with pytest.raises(stt.LocalSpeechError, match="empty"):
            tiny.transcribe(empty, language="tr")
    popen.assert_not_called()


def test_cancel_kills_and_reaps_tinyasr_process(tmp_path):
    wav = _write_wav(tmp_path / "ok.wav")
    calls = iter([False, True])
    process = mock.Mock(poll=lambda: None)
    with mock.patch.object(tiny.subprocess, "Popen", return_value=process):
        with pytest.raises(stt.Cancelled):
            tiny.transcribe(wav, language="tr", should_stop=lambda: next(calls))
    process.kill.assert_called_once()
    process.wait.assert_called_once()


def test_error_details_never_leak_transcript_text():
    logs = "gizli toplantı metni\nprogress 1.0 2.0\nerror: bad model\n"
    details = tiny.error_details(logs, 2)
    assert "gizli toplantı" not in details
    assert "bad model" in details


def test_legacy_base_and_small_config_migrate_to_turbo(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(cfg, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(cfg.credential_store, "read", lambda *args: "")
    monkeypatch.setattr(cfg.credential_store, "read_all", lambda *args: [])
    for old_model in ("base", "small", ""):
        cfg.CONFIG_FILE.write_text(json.dumps({"local_stt_model": old_model}), encoding="utf-8")
        assert cfg.Config()["local_stt_model"] == "large-v3-turbo"
    cfg.CONFIG_FILE.write_text(json.dumps({"local_stt_model": "tinyasr-tr"}), encoding="utf-8")
    assert cfg.Config()["local_stt_model"] == "tinyasr-tr"


def test_tinyasr_transcribes_real_turkish_wav_if_fixture_exists():
    wav = Path(os.environ.get("WA_TINYASR_TEST_WAV", ""))
    if not wav.is_file():
        pytest.skip("set WA_TINYASR_TEST_WAV to a 16 kHz Turkish WAV to run this")
    progress = []
    segs = tiny.transcribe(
        wav,
        language="tr",
        prompt="WordArc",
        with_segments=True,
        on_progress=lambda pos, total: progress.append((pos, total)),
    )
    assert segs
    text = " ".join(s[2] for s in segs)
    assert "İstanbul" in text
    assert "İbrahim" in text
    assert progress and progress[-1][0] == pytest.approx(progress[-1][1], rel=0.01)
