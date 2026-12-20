"""Tests and real-Qt rendering checks for A-style QCheckBox toggle switches."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
from PyQt6.QtCore import QPoint, QRect, Qt
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QStyle,
    QStyleOptionButton,
    QVBoxLayout,
    QWidget,
)

import brand
import theme


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_QT_APP = None


def _app():
    global _QT_APP
    _QT_APP = QApplication.instance() or QApplication([])
    return _QT_APP


def _render_indicator(checkbox: QCheckBox, flags: QStyle.StateFlag, size=(42, 24)) -> QImage:
    option = QStyleOptionButton()
    option.initFrom(checkbox)
    option.state = flags
    option.rect = QRect(0, 0, size[0], size[1])
    image = QImage(size[0], size[1], QImage.Format.Format_ARGB32)
    image.fill(QColor(theme.palette().surface))
    painter = QPainter(image)
    try:
        checkbox.style().drawPrimitive(
            QStyle.PrimitiveElement.PE_IndicatorCheckBox,
            option,
            painter,
            checkbox,
        )
    finally:
        painter.end()
    return image


def _render_checkbox(checkbox: QCheckBox, flags: QStyle.StateFlag, bg_hex: str, size=(280, 32)) -> QImage:
    option = QStyleOptionButton()
    option.initFrom(checkbox)
    option.text = checkbox.text()
    option.state = flags
    option.rect = QRect(0, 0, size[0], size[1])
    image = QImage(size[0], size[1], QImage.Format.Format_ARGB32)
    image.fill(QColor(bg_hex))
    painter = QPainter(image)
    try:
        checkbox.style().drawControl(
            QStyle.ControlElement.CE_CheckBox,
            option,
            painter,
            checkbox,
        )
    finally:
        painter.end()
    return image


def _avg_rgb(image: QImage, x0: int, y0: int, x1: int, y1: int) -> tuple[float, float, float]:
    total_r = total_g = total_b = count = 0
    for y in range(y0, y1):
        for x in range(x0, x1):
            c = image.pixelColor(x, y)
            total_r += c.red()
            total_g += c.green()
            total_b += c.blue()
            count += 1
    return (total_r / count, total_g / count, total_b / count)


def _color_distance(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def test_switch_svg_assets_referenced_in_stylesheet_exist():
    for mode in ("dark", "light"):
        css = theme.stylesheet(theme.palette(mode))
        urls = re.findall(r'QCheckBox::indicator[^{]*\{\s*image:\s*url\("([^"]+)"\)', css)
        assert len(urls) == 8, (mode, urls)
        for url in urls:
            path = Path(url)
            assert path.is_file(), (mode, url)
            assert path.parent == brand.brand_asset("wordarc.ico").parent
            assert path.name.startswith(f"switch-{mode}-")
            assert path.suffix == ".svg"


@pytest.mark.parametrize("mode", ["dark", "light"])
def test_switch_indicator_geometry_and_states(mode):
    _app()
    colors = theme.palette(mode)
    cb = QCheckBox("Metin seçim çubuğu")
    cb.setPalette(theme.qt_palette(colors))
    cb.setStyleSheet(theme.stylesheet(colors))
    cb.ensurePolished()
    state = QStyle.StateFlag

    off_img = _render_indicator(cb, state.State_Enabled | state.State_Off)
    on_img = _render_indicator(cb, state.State_Enabled | state.State_On)
    off_hover_img = _render_indicator(cb, state.State_Enabled | state.State_Off | state.State_MouseOver)
    on_hover_img = _render_indicator(cb, state.State_Enabled | state.State_On | state.State_MouseOver)
    off_focus_img = _render_indicator(cb, state.State_Enabled | state.State_Off | state.State_HasFocus)
    on_focus_img = _render_indicator(cb, state.State_Enabled | state.State_On | state.State_HasFocus)
    off_disabled_img = _render_indicator(cb, state.State_Off)
    on_disabled_img = _render_indicator(cb, state.State_On)

    # Indicator rendered into (42x24) centered; track is 38x20 -> x in [2..40), y in [2..22)
    off_left = _avg_rgb(off_img, 10, 9, 15, 15)
    off_right = _avg_rgb(off_img, 27, 9, 32, 15)
    on_left = _avg_rgb(on_img, 10, 9, 15, 15)
    on_right = _avg_rgb(on_img, 27, 9, 32, 15)

    # Off knob sits on the left; on track right side is violet fill (#6D4AFF) and knob sits on right.
    assert _color_distance(off_left, off_right) > 35, (mode, off_left, off_right)
    assert _color_distance(on_left, on_right) > 80, (mode, on_left, on_right)

    # On track fill uses signature purple (blue & red > green).
    assert on_left[2] > on_left[1] + 50, (mode, on_left)
    assert on_left[0] > on_left[1] + 10, (mode, on_left)

    # On knob is light lavender (brighter than track purple).
    assert sum(on_right) > sum(on_left) + 180, (mode, on_right, on_left)

    # Distinct visual state for hover, focus, and disabled in both off and on.
    def diff_pixels(img_a: QImage, img_b: QImage) -> int:
        return sum(
            1
            for y in range(img_a.height())
            for x in range(img_a.width())
            if img_a.pixelColor(x, y) != img_b.pixelColor(x, y)
        )

    assert diff_pixels(off_img, off_hover_img) > 40, mode
    assert diff_pixels(on_img, on_hover_img) > 40, mode
    assert diff_pixels(off_img, off_focus_img) > 40, mode
    assert diff_pixels(on_img, on_focus_img) > 40, mode
    assert diff_pixels(off_img, off_disabled_img) > 40, mode
    assert diff_pixels(on_img, on_disabled_img) > 40, mode


@pytest.mark.parametrize("mode", ["dark", "light"])
def test_switch_focus_and_disabled_rendering_on_full_checkbox(mode):
    _app()
    colors = theme.palette(mode)
    cb = QCheckBox("Windows açıldığında WordArc'ı başlat")
    cb.setPalette(theme.qt_palette(colors))
    cb.setStyleSheet(theme.stylesheet(colors))
    cb.ensurePolished()
    state = QStyle.StateFlag

    normal = _render_checkbox(cb, state.State_Enabled | state.State_On, colors.surface)
    focused = _render_checkbox(cb, state.State_Enabled | state.State_On | state.State_HasFocus, colors.surface)
    disabled = _render_checkbox(cb, state.State_On, colors.surface)

    def diff_pixels(img_a: QImage, img_b: QImage) -> int:
        return sum(
            1
            for y in range(img_a.height())
            for x in range(img_a.width())
            if img_a.pixelColor(x, y) != img_b.pixelColor(x, y)
        )

    assert diff_pixels(normal, focused) > 30, mode
    assert diff_pixels(normal, disabled) > 100, mode


def test_switch_indicator_width_and_keyboard_toggle():
    from PyQt6.QtTest import QTest

    app = _app()
    cb = QCheckBox("Option")
    cb.setStyleSheet(theme.stylesheet(theme.palette("dark")))
    cb.show()
    app.processEvents()
    try:
        option = QStyleOptionButton()
        option.initFrom(cb)
        rect = cb.style().subElementRect(
            QStyle.SubElement.SE_CheckBoxIndicator, option, cb
        )
        assert rect.width() == 38, rect
        assert rect.height() == 20, rect
        assert not cb.isChecked()
        QTest.keyClick(cb, Qt.Key.Key_Space)
        assert cb.isChecked()
        QTest.keyClick(cb, Qt.Key.Key_Space)
        assert not cb.isChecked()
        cb.setEnabled(False)
        QTest.keyClick(cb, Qt.Key.Key_Space)
        assert not cb.isChecked()
    finally:
        cb.close()
        cb.deleteLater()
