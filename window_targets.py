"""Enumerate monitors, open windows, and browser tabs for capture targets."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import os
import sys

from PyQt6.QtCore import QRect
from PyQt6.QtGui import QGuiApplication

_log = logging.getLogger("wordarc.targets")

BROWSER_EXECUTABLES = frozenset({
    "chrome.exe",
    "msedge.exe",
    "brave.exe",
    "firefox.exe",
    "opera.exe",
    "vivaldi.exe",
    "arc.exe",
    "chromium.exe",
})

_SKIP_TITLES = frozenset({
    "Program Manager",
    "Windows Input Experience",
    "Microsoft Text Input Application",
})

_WS_EX_TOOLWINDOW = 0x00000080
_GWL_EXSTYLE = -20
_DWMWA_EXTENDED_FRAME_BOUNDS = 9
_DWMWA_CLOAKED = 14
_SW_RESTORE = 9
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


@dataclass(frozen=True)
class MonitorTarget:
    index: int
    name: str
    x: int
    y: int
    width: int
    height: int
    dpr: float
    is_primary: bool
    geometry: QRect


@dataclass(frozen=True)
class WindowTarget:
    hwnd: int
    title: str
    process_name: str
    rect: QRect
    is_browser: bool


@dataclass(frozen=True)
class TabTarget:
    hwnd: int
    browser_name: str
    tab_title: str
    is_selected: bool
    viewport_rect: QRect | None


def list_monitors() -> list[MonitorTarget]:
    """Return all connected screens with physical dimensions and Qt geometry."""
    screens = QGuiApplication.screens()
    primary = QGuiApplication.primaryScreen()
    targets = []
    for idx, screen in enumerate(screens):
        geo = screen.geometry()
        raw_dpr = screen.devicePixelRatio()
        dpr = float(raw_dpr) if isinstance(raw_dpr, (int, float)) and raw_dpr > 0 else 1.0
        phys_w = max(1, round(geo.width() * dpr))
        phys_h = max(1, round(geo.height() * dpr))
        raw_name = ""
        try:
            raw_name = str(screen.name() or "").strip()
        except Exception:
            raw_name = ""
        label = raw_name or f"Display {idx + 1}"
        targets.append(
            MonitorTarget(
                index=idx,
                name=label,
                x=geo.x(),
                y=geo.y(),
                width=phys_w,
                height=phys_h,
                dpr=dpr,
                is_primary=(screen is primary),
                geometry=geo,
            )
        )
    return targets


def _win32_apis():
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    try:
        dwmapi = ctypes.windll.dwmapi
    except Exception:
        dwmapi = None
    return ctypes, wintypes, user32, kernel32, dwmapi


def get_window_rect(hwnd: int) -> QRect | None:
    """Return physical desktop rectangle for a Win32 window handle."""
    if sys.platform != "win32" or not hwnd:
        return None
    try:
        ctypes, wintypes, user32, _kernel32, dwmapi = _win32_apis()
        rect = wintypes.RECT()
        got = False
        if dwmapi is not None:
            res = dwmapi.DwmGetWindowAttribute(
                wintypes.HWND(hwnd),
                _DWMWA_EXTENDED_FRAME_BOUNDS,
                ctypes.byref(rect),
                ctypes.sizeof(rect),
            )
            got = (res == 0)
        if not got:
            got = bool(user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)))
        if not got:
            return None
        width = rect.right - rect.left
        height = rect.bottom - rect.top
        if width < 2 or height < 2:
            return None
        return QRect(rect.left, rect.top, width, height)
    except Exception:
        return None


def visible_window_rect(hwnd: int) -> QRect | None:
    """Get the rectangle of a visible window that can be captured by handle."""
    if sys.platform != "win32" or not hwnd:
        return None
    try:
        ctypes, wintypes, user32, _kernel32, dwmapi = _win32_apis()
        handle = wintypes.HWND(hwnd)
        if (not user32.IsWindowVisible(handle) or user32.IsIconic(handle)
                or _is_cloaked(hwnd, dwmapi, ctypes, wintypes)):
            return None
    except Exception:
        return None
    return get_window_rect(hwnd)


def _process_name_for_pid(pid: int) -> str:
    if sys.platform != "win32" or not pid:
        return ""
    try:
        ctypes, wintypes, _user32, kernel32, _dwmapi = _win32_apis()
        handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(512)
            size = wintypes.DWORD(len(buf))
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value)
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        pass
    return ""


def _is_cloaked(hwnd: int, dwmapi, ctypes, wintypes) -> bool:
    if dwmapi is None:
        return False
    try:
        cloaked = ctypes.c_int(0)
        res = dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            _DWMWA_CLOAKED,
            ctypes.byref(cloaked),
            ctypes.sizeof(cloaked),
        )
        return res == 0 and cloaked.value != 0
    except Exception:
        return False


def list_windows(exclude_pid: int | None = None) -> list[WindowTarget]:
    """Return visible top-level desktop windows suitable for capture."""
    if sys.platform != "win32":
        return []
    if exclude_pid is None:
        exclude_pid = os.getpid()
    try:
        ctypes, wintypes, user32, _kernel32, dwmapi = _win32_apis()
    except Exception:
        return []

    found: list[WindowTarget] = []
    enum_proc_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            ex_style = user32.GetWindowLongW(hwnd, _GWL_EXSTYLE)
            if ex_style & _WS_EX_TOOLWINDOW:
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if not title or title in _SKIP_TITLES:
                return True
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if exclude_pid and pid.value == exclude_pid:
                return True
            if _is_cloaked(hwnd, dwmapi, ctypes, wintypes):
                return True
            rect = get_window_rect(int(hwnd))
            if rect is None or rect.width() < 50 or rect.height() < 50:
                return True
            proc = _process_name_for_pid(pid.value)
            is_browser = proc.lower() in BROWSER_EXECUTABLES
            found.append(
                WindowTarget(
                    hwnd=int(hwnd),
                    title=title,
                    process_name=proc,
                    rect=rect,
                    is_browser=is_browser,
                )
            )
        except Exception:
            pass
        return True

    user32.EnumWindows(enum_proc_t(callback), 0)
    return found


def _browser_label(proc_name: str) -> str:
    stem = os.path.splitext(proc_name or "")[0].lower()
    return {
        "chrome": "Chrome",
        "msedge": "Edge",
        "brave": "Brave",
        "firefox": "Firefox",
        "opera": "Opera",
        "vivaldi": "Vivaldi",
        "arc": "Arc",
        "chromium": "Chromium",
    }.get(stem, stem.title() or "Browser")


def _extract_uia_tabs_for_window(win: WindowTarget, max_tabs: int) -> list[TabTarget]:
    """Read tab items and document viewport via UI Automation (best effort)."""
    try:
        import uiautomation as auto
    except Exception:
        return []

    tabs: list[TabTarget] = []
    viewport: QRect | None = None
    try:
        with auto.UIAutomationInitializerInThread():
            root = auto.ControlFromHandle(win.hwnd)
            if root is None:
                return []
            queue = [root]
            visited = 0
            while queue and visited < 350 and len(tabs) < max_tabs:
                node = queue.pop(0)
                visited += 1
                try:
                    ctype = node.ControlTypeName
                except Exception:
                    continue
                if ctype == "DocumentControl" and viewport is None:
                    try:
                        b = node.BoundingRectangle
                        if b and b.width() > 100 and b.height() > 100:
                            viewport = QRect(b.left, b.top, b.width(), b.height())
                    except Exception:
                        pass
                elif ctype == "TabItemControl":
                    try:
                        name = (node.Name or "").strip()
                    except Exception:
                        name = ""
                    if name:
                        selected = False
                        try:
                            pat = node.GetSelectionItemPattern()
                            if pat is not None:
                                selected = bool(pat.IsSelected)
                        except Exception:
                            pass
                        tabs.append(
                            TabTarget(
                                hwnd=win.hwnd,
                                browser_name=_browser_label(win.process_name),
                                tab_title=name,
                                is_selected=selected,
                                viewport_rect=None,
                            )
                        )
                    continue
                try:
                    children = node.GetChildren() or []
                    queue.extend(children)
                except Exception:
                    pass
    except Exception as exc:
        _log.debug("UIA tab inspection skipped for %r: %s", win.title, exc)
        return []

    if viewport is None:
        # Approximate page area below browser tabs/toolbar if DocumentControl wasn't found.
        top_trim = min(88, max(0, win.rect.height() // 6))
        viewport = QRect(
            win.rect.x(),
            win.rect.y() + top_trim,
            win.rect.width(),
            max(40, win.rect.height() - top_trim),
        )
    return [
        TabTarget(
            hwnd=t.hwnd,
            browser_name=t.browser_name,
            tab_title=t.tab_title,
            is_selected=t.is_selected,
            viewport_rect=viewport,
        )
        for t in tabs
    ]


def list_browser_tabs(max_tabs: int = 40) -> list[TabTarget]:
    """Return open browser tabs (falling back to open browser windows)."""
    windows = [w for w in list_windows() if w.is_browser]
    results: list[TabTarget] = []
    for win in windows:
        remaining = max(0, max_tabs - len(results))
        if not remaining:
            break
        uia_tabs = _extract_uia_tabs_for_window(win, remaining)
        if uia_tabs:
            results.extend(uia_tabs)
        else:
            top_trim = min(88, max(0, win.rect.height() // 6))
            viewport = QRect(
                win.rect.x(),
                win.rect.y() + top_trim,
                win.rect.width(),
                max(40, win.rect.height() - top_trim),
            )
            results.append(
                TabTarget(
                    hwnd=win.hwnd,
                    browser_name=_browser_label(win.process_name),
                    tab_title=win.title,
                    is_selected=True,
                    viewport_rect=viewport,
                )
            )
    return results


def focus_window(hwnd: int) -> bool:
    """Restore if minimized and bring the window to the foreground."""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        _ctypes, wintypes, user32, _kernel32, _dwmapi = _win32_apis()
        hw = wintypes.HWND(hwnd)
        if not user32.IsWindow(hw):
            return False
        if user32.IsIconic(hw):
            user32.ShowWindow(hw, _SW_RESTORE)
        return bool(user32.SetForegroundWindow(hw)
                    or user32.GetForegroundWindow() == hwnd)
    except Exception:
        return False


def focus_browser_tab(hwnd: int, tab_title: str = "") -> QRect | None:
    """Return the window rectangle after verifying the requested tab."""
    if not focus_window(hwnd):
        return None
    if not tab_title or _activate_named_tab(hwnd, tab_title):
        return get_window_rect(hwnd)
    # The picker offers the current browser window by its full window title
    # when UI Automation cannot enumerate its individual tabs.
    for window in list_windows():
        if window.hwnd == hwnd and window.is_browser and window.title == tab_title:
            return window.rect
    return None


def _activate_named_tab(hwnd, title):
    try:
        import uiautomation as auto
        from collections import deque

        with auto.UIAutomationInitializerInThread():
            root = auto.ControlFromHandle(hwnd)
            queue = deque([root] if root is not None else [])
            match = None
            for _ in range(300):
                if not queue:
                    break
                node = queue.popleft()
                if node.ControlTypeName == "TabItemControl":
                    if (node.Name or "").strip() == title:
                        if match is not None:
                            return False
                        match = node
                    continue
                queue.extend(node.GetChildren() or [])
            if match is not None:
                pattern = match.GetSelectionItemPattern()
                if pattern is not None:
                    if not pattern.IsSelected:
                        pattern.Select()
                    return bool(pattern.IsSelected)
    except Exception as exc:
        _log.debug("Browser tab activation failed: %s", type(exc).__name__)
    return False
