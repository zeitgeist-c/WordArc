"""Exercise the production clipboard code in a noninteractive child."""

import ctypes
from ctypes import wintypes
import sys
import uuid


_WINDOW_STATION_ACCESS = 0x37F
_DESKTOP_ACCESS = 0x1FF
_UOI_NAME = 2
_UOI_FLAGS = 1
_WSF_VISIBLE = 1
UNAVAILABLE = 77


class _ObjectFlags(ctypes.Structure):
    _fields_ = [("inherit", wintypes.BOOL), ("reserved", wintypes.BOOL),
                ("flags", wintypes.DWORD)]


def _isolated_user32():
    # The OS owns one clipboard per window station, not per desktop.
    # A NULL name selects the caller's noninteractive service station.
    ui = ctypes.WinDLL("user32", use_last_error=True)
    ui.CreateWindowStationW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD,
                                      wintypes.DWORD, wintypes.LPVOID)
    ui.CreateWindowStationW.restype = wintypes.HANDLE
    ui.GetProcessWindowStation.restype = wintypes.HANDLE
    ui.SetProcessWindowStation.argtypes = (wintypes.HANDLE,)
    ui.SetProcessWindowStation.restype = wintypes.BOOL
    ui.GetUserObjectInformationW.argtypes = (wintypes.HANDLE, ctypes.c_int,
                                             wintypes.LPVOID, wintypes.DWORD,
                                             ctypes.POINTER(wintypes.DWORD))
    ui.CreateDesktopW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR,
                                 wintypes.LPVOID, wintypes.DWORD,
                                 wintypes.DWORD, wintypes.LPVOID)
    ui.CreateDesktopW.restype = wintypes.HANDLE
    ui.SetThreadDesktop.argtypes = (wintypes.HANDLE,)
    ui.SetThreadDesktop.restype = wintypes.BOOL
    ui.GetClipboardSequenceNumber.restype = wintypes.DWORD

    def query(handle, index, output):
        size = wintypes.DWORD()
        if not ui.GetUserObjectInformationW(handle, index, ctypes.byref(output),
                                           ctypes.sizeof(output), ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        return output

    original = ui.GetProcessWindowStation()
    station = ui.CreateWindowStationW(None, 0, _WINDOW_STATION_ACCESS, None)
    if not station:
        raise ctypes.WinError(ctypes.get_last_error())
    original_name = query(original, _UOI_NAME, ctypes.create_unicode_buffer(128)).value
    station_name = query(station, _UOI_NAME, ctypes.create_unicode_buffer(128)).value
    flags = query(station, _UOI_FLAGS, _ObjectFlags()).flags
    if (flags & _WSF_VISIBLE or not station_name.casefold().startswith("service-")
            or station_name.casefold() == original_name.casefold()):
        raise OSError("No separate noninteractive clipboard station")
    if not ui.SetProcessWindowStation(station):
        raise ctypes.WinError(ctypes.get_last_error())
    active_name = query(ui.GetProcessWindowStation(), _UOI_NAME,
                        ctypes.create_unicode_buffer(128)).value
    if active_name.casefold() != station_name.casefold():
        raise OSError("The child is not on the verified clipboard station")
    desktop = ui.CreateDesktopW("WordArcClipboard-" + uuid.uuid4().hex,
                                None, None, 0, _DESKTOP_ACCESS, None)
    if not desktop or not ui.SetThreadDesktop(desktop):
        raise ctypes.WinError(ctypes.get_last_error())
    # The short-lived child keeps these handles open until it exits.
    return ui


def _require_empty_clipboard(ui):
    if not ui.OpenClipboard(0):
        raise OSError("The noninteractive clipboard is unavailable")
    try:
        if ui.CountClipboardFormats():
            raise OSError("The noninteractive clipboard is already in use")
    finally:
        ui.CloseClipboard()


def _run(case, ui):
    import paste

    sequence = None
    try:
        if case == "unicode":
            message = "hello dǬnya"
            paste.copy(message)
            sequence = ui.GetClipboardSequenceNumber()
            assert paste.read_clipboard() == message.encode("utf-8")
        else:
            assert case == "raw"
            raw = b"\xff\xfe\x41\x00\x42"
            paste.copy_bytes(raw)
            sequence = ui.GetClipboardSequenceNumber()
            assert paste.user32.OpenClipboard(0)
            try:
                handle = paste.user32.GetClipboardData(paste.CF_UNICODETEXT)
                assert handle
                ptr = paste.kernel32.GlobalLock(handle)
                assert ptr
                try:
                    assert ctypes.string_at(ptr, len(raw) + 2) == raw + b"\x00\x00"
                finally:
                    paste.kernel32.GlobalUnlock(handle)
            finally:
                paste.user32.CloseClipboard()
    finally:
        if sequence is not None and ui.OpenClipboard(0):
            try:
                if ui.GetClipboardSequenceNumber() == sequence:
                    ui.EmptyClipboard()
            finally:
                ui.CloseClipboard()


if __name__ == "__main__":
    try:
        clipboard = _isolated_user32()
        _require_empty_clipboard(clipboard)
    except OSError as exc:
        print(exc, file=sys.stderr)
        sys.exit(UNAVAILABLE)
    _run(sys.argv[1], clipboard)
