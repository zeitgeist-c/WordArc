"""Shared media helpers: Recycle Bin deletion, metadata formatting, screenshot
listing, and FFmpeg GIF / compact MP4 export."""

from __future__ import annotations

import contextlib
import ctypes
from ctypes import wintypes
import os
import pathlib
import subprocess
import sys
import tempfile

import audio_recorder
import ffmpeg_path

_FO_DELETE = 3
_FOF_SILENT = 0x0004
_FOF_NOCONFIRMATION = 0x0010
_FOF_ALLOWUNDO = 0x0040
_FOF_NOERRORUI = 0x0400

SCREENSHOT_SUFFIXES = (".png", ".jpg", ".jpeg", ".jxl")


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("wFunc", wintypes.UINT),
        ("pFrom", wintypes.LPCWSTR),
        ("pTo", wintypes.LPCWSTR),
        ("fFlags", wintypes.WORD),
        ("fAnyOperationsAborted", wintypes.BOOL),
        ("hNameMappings", wintypes.LPVOID),
        ("lpszProgressTitle", wintypes.LPCWSTR),
    ]


def _windows_trash(path: str | os.PathLike) -> int:
    """Move a file to the Windows Recycle Bin. Returns 0 on success."""
    target = os.path.abspath(str(path))
    op = _SHFILEOPSTRUCTW()
    op.wFunc = _FO_DELETE
    op.pFrom = f"{target}\0\0"
    op.fFlags = _FOF_ALLOWUNDO | _FOF_NOCONFIRMATION | _FOF_SILENT | _FOF_NOERRORUI
    return int(ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)))


def trash_file(path: str | os.PathLike) -> None:
    """Send an existing file to the Recycle Bin when possible, else unlink."""
    target = pathlib.Path(path)
    if not target.exists():
        return
    if sys.platform == "win32":
        try:
            if _windows_trash(target) == 0 and not target.exists():
                return
        except Exception:
            pass
    target.unlink(missing_ok=True)


def format_size(num_bytes: int) -> str:
    """Format a byte count as a compact human-readable string."""
    size = max(0, int(num_bytes))
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{max(1, round(size / 1024))} KB"
    if size < 1024 * 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    return f"{size / (1024 * 1024 * 1024):.2f} GB"


def format_duration(seconds: float) -> str:
    """Format seconds as MM:SS or H:MM:SS."""
    total = max(0, int(round(seconds)))
    mins, secs = divmod(total, 60)
    hours, mins = divmod(mins, 60)
    if hours:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def image_dimensions(path: str | os.PathLike) -> tuple[int, int] | None:
    """Read image pixel dimensions from header without decoding the full image."""
    try:
        from PyQt6.QtGui import QImageReader
        reader = QImageReader(str(path))
        size = reader.size()
        if size.isValid() and size.width() > 0 and size.height() > 0:
            return size.width(), size.height()
    except Exception:
        pass
    return None


def file_meta_line(
    path: str | os.PathLike,
    *,
    duration: float | None = None,
    dimensions: tuple[int, int] | None = None,
) -> str:
    """Build a compact metadata summary line such as '01:24 · 4.2 MB'."""
    parts: list[str] = []
    if duration is not None and duration > 0:
        parts.append(format_duration(duration))
    if dimensions is not None and dimensions[0] > 0 and dimensions[1] > 0:
        parts.append(f"{dimensions[0]}×{dimensions[1]}")
    try:
        size = os.path.getsize(path)
    except OSError:
        size = -1
    if size >= 0:
        parts.append(format_size(size))
    return " · ".join(parts)


def list_screenshots(directory: str | os.PathLike | None = None) -> list[dict]:
    """Return saved screenshot files sorted newest first."""
    if directory:
        folder = pathlib.Path(directory)
    else:
        import screenshot_capture
        folder = pathlib.Path(screenshot_capture.default_save_folder())
    if not folder.is_dir():
        return []
    rows = []
    for entry in folder.iterdir():
        if not entry.is_file():
            continue
        if entry.suffix.lower() not in SCREENSHOT_SUFFIXES:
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


def load_image_file(path: str | os.PathLike):
    """Load an image file into a QImage (with optional Pillow fallback for JXL)."""
    from PyQt6.QtGui import QImage
    target = pathlib.Path(path)
    image = QImage(str(target))
    if not image.isNull():
        return image
    if target.suffix.lower() == ".jxl":
        try:
            from PIL import Image
            with Image.open(target) as pil_img:
                rgba = pil_img.convert("RGBA")
                data = rgba.tobytes("raw", "RGBA")
                qimg = QImage(
                    data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888
                )
                return qimg.copy()
        except Exception:
            pass
    return image


def export_gif(
    source_path: str | os.PathLike,
    *,
    fps: int = 12,
    max_width: int = 960,
) -> str:
    """Export a video recording to an optimized animated GIF via bundled ffmpeg."""
    src = pathlib.Path(source_path)
    if not src.is_file():
        raise FileNotFoundError(str(src))
    exe = ffmpeg_path.ffmpeg()
    target = src.with_suffix(".gif")
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    fd, tmp_out = tempfile.mkstemp(prefix="wordarc-gif-", suffix=".gif", dir=src.parent)
    os.close(fd)
    vf = (
        f"fps={int(fps)},scale='min({int(max_width)},iw)':-1:flags=lanczos,"
        "split[s0][s1];[s0]palettegen=stats_mode=diff[p];[s1][p]paletteuse=dither=bayer"
    )
    try:
        cmd = [exe, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-vf", vf, tmp_out]
        proc = subprocess.run(
            cmd, capture_output=True, encoding="utf-8", errors="replace",
            timeout=300, creationflags=creationflags,
        )
        if proc.returncode != 0 or not os.path.isfile(tmp_out) or os.path.getsize(tmp_out) == 0:
            raise OSError((proc.stderr or proc.stdout or f"ffmpeg exited {proc.returncode}").strip())
        return audio_recorder.publish_recording(tmp_out, str(target), overwrite=False)
    finally:
        with contextlib.suppress(OSError):
            pathlib.Path(tmp_out).unlink(missing_ok=True)


def compress_video(
    source_path: str | os.PathLike,
    *,
    crf: int = 28,
    max_width: int = 1280,
) -> str:
    """Transcode a video recording into a smaller share-friendly MP4."""
    src = pathlib.Path(source_path)
    if not src.is_file():
        raise FileNotFoundError(str(src))
    exe = ffmpeg_path.ffmpeg()
    target = src.with_name(f"{src.stem}_compact.mp4")
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    fd, tmp_out = tempfile.mkstemp(prefix="wordarc-mp4-", suffix=".mp4", dir=src.parent)
    os.close(fd)
    try:
        cmd = [
            exe, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src),
            "-vf", f"scale='min({int(max_width)},iw)':-2",
            "-c:v", "libx264", "-preset", "medium", "-crf", str(int(crf)),
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            "-c:a", "aac", "-b:a", "128k",
            tmp_out,
        ]
        proc = subprocess.run(
            cmd, capture_output=True, encoding="utf-8", errors="replace",
            timeout=600, creationflags=creationflags,
        )
        if proc.returncode != 0 or not os.path.isfile(tmp_out) or os.path.getsize(tmp_out) == 0:
            raise OSError((proc.stderr or proc.stdout or f"ffmpeg exited {proc.returncode}").strip())
        return audio_recorder.publish_recording(tmp_out, str(target), overwrite=False)
    finally:
        with contextlib.suppress(OSError):
            pathlib.Path(tmp_out).unlink(missing_ok=True)
