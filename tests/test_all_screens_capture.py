import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from PyQt6.QtCore import QPoint, QRect
from PyQt6.QtGui import QColor, QImage, QPixmap
from PyQt6.QtWidgets import QApplication

import screenshot_capture


def _solid(width, height, color):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    return image


class TestAllScreensCapture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_two_displays_side_by_side_become_one_image(self):
        left = _solid(200, 100, "#ff0000")
        right = _solid(150, 80, "#0000ff")
        image = screenshot_capture.compose_screens([
            (QPoint(0, 0), left),
            (QPoint(200, 0), right),
        ])
        self.assertEqual((image.width(), image.height()), (350, 100))
        self.assertEqual(image.pixelColor(10, 10).name(), "#ff0000")
        self.assertEqual(image.pixelColor(300, 10).name(), "#0000ff")
        # The shorter display leaves black below it, never stretched.
        self.assertEqual(image.pixelColor(300, 95).name(), "#000000")

    def test_mixed_dpi_captures_keep_physical_size_and_adjacency(self):
        # Qt keeps a physical origin but reports a scaled size for the left display.
        left = mock.Mock()
        left.geometry.return_value = QRect(-200, 0, 100, 50)
        left_pixmap = QPixmap.fromImage(_solid(200, 100, "#00ff00"))
        left_pixmap.setDevicePixelRatio(2)
        left.grabWindow.return_value = left_pixmap
        primary = mock.Mock()
        primary.geometry.return_value = QRect(0, 0, 400, 200)
        primary.grabWindow.return_value = QPixmap.fromImage(
            _solid(400, 200, "#ffffff"))
        with mock.patch.object(screenshot_capture.QGuiApplication, "screens",
                               return_value=[left, primary]):
            image = screenshot_capture.grab_all_screens()
        self.assertEqual((image.width(), image.height()), (600, 200))
        self.assertEqual(image.pixelColor(199, 99).name(), "#00ff00")
        self.assertEqual(image.pixelColor(200, 99).name(), "#ffffff")

    def test_no_displays_is_an_error(self):
        with self.assertRaises(OSError):
            screenshot_capture.compose_screens([])

    def test_silent_save_uses_folder_format_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as folder:
            conf = {"screenshot_directory": folder, "screenshot_format": "JPEG"}
            stamp = datetime(2026, 12, 9, 1, 2, 3)
            first = screenshot_capture.save_capture_silently(
                _solid(20, 10, "#123456"), conf, now=stamp)
            second = screenshot_capture.save_capture_silently(
                _solid(20, 10, "#123456"), conf, now=stamp)
            self.assertEqual(first, Path(folder) / "WordArc_2026-12-09_01-02-03.jpg")
            self.assertEqual(second.name, "WordArc_2026-12-09_01-02-03_2.jpg")
            self.assertTrue(first.is_file() and second.is_file())

    def test_capture_all_now_saves_copies_and_reports(self):
        with tempfile.TemporaryDirectory() as folder:
            conf = {"screenshot_directory": folder, "screenshot_format": "PNG"}
            controller = screenshot_capture.ScreenshotController(conf)
            saved = []
            controller.all_screens_saved.connect(saved.append)
            with mock.patch.object(screenshot_capture, "grab_all_screens",
                                   return_value=_solid(30, 20, "#abcdef")), \
                    mock.patch.object(screenshot_capture,
                                      "copy_image_to_clipboard") as copy:
                controller.capture_all_now()
            self.assertEqual(len(saved), 1)
            self.assertTrue(Path(saved[0]).is_file())
            copy.assert_called_once()
            controller.shutdown()

    def test_capture_all_now_reports_failure(self):
        controller = screenshot_capture.ScreenshotController({})
        errors = []
        controller.failed.connect(errors.append)
        with mock.patch.object(screenshot_capture, "grab_all_screens",
                               side_effect=OSError("no screen")):
            controller.capture_all_now()
        self.assertEqual(errors, ["no screen"])
        controller.shutdown()


if __name__ == "__main__":
    unittest.main()
