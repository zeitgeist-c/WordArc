"""One source of truth for the WordArc product identity."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys


@dataclass(frozen=True)
class BrandIdentity:
    name: str = "WordArc"
    version: str = "0.15.2"
    slug: str = "wordarc"
    executable: str = "wordarc.exe"
    data_directory: str = "WordArc"
    credential_target: str = "WordArc/GeminiApiKey"
    legacy_name: str = "Verbatim"
    legacy_slug: str = "verbatim"
    legacy_executable: str = "verbatim.exe"
    legacy_credential_target: str = "Verbatim/GeminiApiKey"

    def ipc_name(self, username: str) -> str:
        return f"{self.slug}-{username}"

    def legacy_ipc_name(self, username: str) -> str:
        return f"{self.legacy_slug}-{username}"


BRAND = BrandIdentity()


def set_windows_app_id() -> None:
    """Make source-mode launches group under WordArc instead of pythonw.exe."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            f"{BRAND.name}.{BRAND.slug}"
        )
    except (AttributeError, OSError):
        # The icon set on QApplication remains the fallback on older Windows.
        pass


def resource_path(*parts: str) -> Path:
    """Resolve project assets both from source and a PyInstaller bundle."""
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return root.joinpath(*parts)


def portable_root() -> Path | None:
    """Locate the explicit portable marker shipped beside the frozen program."""
    if not getattr(sys, "frozen", False):
        return None
    root = Path(sys.executable).resolve().parent
    if not (root / "WordArc.portable").is_file():
        return None
    # A stray marker must not redirect a managed installation's profile.
    if (root / "unins000.dat").is_file():
        from update_protocol import install_directory
        if root == install_directory().resolve():
            return None
    return root


def installation_root() -> Path | None:
    """Return the managed Program Files root, never a source or portable folder."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False) or portable_root() is not None:
        return None
    from update_protocol import install_directory

    try:
        root = install_directory().resolve()
        if Path(sys.executable).resolve() == root / "WordArc.exe":
            return root
    except (OSError, RuntimeError):
        pass
    return None


def brand_asset(filename: str) -> Path:
    return resource_path("assets", "brand", filename)


def brand_icon():
    """Eagerly load pixels: Qt's file-backed icons break after temp cleanup."""
    from PyQt6.QtGui import QIcon
    import asset_cache
    import trayicon
    for name in ("wordarc.ico", "wordarc-app.svg"):
        source = QIcon(str(asset_cache.cached_asset("assets", "brand", name)))
        result = QIcon()
        for size in (16, 20, 24, 32, 48, 64, 128, 256):
            pixmap = source.pixmap(size, size)
            if not pixmap.isNull():
                result.addPixmap(pixmap)
        if not result.isNull():
            return result
    return trayicon.icon("audio-input-microphone")
