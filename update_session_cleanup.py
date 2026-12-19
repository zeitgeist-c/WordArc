"""Prune only the disposable supervisor in old, completed update sessions."""
import json
import os
from pathlib import Path
import re
import stat
import time


_RETENTION_SECONDS = 7 * 24 * 60 * 60
_HELPER = "WordArcUpdate.exe"
# Verified against the helper and manifest embedded in the installed 0.14.2
# release. Do not learn legacy digests from the writable update directory.
LEGACY_RELEASE_DIGESTS = frozenset({
    "df2dd4f33fdd9c9d6a5a5a013553afc942107b778ab72814badfa827be6c2002",
})
_SESSION_FILES = frozenset({
    _HELPER, "job.json", "status.json", "started.json", "health.json",
    "installer.ready", "setup.log",
})


def _plain_path(info, file_type):
    return (stat.S_IFMT(info.st_mode) == file_type
            and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _snapshot(folder, cutoff):
    directory = folder.lstat()
    if not _plain_path(directory, stat.S_IFDIR) or directory.st_mtime > cutoff:
        return None
    members = {path.name: path.lstat() for path in folder.iterdir()}
    if members.keys() != _SESSION_FILES:
        return None
    if any(not _plain_path(info, stat.S_IFREG) or info.st_nlink != 1
           or info.st_mtime > cutoff for info in members.values()):
        return None
    # Reading the evidence may itself change access times.
    return _identity(directory), {name: _identity(info) for name, info in members.items()}


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns, info.st_nlink,
            getattr(info, "st_file_attributes", 0))


def _read_object(path):
    with path.open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError("Oversized update record")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("Invalid update record")
    return value


def _completed(folder):
    job = _read_object(folder / "job.json")
    status = _read_object(folder / "status.json")
    started = _read_object(folder / "started.json")
    health = _read_object(folder / "health.json")
    version = job.get("version")
    exe = job.get("new_exe")
    started_exe = started.get("exe")
    valid = (type(job.get("schema")) is int and job["schema"] == 1
            and job.get("id") == folder.name
            and isinstance(version, str) and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
            and isinstance(exe, str) and Path(exe).is_absolute()
            and Path(exe).name == "WordArc.exe"
            and isinstance(started_exe, str) and Path(started_exe) == Path(exe)
            and type(started.get("pid")) is int and started["pid"] > 0
            and status.get("stage") == "complete" and status.get("version") == version
            and started.get("version") == version
            and health.get("ok") is True and health.get("version") == version)
    return job if valid else None


def prune_completed_session_helpers(data_dir, *, now=None, legacy_digests=()):
    """Keep logs and recovery files; skip recent, linked or unfamiliar sessions."""
    if os.name != "nt":
        return 0
    from update_file_disposal import FileDisposal

    disposal = FileDisposal()
    cutoff = (time.time() if now is None else now) - _RETENTION_SECONDS
    sessions = Path(os.path.abspath(data_dir)) / "updates" / "sessions"
    legacy = frozenset(legacy_digests)
    removed = 0
    try:
        with disposal.pin(sessions):
            for folder in sessions.iterdir():
                if not re.fullmatch(r"[0-9a-f]{32}", folder.name):
                    continue
                try:
                    with disposal._pinned_directory(folder):
                        before = _snapshot(folder, cutoff)
                        job = _completed(folder) if before else None
                        if job is None:
                            continue
                        expected = legacy
                        if "helper_sha256" in job:
                            digest = job["helper_sha256"]
                            if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                                continue
                            expected = {digest}
                        if expected and disposal.remove_verified(
                                folder / _HELPER, expected, lambda: _snapshot(folder, cutoff) == before):
                            removed += 1
                except (OSError, ValueError, RecursionError):
                    # Leave inaccessible, changed or locked sessions for a later launch.
                    continue
    except OSError:
        pass
    return removed


def prune_legacy_supervisor_cache(data_dir, installed_helpers, *, legacy_digests=LEGACY_RELEASE_DIGESTS):
    """Remove an owned cache copy only when the installed replacement is healthy."""
    if os.name != "nt":
        return False
    import hashlib
    from update_file_disposal import FileDisposal
    from update_protocol import digest

    cache = Path(os.path.abspath(data_dir)) / "update-helper"
    disposal = FileDisposal()
    try:
        with disposal.pin(cache):
            if {path.name for path in cache.iterdir()} != {_HELPER, "manifest.json"}:
                return False
            current = _read_object(installed_helpers / "manifest.json").get("sha256")
            if not isinstance(current, str) or digest(installed_helpers / _HELPER) != current:
                return False
            manifest = cache / "manifest.json"
            if not _plain_path(manifest.lstat(), stat.S_IFREG):
                return False
            with manifest.open("rb") as stream:
                raw = stream.read(65537)
            if len(raw) > 65536:
                return False
            cached = json.loads(raw)
            if not isinstance(cached, dict) or cached.get("sha256") not in (*legacy_digests, current):
                return False
            if not disposal.remove_verified(cache / _HELPER, {cached["sha256"]}, lambda: True):
                return False
            disposal.remove_verified(manifest, {hashlib.sha256(raw).hexdigest()}, lambda: True)
        try:
            cache.rmdir()  # Empty-only; never traverse or erase a leftover file.
        except OSError:
            pass
        return True
    except (OSError, ValueError, RecursionError):
        return False
