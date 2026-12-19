import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
from uuid import uuid4

import pytest

from update_session_cleanup import prune_completed_session_helpers


pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows handle disposal")
DAY = 24 * 60 * 60
HELPER_BYTES = b"temporary helper"
HELPER_DIGEST = hashlib.sha256(HELPER_BYTES).hexdigest()


def _session(data, now, *, age=14 * DAY, stage="complete", legacy=False):
    folder = data / "updates" / "sessions" / uuid4().hex
    folder.mkdir(parents=True)
    version = "0.14.2"
    exe = str(data / "installed" / "WordArc.exe")
    job = dict(schema=1, id=folder.name, version=version, new_exe=exe)
    if not legacy:
        job["helper_sha256"] = HELPER_DIGEST
    files = {
        "job.json": json.dumps(job),
        "status.json": json.dumps(dict(stage=stage, version=version)),
        "started.json": json.dumps(dict(version=version, exe=exe, pid=42)),
        "health.json": json.dumps(dict(ok=True, version=version)),
        "installer.ready": "",
        "setup.log": "installer log",
        "WordArcUpdate.exe": "temporary helper",
    }
    for name, contents in files.items():
        (folder / name).write_text(contents, encoding="utf-8")
        os.utime(folder / name, (now - age, now - age))
    os.utime(folder, (now - age, now - age))
    return folder


def test_prunes_only_helper_and_keeps_diagnostics(tmp_path):
    now = time.time()
    folder = _session(tmp_path, now)
    other_file = tmp_path / "recording.wav"
    other_file.write_bytes(b"keep")
    before = {p.name: p.read_bytes() for p in folder.iterdir() if p.suffix != ".exe"}
    assert prune_completed_session_helpers(tmp_path, now=now) == 1
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before
    assert other_file.read_bytes() == b"keep"
    assert prune_completed_session_helpers(tmp_path, now=now) == 0


@pytest.mark.parametrize("condition", ["failed", "installing", "recent", "unowned-name",
                                       "wrong-id", "unknown-file", "rollback", "invalid-json",
                                       "bad-health", "missing-ready", "recent-member", "hardlink"])
def test_retains_ambiguous_or_in_use_session(tmp_path, condition):
    now = time.time()
    folder = _session(tmp_path, now, age=DAY if condition == "recent" else 14 * DAY,
                      stage=condition if condition in ("failed", "installing") else "complete")
    if condition == "unowned-name":
        folder = folder.rename(folder.with_name("another-folder"))
    elif condition in ("wrong-id", "invalid-json", "bad-health"):
        name, value = {
            "wrong-id": ("job.json", '{"schema": 1, "id": "mismatch"}'),
            "invalid-json": ("status.json", "[]"),
            "bad-health": ("health.json", '{"ok": false, "version": "0.14.2"}'),
        }[condition]
        (folder / name).write_text(value, encoding="utf-8")
        os.utime(folder / name, (now - 14 * DAY, now - 14 * DAY))
    elif condition == "missing-ready":
        (folder / "installer.ready").unlink()
    elif condition == "unknown-file":
        (folder / "notes.txt").touch()
    elif condition == "rollback":
        (folder / "previous").mkdir()
    elif condition == "recent-member":
        os.utime(folder / "setup.log", (now, now))
    elif condition == "hardlink":
        os.link(folder / "WordArcUpdate.exe", tmp_path / "keep.exe")
    os.utime(folder, (now - 14 * DAY, now - 14 * DAY))
    assert prune_completed_session_helpers(tmp_path, now=now) == 0
    assert (folder / "WordArcUpdate.exe").is_file()


def test_does_not_follow_windows_junction(tmp_path):
    if os.name != "nt":
        pytest.skip("Windows junction")
    now = time.time()
    profile = tmp_path / "profile"
    outside = tmp_path / "outside"
    folder = _session(outside, now)
    link = profile / "updates" / "sessions"
    link.parent.mkdir(parents=True)
    subprocess.run(["cmd.exe", "/c", "mklink", "/J", str(link), str(folder.parent)],
                   check=True, capture_output=True)
    try:
        assert prune_completed_session_helpers(profile, now=now) == 0
        assert (folder / "WordArcUpdate.exe").exists()
    finally:
        link.rmdir()


def test_retains_helper_if_session_changes_during_inspection(tmp_path, monkeypatch):
    import update_session_cleanup as cleanup

    now = time.time()
    folder = _session(tmp_path, now)
    completed = cleanup._completed

    def change_after_read(path):
        result = completed(path)
        os.utime(path / "setup.log", (now - 10 * DAY, now - 10 * DAY))
        return result

    monkeypatch.setattr(cleanup, "_completed", change_after_read)
    assert prune_completed_session_helpers(tmp_path, now=now) == 0
    assert (folder / "WordArcUpdate.exe").exists()


def test_continues_when_one_helper_cannot_be_removed(tmp_path):
    now = time.time()
    locked = _session(tmp_path, now) / "WordArcUpdate.exe"
    removable = _session(tmp_path, now) / locked.name
    with locked.open("rb"):
        assert prune_completed_session_helpers(tmp_path, now=now) == 1
    assert locked.exists()
    assert not removable.exists()


def test_requires_known_digest_for_old_session(tmp_path):
    now = time.time()
    helper = _session(tmp_path, now, legacy=True) / "WordArcUpdate.exe"
    assert prune_completed_session_helpers(tmp_path, now=now) == 0
    assert helper.exists()
    assert prune_completed_session_helpers(tmp_path, now=now, legacy_digests={HELPER_DIGEST}) == 1


def test_preserves_replaced_helper_even_with_old_timestamps(tmp_path):
    now = time.time()
    folder = _session(tmp_path, now)
    helper = folder / "WordArcUpdate.exe"
    helper.write_bytes(b"different data")
    os.utime(helper, (now - 14 * DAY, now - 14 * DAY))
    assert prune_completed_session_helpers(tmp_path, now=now) == 0
    assert helper.read_bytes() == b"different data"


@pytest.mark.parametrize("damage", [None, "installed", "cached", "extra"])
def test_removes_only_a_verified_cache_with_an_installed_replacement(tmp_path, damage):
    from update_session_cleanup import prune_legacy_supervisor_cache

    installed = tmp_path / "installed" / "helpers"
    cache = tmp_path / "update-helper"
    for folder in (installed, cache):
        folder.mkdir(parents=True)
        (folder / "WordArcUpdate.exe").write_bytes(HELPER_BYTES)
        (folder / "manifest.json").write_text(json.dumps({"sha256": HELPER_DIGEST}), encoding="utf-8")
    if damage in ("installed", "cached"):
        folder = installed if damage == "installed" else cache
        (folder / "WordArcUpdate.exe").write_bytes(b"replacement")
    elif damage == "extra":
        (cache / "notes.txt").touch()
    assert prune_legacy_supervisor_cache(tmp_path, installed) is (damage is None)
    assert cache.exists() is (damage is not None)
    assert installed.is_dir()


def test_native_handle_blocks_replacement_until_disposal(tmp_path):
    from update_file_disposal import FileDisposal

    now = time.time()
    folder = _session(tmp_path, now)
    path = folder / "WordArcUpdate.exe"
    disposal = FileDisposal()

    def cannot_replace():
        with pytest.raises(PermissionError):
            path.rename(path.with_name("renamed.exe"))
        with pytest.raises(PermissionError):
            folder.rename(folder.with_name("moved"))
        return True

    with disposal.pin(folder):
        assert disposal.remove_verified(path, {HELPER_DIGEST}, cannot_replace)
    assert not path.exists()


@pytest.mark.parametrize("mode", ["source", "portable", "installed"])
def test_only_installed_startup_schedules_cleanup(tmp_path, monkeypatch, mode):
    import update_protocol
    import wordarc

    now = time.time()
    helper = _session(tmp_path, now, legacy=True) / "WordArcUpdate.exe"
    install = tmp_path / "installed"
    exe = install / "WordArc.exe" if mode == "installed" else tmp_path / "other" / "WordArc.exe"
    monkeypatch.setattr(wordarc.sys, "executable", str(exe))
    monkeypatch.setattr(wordarc.sys, "frozen", mode != "source", raising=False)
    monkeypatch.setattr(wordarc.cfg, "DATA_DIR", tmp_path)
    monkeypatch.setattr(update_protocol, "install_directory", lambda: install)
    monkeypatch.setattr("update_session_cleanup.LEGACY_RELEASE_DIGESTS", {HELPER_DIGEST})
    from unittest.mock import Mock

    thread = Mock()
    monkeypatch.setattr(wordarc.threading, "Thread", thread)
    wordarc._schedule_update_cleanup()
    if mode == "installed":
        thread.return_value.start.assert_called_once_with()
        thread.call_args.kwargs["target"]()
        assert not helper.exists()
    else:
        thread.assert_not_called()
        assert helper.exists()
