"""On-demand CUDA runtime for NVIDIA GPUs.

The frozen package carries no CUDA DLLs (2 GB uncompressed). When the user
asks for the GPU, this module verifies the pinned NVIDIA Windows wheels
from PyPI and extracts the runtime DLLs under %LOCALAPPDATA%/WordArc/cuda/<tag>.
``cuda_runtime`` picks that directory up on its next scan, so no restart
and no PATH change is needed. Machines without NVIDIA keep running on CPU
and never download a byte.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import stat
import tempfile
import threading
import time
import zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath
from types import SimpleNamespace
from urllib.parse import urlsplit

import cuda_runtime
from i18n import t

_log = logging.getLogger("wordarc.cuda_libs")

_publish_lock = threading.Lock()


def _pins_path() -> Path:
    import sys
    if getattr(sys, "frozen", False):
        from brand import resource_path
        return resource_path("models", "cuda", "cuda-libs.json")
    return Path(__file__).resolve().parent / "assets" / "cuda" / "cuda-libs.json"


def pins() -> dict:
    """Return the cache tag, wheel versions and verified PyPI archives."""
    return json.loads(_pins_path().read_text(encoding="utf-8"))


def libs_dir() -> Path:
    import config
    return config.DATA_DIR / "cuda" / str(pins().get("tag", "cuda-libs-v1"))


def download_size() -> int:
    try:
        return sum(item["size"] for _, item in _archives(pins()))
    except (CudaLibsError, OSError, ValueError):
        return 0


def installed() -> bool:
    """True when the data-dir copy holds every DLL the engine loads."""
    return _has_runtime(libs_dir())


def _has_runtime(root: Path) -> bool:
    if not root.is_dir():
        return False
    present = {path.name.lower() for path in root.rglob("*.dll")}
    return all(name.lower() in present for name in cuda_runtime.LIBRARIES)


def available() -> bool:
    """True when the engine can load CUDA right now, from anywhere."""
    return not cuda_runtime.missing_libraries()


def offer(preference: str | None) -> bool:
    """True when offering the GPU download makes sense in Settings."""
    import localspeech
    if (preference or "auto").lower() not in ("auto", "cuda"):
        return False
    if available():
        return False
    return localspeech.cuda_driver_present()


class CudaLibsError(Exception):
    """Anything the user must hear about the GPU support download."""


def _archives(data):
    try:
        wheels = data["wheels"]
        archives = data["archives"]
        if not wheels or set(wheels) != set(archives):
            raise ValueError("missing wheel pins")
        for wheel, version in wheels.items():
            pin = archives[wheel]
            url = urlsplit(pin["url"])
            filename = PurePosixPath(url.path).name
            prefix = f"{wheel.replace('-', '_')}-{version}-"
            if (url.scheme != "https" or url.netloc != "files.pythonhosted.org"
                    or not url.path.startswith("/packages/") or url.query or url.fragment
                    or not filename.startswith(prefix) or not filename.endswith("-win_amd64.whl")
                    or not re.fullmatch(r"[0-9a-fA-F]{64}", pin["sha256"])
                    or type(pin["size"]) is not int or pin["size"] <= 0):
                raise ValueError("invalid wheel pin")
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise CudaLibsError(t("GPU support has no verified build yet.")) from exc
    return tuple((wheel, archives[wheel]) for wheel in wheels)


def _extract_wheel(archive, dest, package, check_stop):
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.infolist():
            check_stop()
            name = member.filename
            path = PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
                raise zipfile.BadZipFile(name)
            if (len(path.parts) != 4 or path.parts[:2] != ("nvidia", package)
                    or path.parts[2] not in ("bin", "lib") or path.suffix.lower() != ".dll"):
                continue
            if (not re.fullmatch(r"[a-zA-Z0-9_.-]+", path.name)
                    or PureWindowsPath(path.name).is_reserved()
                    or stat.S_ISLNK(member.external_attr >> 16)):
                raise zipfile.BadZipFile(name)
            target = dest.joinpath(*path.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(member) as source, target.open("xb") as output:
                while chunk := source.read(1024 * 1024):
                    check_stop()
                    output.write(chunk)


def _move_runtime_dir(source, destination):
    # Windows can briefly block moving a tree of freshly written DLLs while
    # they are being scanned. Retry only the access and sharing errors.
    deadline = time.monotonic() + 12.0
    while True:
        try:
            source.rename(destination)
            return
        except OSError as exc:
            remaining = deadline - time.monotonic()
            if getattr(exc, "winerror", None) not in (5, 32, 33) or remaining <= 0:
                raise
            time.sleep(min(0.4, remaining))


def ensure(progress=None, should_stop=None) -> Path:
    """Download and extract the runtime; returns its directory.

    ``progress`` takes ``(completed, total)`` bytes. Raises
    ``CudaLibsError`` on failure. Files become visible as one complete runtime.
    """
    import update as update_mod

    root = libs_dir()
    if _has_runtime(root):
        return root
    archives = _archives(pins())
    total = sum(pin["size"] for _, pin in archives)
    cancel = SimpleNamespace(is_set=should_stop) if should_stop is not None else None

    def check_stop():
        if cancel is not None and cancel.is_set():
            raise CudaLibsError(t("cancelled"))

    try:
        check_stop()
        root.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="wordarc-cuda-", dir=root.parent) as tmp:
            staging = Path(tmp)
            payload = staging / "runtime"
            completed = 0
            for wheel, pin in archives:
                check_stop()
                name = PurePosixPath(urlsplit(pin["url"]).path).name
                info = update_mod.UpdateInfo(root.name, name, pin["url"],
                                             pin["sha256"], pin["size"], "")
                archive = staging / name

                def report(done, _total, offset=completed, size=info.size):
                    if progress is not None:
                        progress(offset + min(done, size), total)

                update_mod.download(info, archive, progress=report, cancel=cancel)
                package = wheel.removeprefix("nvidia-").removesuffix("-cu12").replace("-", "_")
                _extract_wheel(archive, payload, package, check_stop)
                archive.unlink()
                completed += info.size
            if not _has_runtime(payload):
                raise CudaLibsError(t("The GPU support file is incomplete. Try again."))
            with _publish_lock:
                check_stop()
                if not _has_runtime(root):
                    # Keep a recovery copy outside staging if rollback itself
                    # is temporarily blocked.
                    previous = root.parent / f"{staging.name}-previous"
                    if root.exists() or root.is_symlink():
                        _move_runtime_dir(root, previous)
                    try:
                        _move_runtime_dir(payload, root)
                    except OSError:
                        if previous.exists() or previous.is_symlink():
                            _move_runtime_dir(previous, root)
                        raise
                    else:
                        shutil.rmtree(previous, ignore_errors=True)
    except update_mod.UpdateError as exc:
        raise CudaLibsError(t("cancelled") if str(exc) == "cancelled" else str(exc)) from exc
    except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
        raise CudaLibsError(t("The GPU support file is damaged. Try again.")) from exc
    _log.info("cuda libs ready: %s", root)
    return root
