"""Resumable model downloads and download presentation, without network calls."""
import io
import hashlib
import threading
from pathlib import Path
from unittest import mock
import pytest
import localspeech
from tests import test_settings_smoke as smoke

class Response(io.BytesIO):
    def __init__(self, data, offset=0, stop=None, ignore_range=False):
        super().__init__(data if ignore_range else data[offset:])
        self.status = 206 if offset and not ignore_range else 200
        self.headers = {"Content-Range": f"bytes {offset}-{len(data)-1}/{len(data)}"}
        self.stop = stop
        self.reads = 0
    def read(self, size=-1):
        data = super().read(size)
        self.reads += 1
        if self.stop and data and self.reads == 2:
            self.stop.set()
        return data

@pytest.fixture
def files():
    payloads = {name: b'{"test":true}' for name in ("config.json", "tokenizer.json", "vocabulary.txt")}
    payloads["model.bin"] = b"weights" * 100000
    rows = []
    for name, data in payloads.items():
        row = {"rfilename": name, "size": len(data), "blobId": hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest()}
        if name == "model.bin":
            row["lfs"] = {"sha256": hashlib.sha256(data).hexdigest()}
        rows.append(row)
    return payloads, rows


def test_force_redownload_keeps_verified_model_until_replacement_is_ready(tmp_path, files):
    payloads, rows = files
    root = Path(localspeech._root("large-v3-turbo", tmp_path))
    root.mkdir(parents=True)
    for name, data in payloads.items():
        (root / name).write_bytes(data)
    assert localspeech._is_installed("large-v3-turbo", tmp_path)
    calls = []
    def fetch(url, offset=0):
        name = url.split("/")[-1].split("?")[0]
        calls.append(name)
        assert (root / "model.bin").read_bytes() == payloads["model.bin"]
        return Response(payloads[name], offset)
    with mock.patch.object(localspeech, "_download_manifest", return_value=("public/model", "revision-123456789", rows)), \
         mock.patch.object(localspeech, "_download_open", side_effect=fetch):
        localspeech.download("large-v3-turbo", tmp_path, force=True)
    assert set(calls) == set(payloads)
    assert localspeech._is_installed("large-v3-turbo", tmp_path)

@pytest.mark.parametrize("ignore_range", [False, True])
def test_cancel_keeps_part_and_retry_resumes_or_restarts_safely(tmp_path, files, ignore_range):
    payloads, rows = files
    stop = threading.Event()
    def first(url, offset=0):
        name = url.split("/")[-1].split("?")[0]
        return Response(payloads[name], offset, stop if name == "model.bin" else None)
    with mock.patch.object(localspeech, "_download_manifest", return_value=("public/model", "revision-123456789", rows)), \
         mock.patch.object(localspeech, "_download_open", side_effect=first):
        with pytest.raises(localspeech.Cancelled):
            localspeech.download("large-v3-turbo", tmp_path, should_stop=stop.is_set)
    assert not localspeech.state("large-v3-turbo", tmp_path).installed
    parts = list(Path(localspeech._root("large-v3-turbo", tmp_path)).glob("model.bin.*.part"))
    assert len(parts) == 1 and parts[0].stat().st_size > 0
    offsets = []
    progress = []
    def retry(url, offset=0):
        name = url.split("/")[-1].split("?")[0]
        offsets.append(offset)
        return Response(payloads[name], offset, ignore_range=ignore_range)
    with mock.patch.object(localspeech, "_download_manifest", return_value=("public/model", "revision-123456789", rows)), \
         mock.patch.object(localspeech, "_download_open", side_effect=retry):
        localspeech.download("large-v3-turbo", tmp_path, on_progress=progress.append)
    assert offsets[0] > 0
    assert localspeech.state("large-v3-turbo", tmp_path).installed
    assert progress[-1].phase == "complete"
    assert progress[-1].completed == progress[-1].total
    assert not parts[0].exists()


def test_bad_checksum_is_not_committed_as_installed(tmp_path, files):
    payloads, rows = files
    def corrupt(url, offset=0):
        name = url.split("/")[-1].split("?")[0]
        data = payloads[name]
        return Response(b"x" * len(data) if name == "model.bin" else data, offset)
    with mock.patch.object(localspeech, "_download_manifest", return_value=("public/model", "revision", rows)), \
         mock.patch.object(localspeech, "_download_open", side_effect=corrupt), \
         mock.patch.object(localspeech.time, "sleep"):
        with pytest.raises(localspeech.LocalSpeechError, match="checksum"):
            localspeech.download("large-v3-turbo", tmp_path)
    assert not localspeech.state("large-v3-turbo", tmp_path).installed
    assert not Path(localspeech._root("large-v3-turbo", tmp_path), "model.bin").exists()


def test_failure_message_is_preserved_and_progress_is_displayed():
    smoke.TestSettingsSmoke.setUpClass()
    fixture = smoke.TestSettingsSmoke()
    fixture.setUp()
    window = fixture.window
    try:
        window.transcribe_engine.setCurrentIndex(
            window.transcribe_engine.findData("local"))
        window._download_name = "large-v3-turbo"
        window._on_local_download_progress(localspeech.DownloadProgress("large-v3-turbo", 50, 100, 10, 5, "model.bin"))
        assert window.download_bar.value() == 500
        assert "model.bin" in window.download_file.text()
        window.download_cancel.click()
        assert window._download_stop.is_set()
        window._download_stop.clear()
        window._on_local_download_done("large-v3-turbo", "network detail")
        fixture.wait_local_inspection()
        assert "network detail" in window.local_status.text()
        assert window.local_download_button.isEnabled()
        window._download_name = "large-v3-turbo"
        window._on_local_download_done("large-v3-turbo", "")
        assert window.download_bar.value() == 1000
        assert window._download_name is None
    finally:
        fixture.tearDown()


def test_successful_download_clears_stale_cuda_verdict():
    smoke.TestSettingsSmoke.setUpClass()
    fixture = smoke.TestSettingsSmoke()
    fixture.setUp()
    window = fixture.window
    try:
        window.transcribe_engine.setCurrentIndex(
            window.transcribe_engine.findData("local"))
        window.conf._cuda_failure = localspeech.CudaUnavailable("old")
        window.conf._cuda_failure_device = "cuda"
        localspeech._cuda_failed = True
        window._download_name = "large-v3-turbo"
        window._on_local_download_done("large-v3-turbo", "")
        assert not hasattr(window.conf, "_cuda_failure")
        assert not hasattr(window.conf, "_cuda_failure_device")
        assert localspeech._cuda_failed is False
    finally:
        fixture.tearDown()


def test_engine_refresh_clears_stale_cuda_verdict():
    smoke.TestSettingsSmoke.setUpClass()
    fixture = smoke.TestSettingsSmoke()
    fixture.setUp()
    window = fixture.window
    try:
        window.conf._cuda_failure = localspeech.CudaUnavailable("old")
        window.conf._cuda_failure_device = "vulkan"
        localspeech._cuda_failed = True
        window._refresh_engine_inspection()
        fixture.wait_local_inspection()
        assert not hasattr(window.conf, "_cuda_failure")
        assert not hasattr(window.conf, "_cuda_failure_device")
        assert localspeech._cuda_failed is False
    finally:
        fixture.tearDown()


def test_save_clears_stale_verdict_only_when_engine_selection_changed():
    smoke.TestSettingsSmoke.setUpClass()
    fixture = smoke.TestSettingsSmoke()
    fixture.setUp()
    window = fixture.window
    try:
        assert window._save()
        window.conf._cuda_failure = localspeech.CudaUnavailable("old")
        window.conf._cuda_failure_device = window.conf["local_stt_device"]
        assert window._save()
        assert hasattr(window.conf, "_cuda_failure")
        window.local_stt_device.setCurrentIndex(
            (window.local_stt_device.currentIndex() + 1)
            % window.local_stt_device.count())
        assert window._save()
        assert not hasattr(window.conf, "_cuda_failure")
        assert not hasattr(window.conf, "_cuda_failure_device")
    finally:
        fixture.tearDown()
