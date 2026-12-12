"""Unit tests for monitor, window, and browser-tab enumeration."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import types
import unittest
from unittest import mock

from PyQt6.QtCore import QRect
from PyQt6.QtWidgets import QApplication

import window_targets


class TestWindowTargets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_list_monitors_uses_physical_dimensions_and_primary_flag(self):
        primary = mock.Mock()
        primary.geometry.return_value = QRect(0, 0, 1280, 720)
        primary.devicePixelRatio.return_value = 1.5
        primary.name.return_value = "DISPLAY1"

        secondary = mock.Mock()
        secondary.geometry.return_value = QRect(1280, 0, 1920, 1080)
        secondary.devicePixelRatio.return_value = 1.0
        secondary.name.return_value = ""

        with mock.patch.object(window_targets.QGuiApplication, "screens",
                               return_value=[primary, secondary]), \
             mock.patch.object(window_targets.QGuiApplication, "primaryScreen",
                               return_value=primary):
            monitors = window_targets.list_monitors()

        self.assertEqual(len(monitors), 2)
        self.assertEqual(monitors[0].width, 1920)
        self.assertEqual(monitors[0].height, 1080)
        self.assertTrue(monitors[0].is_primary)
        self.assertEqual(monitors[0].name, "DISPLAY1")
        self.assertEqual(monitors[1].name, "Display 2")
        self.assertFalse(monitors[1].is_primary)

    def test_list_windows_filters_invisible_and_detects_browsers(self):
        fake_wintypes = types.SimpleNamespace(
            BOOL=bool,
            LPARAM=int,
            HWND=lambda x: x,
            DWORD=lambda v=0: mock.Mock(value=v),
            RECT=mock.Mock,
        )
        fake_user32 = mock.Mock()
        fake_user32.IsWindowVisible.side_effect = lambda h: h in (101, 102, 103)
        fake_user32.GetWindowLongW.side_effect = lambda h, _: (
            window_targets._WS_EX_TOOLWINDOW if h == 102 else 0
        )
        fake_user32.GetWindowTextLengthW.side_effect = lambda h: (
            12 if h == 101 else 15 if h == 103 else 0
        )

        def enum_windows(cb, _lparam):
            for hwnd in (100, 101, 102, 103):
                cb(hwnd, 0)
            return 1

        fake_user32.EnumWindows.side_effect = enum_windows
        fake_ctypes = types.SimpleNamespace(
            WINFUNCTYPE=lambda *a: (lambda fn: fn),
            c_bool=bool,
            c_int=int,
            create_unicode_buffer=lambda n: mock.Mock(value="Chrome Tab"),
            byref=lambda obj: obj,
        )

        rects = {
            101: QRect(10, 10, 900, 700),
            103: QRect(20, 20, 800, 600),
        }
        procs = {101: "chrome.exe", 103: "notepad.exe"}
        pids = iter([501, 503])

        fake_user32.GetWindowThreadProcessId.side_effect = (
            lambda h, ptr: setattr(ptr, "value", 501 if h == 101 else 503)
        )
        with mock.patch.object(window_targets.sys, "platform", "win32"), \
             mock.patch.object(window_targets, "_win32_apis",
                               return_value=(fake_ctypes, fake_wintypes, fake_user32, mock.Mock(), None)), \
             mock.patch.object(window_targets, "get_window_rect",
                               side_effect=lambda h: rects.get(int(h))), \
             mock.patch.object(window_targets, "_process_name_for_pid",
                               side_effect=lambda pid: "chrome.exe" if pid == 501 else "notepad.exe"):
            windows = window_targets.list_windows()

        self.assertEqual([w.hwnd for w in windows], [101, 103])
        self.assertTrue(windows[0].is_browser)
        self.assertFalse(windows[1].is_browser)
        self.assertEqual(windows[0].rect, QRect(10, 10, 900, 700))

    def test_list_browser_tabs_uses_uia_and_falls_back_when_empty(self):
        win1 = window_targets.WindowTarget(
            hwnd=11, title="Docs - Google Chrome", process_name="chrome.exe",
            rect=QRect(0, 0, 1000, 700), is_browser=True,
        )
        win2 = window_targets.WindowTarget(
            hwnd=22, title="Notes - Mozilla Firefox", process_name="firefox.exe",
            rect=QRect(100, 50, 900, 600), is_browser=True,
        )
        win3 = window_targets.WindowTarget(
            hwnd=33, title="Editor", process_name="code.exe",
            rect=QRect(0, 0, 800, 600), is_browser=False,
        )
        uia_tab = window_targets.TabTarget(
            hwnd=11, browser_name="Chrome", tab_title="WordArc Docs",
            is_selected=True, viewport_rect=QRect(0, 80, 1000, 620),
        )
        with mock.patch.object(window_targets, "list_windows", return_value=[win1, win2, win3]), \
             mock.patch.object(window_targets, "_extract_uia_tabs_for_window",
                               side_effect=lambda w, _rem: [uia_tab] if w.hwnd == 11 else []):
            tabs = window_targets.list_browser_tabs()

        self.assertEqual(len(tabs), 2)
        self.assertEqual(tabs[0], uia_tab)
        self.assertEqual(tabs[1].browser_name, "Firefox")
        self.assertEqual(tabs[1].tab_title, "Notes - Mozilla Firefox")
        self.assertIsNotNone(tabs[1].viewport_rect)
        self.assertGreater(tabs[1].viewport_rect.top(), win2.rect.top())

    def test_cannot_focus_window_when_windows_denies_foreground(self):
        user32 = mock.Mock()
        user32.IsIconic.return_value = False
        user32.SetForegroundWindow.return_value = False
        user32.GetForegroundWindow.return_value = 42
        types = mock.Mock(HWND=int)
        with mock.patch.object(window_targets.sys, "platform", "win32"), \
             mock.patch.object(window_targets, "_win32_apis",
                               return_value=(None, types, user32, None, None)):
            self.assertFalse(window_targets.focus_window(19))

    def test_closed_tab_is_not_replaced_with_another_browser_tab(self):
        window = window_targets.WindowTarget(42, "Open tab - Firefox", "firefox.exe",
                                             QRect(0, 0, 100, 100), True)
        with mock.patch.object(window_targets, "focus_window", return_value=True), \
             mock.patch.object(window_targets, "_activate_named_tab", return_value=False), \
             mock.patch.object(window_targets, "list_windows", return_value=[window]):
            self.assertIsNone(window_targets.focus_browser_tab(42, "Closed tab"))
            self.assertEqual(window_targets.focus_browser_tab(42, window.title), window.rect)


if __name__ == "__main__":
    unittest.main()
