"""Settings window."""

import copy
from datetime import datetime
import json
import os
from pathlib import Path
import logging
import sys
import threading

from PyQt6.QtCore import (QCoreApplication, QEasingCurve, QLibraryInfo, QPoint, QPointF, QPropertyAnimation, QSignalBlocker,
                          QRect, QRectF, QSize, Qt, QTimer, QEvent, QTranslator, QUrl, pyqtSignal)
from PyQt6.QtGui import (QColor, QDesktopServices, QFont, QFontMetrics,
                         QGuiApplication, QIcon, QKeySequence, QPainterPath, QPixmap,
                         QShortcut, QPainter, QPen)
from PyQt6.QtSvg import QSvgRenderer
from PyQt6 import sip
from PyQt6.QtWidgets import (
    QAbstractItemView, QAbstractScrollArea, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QFrame, QGraphicsOpacityEffect, QGroupBox,
    QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit,
    QPushButton, QScrollArea, QSizePolicy, QSpinBox, QStackedWidget,
    QStyle, QProgressBar,
    QStyledItemDelegate, QStyleOptionViewItem, QTabWidget, QTabBar, QVBoxLayout, QWidget, QBoxLayout,
)

import api
import asset_cache
import audio
import audio_recorder
import config as cfg
import cuda_libs
import filetranscribe
import i18n
import hotkey
import job_progress
import livespeech
import localspeech
import media_tools
import notes
import overlay
import meeting
import screen_recorder
import screenshot_capture
import sounds
import startup
import theme
import tts_ema
import window_targets
from screenshot_capture import default_save_folder
from brand import BRAND, brand_icon
import vulkan_runtime
from filetranscribe import FileTranscriber
from i18n import t

UI_LANGUAGES = [(label, code) for code, label in i18n.LANGUAGES]
LANGUAGES = [
    ("Detect automatically", "auto"), ("Turkish", "tr"), ("English", "en"),
    ("German", "de"), ("French", "fr"), ("Spanish", "es"), ("Arabic", "ar"),
]
CORNERS = ["bottom-left", "bottom-right", "top-left", "top-right"]
# Starting points for the model box; "Fetch model list" replaces them with
# whatever Gemini offers today.
TRANSCRIBE_MODELS = ["gemini-3.5-flash-lite", "gemini-3.6-flash"]
CLEANUP_MODELS = [
    "gemini-3.5-flash-lite", "gemini-3.6-flash",
]
# Minutes are a harder job than cleanup: an hour of talk has to be read whole
# and turned into decisions, so the starting points are the larger models.
MEETING_MODELS = [
    "gemini-3.6-flash", "gemini-3.5-flash-lite",
]
MEETING_STATUS = {
    "recorded": "waiting to be written up",
    "transcribed": "transcript ready, minutes missing",
    "failed": "failed",
}
# How hard the cleanup model may think before it answers.
# A model that ignores the field simply answers as it always did.
REASONING_LEVELS = [
    ("Model's own default", ""), ("Minimal", "minimal"),
    ("Low", "low"), ("Medium", "medium"), ("High", "high"),
]
AUDIO_FILTER = ("*.mp3 *.wav *.m4a *.ogg *.opus *.flac *.aac *.wma "
                "*.mp4 *.mkv *.webm *.mov *.avi")



def _nav_icon(page_id, color=None):
    """Crisp vector stroke icon for the left navigation rail."""
    if color is None:
        color = theme.palette().text
    paths = {
        "dictation": (
            '<rect x="9" y="3" width="6" height="11" rx="3"/>'
            '<path d="M5.5 11.5a6.5 6.5 0 0 0 13 0"/>'
            '<path d="M12 18v3M8.5 21h7"/>'
        ),
        "notes": (
            '<path d="M6 3h9l4 4v14a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z"/>'
            '<path d="M14 3v5h5"/>'
            '<path d="M8.5 12h7M8.5 16h5"/>'
        ),
        "meeting": (
            '<circle cx="9" cy="8.5" r="3"/>'
            '<path d="M3.5 19a5.5 5.5 0 0 1 11 0"/>'
            '<circle cx="16.5" cy="9.5" r="2.3"/>'
            '<path d="M15.5 14.2a4.3 4.3 0 0 1 5 4.8"/>'
        ),
        "audio_file": (
            '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/>'
            '<path d="M14 3v5h5"/>'
            '<path d="M9 14v2M12 12v6M15 13.5v3"/>'
        ),
        "speak": (
            '<polygon points="4 10 8.5 10 13 6 13 18 8.5 14 4 14"/>'
            '<path d="M16.5 9a4.2 4.2 0 0 1 0 6"/>'
            '<path d="M19 6.5a7.8 7.8 0 0 1 0 11"/>'
        ),
        "audio_record": (
            '<circle cx="12" cy="12" r="8"/>'
            '<path d="M8.5 12v0M10.8 9.5v5M13.2 8v8M15.5 10.5v3"/>'
        ),
        "screen_record": (
            '<rect x="3" y="4.5" width="18" height="13" rx="2"/>'
            '<path d="M8 20.5h8M12 17.5v3"/>'
            '<circle cx="12" cy="11" r="2.6"/>'
        ),
        "screenshot": (
            '<path d="M4 9V6a2 2 0 0 1 2-2h3"/>'
            '<path d="M15 4h3a2 2 0 0 1 2 2v3"/>'
            '<path d="M20 15v3a2 2 0 0 1-2 2h-3"/>'
            '<path d="M9 20H6a2 2 0 0 1-2-2v-3"/>'
            '<circle cx="12" cy="12" r="2.6"/>'
        ),
        "settings": (
            '<line x1="4" y1="7" x2="20" y2="7"/>'
            '<circle cx="9" cy="7" r="2"/>'
            '<line x1="4" y1="12" x2="20" y2="12"/>'
            '<circle cx="15" cy="12" r="2"/>'
            '<line x1="4" y1="17" x2="20" y2="17"/>'
            '<circle cx="10" cy="17" r="2"/>'
        ),
    }
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" '
        f'viewBox="0 0 24 24" fill="none" stroke="{color}" '
        f'stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">'
        f'{paths.get(page_id, "")}</svg>'
    )
    pixmap = QPixmap(40, 40)
    pixmap.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(svg.encode("utf-8"))
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


def _box_button_texts(box):
    """Qt's standard buttons in the user's language.

    QMessageBox ships English button texts (Yes/No/OK) unless the Qt
    translator catalogs are installed, which they are not here, so every
    dialog built below gets its buttons relabelled through t().
    """
    for standard, key in (
        (QMessageBox.StandardButton.Ok, "OK"),
        (QMessageBox.StandardButton.Yes, "Yes"),
        (QMessageBox.StandardButton.No, "No"),
        (QMessageBox.StandardButton.Cancel, "Cancel"),
    ):
        button = box.button(standard)
        if button is not None:
            button.setText(t(key))


def warn_box(parent, title, text):
    box = QMessageBox(QMessageBox.Icon.Warning, title, text,
                      QMessageBox.StandardButton.Ok, parent)
    _box_button_texts(box)
    box.exec()


def info_box(parent, title, text):
    box = QMessageBox(QMessageBox.Icon.Information, title, text,
                      QMessageBox.StandardButton.Ok, parent)
    _box_button_texts(box)
    box.exec()


def confirm_box(parent, title, text):
    box = QMessageBox(
        QMessageBox.Icon.Question, title, text,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        parent,
    )
    box.setDefaultButton(QMessageBox.StandardButton.No)
    _box_button_texts(box)
    return box.exec() == QMessageBox.StandardButton.Yes


_qt_translator = None


def install_qt_translator(app, code):
    """Qt's own strings (context menus, dialog buttons) in the UI language.

    Qt ships the Turkish catalogue next to the PyQt6 package; a frozen build
    carries the same file under its own bundle directory.
    """
    global _qt_translator
    if _qt_translator is not None:
        app.removeTranslator(_qt_translator)
        _qt_translator = None
    if code != "tr":
        return False
    translator = QTranslator(app)
    cached = asset_cache.cached_asset(
        "PyQt6", "Qt6", "translations", "qtbase_tr.qm")
    folders = [
        os.path.join(getattr(sys, "_MEIPASS", ""), "PyQt6", "Qt6", "translations"),
        QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath),
    ]
    if cached.is_file():
        folders.insert(0, str(cached.parent))
    for folder in folders:
        if folder and translator.load("qtbase_tr", folder):
            app.installTranslator(translator)
            _qt_translator = translator
            return True
    return False


class EmptyListWidget(QListWidget):
    """An empty hint without a fake selectable record."""
    def __init__(self, hint):
        super().__init__()
        self.hint = hint
        self.setAccessibleName(hint)

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.count():
            painter = QPainter(self.viewport())
            painter.setPen(QColor(theme.palette().muted))
            painter.drawText(self.viewport().rect().adjusted(12, 8, -12, -8),
                             Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                             self.hint)


class Disclosure(QWidget):
    """A compact section that does not occupy space until requested."""
    def __init__(self, title, widgets, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.toggle = QPushButton(t(title))
        self.toggle.setObjectName("disclosure")
        self.toggle.setCheckable(True)
        self.body = QWidget()
        body = QVBoxLayout(self.body)
        body.setContentsMargins(0, 8, 0, 8)
        for widget in widgets:
            body.addWidget(widget)
        self.body.hide()
        self.toggle.toggled.connect(self._expand)
        layout.addWidget(self.toggle)
        layout.addWidget(self.body)

    def _expand(self, expanded):
        self.body.setVisible(expanded)
        self.body.setMinimumHeight(self.body.layout().minimumSize().height() if expanded else 0)
        self.body.updateGeometry()
        self.updateGeometry()
        QTimer.singleShot(0, self._refresh_scroll_extent)

    def _refresh_scroll_extent(self):
        parent = self.parentWidget()
        while parent is not None:
            if parent.layout() is not None:
                parent.layout().invalidate()
                parent.layout().activate()
            parent.updateGeometry()
            if isinstance(parent, QScrollArea):
                content = parent.widget()
                content.setMinimumHeight(content.layout().minimumSize().height())
                if self.toggle.isChecked():
                    parent.ensureWidgetVisible(self.toggle, 0, 16)
                break
            parent = parent.parentWidget()


class ActionRow(QWidget):
    def __init__(self, source):
        super().__init__()
        self.actions = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.actions.setContentsMargins(0, 0, 0, 0)
        while source.count():
            item = source.takeAt(0)
            if item.widget():
                self.actions.addWidget(item.widget())
    def resizeEvent(self, event):
        needed = sum(self.actions.itemAt(i).widget().sizeHint().width()
                     for i in range(self.actions.count())) + max(0, self.actions.count()-1) * 8
        self.actions.setDirection(QBoxLayout.Direction.TopToBottom if self.width() < needed
                                  else QBoxLayout.Direction.LeftToRight)
        super().resizeEvent(event)


def _pack_lines(widths, available, spacing):
    """Group item indexes into lines that fit ``available`` pixels."""
    lines = []
    current = []
    used = 0
    for index, width in enumerate(widths):
        add = width if not current else width + spacing
        if current and used + add > available:
            lines.append(current)
            current, used = [index], width
        else:
            current.append(index)
            used += add
    if current:
        lines.append(current)
    return lines


class _ReflowRow(QWidget):
    """Common plumbing for rows that re-arrange themselves on width change.

    Children changing visibility (a button shown for one engine only) also
    change the row's need, so Show/Hide events are watched as well.
    """

    def __init__(self, widgets, spacing=6):
        super().__init__()
        self._widgets = [widget for widget in widgets if widget is not None]
        self._spacing = spacing
        self._mode = None
        self._busy = False
        self._base_min_width = {id(widget): widget.minimumWidth()
                                for widget in self._widgets}
        for widget in self._widgets:
            widget.installEventFilter(self)

    def _visible(self):
        # A freshly built child with no parent yet reports hidden even though
        # the caller never hid it; only an explicit hide after the row has
        # adopted it takes it out of the arrangement.
        return [widget for widget in self._widgets
                if widget.parentWidget() is not self or not widget.isHidden()]

    def _reflow(self):
        raise NotImplementedError

    def resizeEvent(self, event):
        self._reflow()
        super().resizeEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self._reflow()

    def event(self, event):
        if event.type() == QEvent.Type.LayoutRequest:
            self._reflow()
        return super().event(event)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Show, QEvent.Type.Hide):
            QTimer.singleShot(0, self._reflow_if_alive)
        return super().eventFilter(watched, event)

    def _reflow_if_alive(self):
        if not sip.isdeleted(self):
            self._reflow()


class _FormRow(_ReflowRow):
    """A form row that wraps instead of squeezing its controls.

    Wide enough for every child's needed width, the first widget takes the
    free width and the rest sit beside it. When it is narrower, the buttons
    wrap below, right-aligned — the same shape the model picker rows already
    use. If the buttons do not all fit on one line below, one that does fit
    stays beside the first widget, so the row stays two lines instead of
    three. Nothing is ever pushed below its text width.
    """

    def __init__(self, widgets, spacing=4):
        super().__init__(widgets, spacing)
        self._lines_layout = QVBoxLayout(self)
        self._lines_layout.setContentsMargins(0, 0, 0, 0)
        self._lines_layout.setSpacing(self._spacing)
        self._line_layouts = []
        self._reflow()

    def _needed(self, widget):
        """Width the widget wants beside neighbours before its text elides."""
        if isinstance(widget, QComboBox):
            metrics = widget.fontMetrics()
            width = widget.sizeHint().width()
            items = [metrics.horizontalAdvance(widget.itemText(row))
                     for row in range(widget.count())]
            if items:
                width -= max(items)
            return width + metrics.horizontalAdvance(widget.currentText())
        return widget.minimumSizeHint().width()

    @staticmethod
    def _plan_lines(visible, widths, width, gap):
        main, rest, rest_widths = visible[0], visible[1:], widths[1:]
        below = _pack_lines(rest_widths, width, gap)
        standard = [[main]] + [[rest[i] for i in line] for line in below]
        if len(standard) <= 2:
            return standard
        # Buttons alone need more than one line below the field: try one
        # that fits beside the field, the rest still wrap underneath.
        used = min(widths[0], width)
        inline = []
        remaining = []
        for widget, need in zip(rest, rest_widths):
            if used + gap + need <= width:
                inline.append(widget)
                used += gap + need
            else:
                remaining.append(widget)
        if not inline:
            return standard
        rest_below = _pack_lines(
            [widget.minimumSizeHint().width() for widget in remaining],
            width, gap)
        candidate = ([[main] + inline]
                     + [[remaining[i] for i in line] for line in rest_below])
        return candidate if len(candidate) < len(standard) else standard

    def _reflow(self):
        if self._busy or not hasattr(self, "_lines_layout"):
            return
        visible = self._visible()
        if not visible:
            return
        widths = [self._needed(widget) for widget in visible]
        gap = self._spacing
        needed = sum(widths) + gap * (len(widths) - 1)
        width = self.width()
        if len(visible) == 1 or width <= 0 or width >= needed:
            lines = [list(visible)]
        else:
            lines = self._plan_lines(visible, widths, width, gap)
        signature = tuple(tuple(id(w) for w in line) for line in lines)
        if signature == self._mode:
            return
        self._mode = signature
        self._busy = True
        try:
            while self._lines_layout.count():
                item = self._lines_layout.takeAt(0)
                sub = item.layout()
                if sub is not None:
                    while sub.count():
                        sub.takeAt(0)
                    sub.setParent(None)
            self._line_layouts = []
            for index, line in enumerate(lines):
                row = QHBoxLayout()
                row.setContentsMargins(0, 0, 0, 0)
                row.setSpacing(gap)
                if index == 0:
                    row.addWidget(line[0], 1)
                    for widget in line[1:]:
                        row.addWidget(widget, 0)
                else:
                    row.addStretch(1)
                    for widget in line:
                        row.addWidget(widget, 0)
                self._lines_layout.addLayout(row)
                self._line_layouts.append(row)
            # While the field shares its line, its own minimum is the text it
            # shows, not the widest item in its list: the layout may shrink it
            # to fit beside the buttons without squeezing them.
            main = visible[0]
            base = self._base_min_width.get(id(main), 0)
            want_min = max(base, widths[0]) if len(lines[0]) > 1 else base
            if main.minimumWidth() != want_min:
                main.setMinimumWidth(want_min)
            self._lines_layout.activate()
            stacked = len(lines) > 1
            self.setMinimumHeight(self._lines_layout.minimumSize().height()
                                  if stacked else 0)
        finally:
            self._busy = False
        self.updateGeometry()


class _FlowRow(_ReflowRow):
    """Buttons that keep their width and wrap to the next line when the row
    is narrower than them all together."""

    def __init__(self, widgets, spacing=8):
        super().__init__(widgets, spacing)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(self._spacing)
        self._grid.setVerticalSpacing(self._spacing)
        self._reflow()

    def _reflow(self):
        if self._busy or not hasattr(self, "_grid"):
            return
        visible = self._visible()
        if not visible:
            return
        widths = [max(widget.minimumSizeHint().width(), widget.minimumWidth())
                  for widget in visible]
        width = self.width()
        if width <= 0:
            lines = [list(range(len(visible)))]
        else:
            lines = _pack_lines(widths, width, self._spacing)
        signature = tuple(tuple(id(visible[i]) for i in line) for line in lines)
        if signature == self._mode:
            return
        self._mode = signature
        self._busy = True
        try:
            while self._grid.count():
                self._grid.takeAt(0)
            for row, line in enumerate(lines):
                for column, index in enumerate(line):
                    self._grid.addWidget(visible[index], row, column)
            spacer = max(len(line) for line in lines)
            for column in range(max(spacer + 1, self._grid.columnCount())):
                self._grid.setColumnStretch(column, 1 if column == spacer else 0)
            self._grid.activate()
            self.setMinimumHeight(self._grid.minimumSize().height() if len(lines) > 1 else 0)
        finally:
            self._busy = False
        self.updateGeometry()


class _ColumnGrid(_ReflowRow):
    """A button grid whose column count drops until every button fits.

    Five mode pills sit in three columns while the card is wide; a narrower
    card falls back to two columns rather than squeezing the longest label.
    """

    def __init__(self, widgets, max_columns=3, spacing=6):
        super().__init__(widgets, spacing)
        self._max_columns = max_columns
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(self._spacing)
        self._reflow()

    def _needed(self, visible, columns):
        widths = [0] * columns
        for index, widget in enumerate(visible):
            column = index % columns
            widths[column] = max(widths[column],
                                 widget.minimumSizeHint().width())
        return sum(widths) + self._spacing * (columns - 1)

    def _reflow(self):
        if self._busy or not hasattr(self, "_grid"):
            return
        visible = self._visible()
        if not visible:
            return
        width = self.width()
        if width <= 0:
            columns = min(self._max_columns, len(visible))
        else:
            columns = 1
            for candidate in range(min(self._max_columns, len(visible)), 0, -1):
                if self._needed(visible, candidate) <= width:
                    columns = candidate
                    break
        signature = (columns, tuple(id(widget) for widget in visible))
        if signature == self._mode:
            return
        self._mode = signature
        self._busy = True
        try:
            while self._grid.count():
                self._grid.takeAt(0)
            for index, widget in enumerate(visible):
                self._grid.addWidget(widget, index // columns,
                                     index % columns)
            self._grid.activate()
            self.setMinimumHeight(
                max(self._grid.minimumSize().height(), self._grid.sizeHint().height())
                if columns < len(visible) else 0)
        finally:
            self._busy = False
        self.updateGeometry()


class _WrappedLabel(QLabel):
    """A word-wrapped label whose minimum height follows its wrapped lines.

    Qt gives a wrapped label a one-line minimum height, so a tight card
    squeezed the rows above it instead of growing taller. Recomputing the
    minimum from heightForWidth keeps the text whole and lets the enclosing
    scroll area do the scrolling.
    """

    def __init__(self, text=""):
        super().__init__(text)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def resizeEvent(self, event):
        self._fit_height()
        super().resizeEvent(event)

    def setText(self, text):
        super().setText(text)
        self._fit_height()

    def _fit_height(self):
        if self.width() <= 0:
            return
        needed = self.heightForWidth(self.width()) if self.text() else 0
        needed = max(0, needed)
        if self.minimumHeight() != needed:
            self.setMinimumHeight(needed)


class WaveAccent(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumWidth(64)
        self.setFixedHeight(32)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.palette().violet))
            for index, height in enumerate((3, 6, 10, 5, 14, 8, 4, 11, 6, 3)):
                x = self.width() // 2 - 29 + index * 6
                painter.drawRoundedRect(x, 16 - height, 4, height * 2, 2, 2)


class AudioDropArea(QWidget):
    dropped = pyqtSignal(str)
    extensions = frozenset(pattern[1:] for pattern in AUDIO_FILTER.split())

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.highlight = False

    def paintEvent(self, event):
        colors = theme.palette()
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setBrush(QColor(colors.selected if self.highlight else colors.window))
            painter.setPen(QPen(QColor(colors.violet), 2 if self.highlight else 1,
                                Qt.PenStyle.SolidLine if self.highlight else Qt.PenStyle.DashLine))
            painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 12, 12)

    def _path(self, event):
        urls = event.mimeData().urls()
        if len(urls) != 1 or not urls[0].isLocalFile():
            return None
        path = os.path.normpath(urls[0].toLocalFile())
        if os.path.splitext(path)[1].lower() in self.extensions and os.path.isfile(path):
            return path
        return None

    def dragEnterEvent(self, event):
        if self._path(event) and event.possibleActions() & Qt.DropAction.CopyAction:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.highlight = True
            self.update()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self.highlight and event.possibleActions() & Qt.DropAction.CopyAction:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self.highlight = False
        self.update()

    def dropEvent(self, event):
        self.highlight = False
        self.update()
        path = self._path(event)
        if path and event.possibleActions() & Qt.DropAction.CopyAction:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.dropped.emit(path)
        else:
            event.ignore()


class Workspace(QWidget):
    """Two panes on desktop; one selectable pane on small windows."""
    def __init__(self, left, right):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.selector = QTabBar()
        self.selector.addTab(t("Controls"))
        self.selector.addTab(t("Details"))
        self.selector.setExpanding(False)
        self.selector.hide()
        layout.addWidget(self.selector)
        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.columns.setContentsMargins(0, 0, 0, 0)
        self.columns.setSpacing(16)
        self.panes = []
        for panel in (left, right):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            panel.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            scroll.setWidget(panel)
            self.columns.addWidget(scroll, 1)
            self.panes.append(scroll)
        layout.addLayout(self.columns, 1)
        self.selector.currentChanged.connect(self._reflow)

    def _reflow(self, *_):
        # The panes sit beside the navigation rail now, so they get ~200 px
        # less than the full window: a full-window breakpoint would collapse
        # them on ordinary desktop sizes.
        narrow = self.width() < 560
        self.selector.setVisible(narrow)
        for index, pane in enumerate(self.panes):
            pane.setVisible(not narrow or self.selector.currentIndex() == index)

    def resizeEvent(self, event):
        self._reflow()
        super().resizeEvent(event)


class PanelTabs(QTabWidget):
    """Local pages reserve their own space rather than growing the main page.

    Scroll areas are a fallback for genuinely short windows. At desktop sizes
    each selected form fits; only transcript editors and lists need scrolling.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("panelTabs")
        self.setDocumentMode(True)
        # A hidden page's minimum height must not force its whole pane to
        # scroll. The selected page owns the available space and its fallback.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

    def add_panel(self, title, widget):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        widget.setMinimumWidth(0)
        widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        scroll.setWidget(widget)
        return self.addTab(scroll, t(title))


class _CurrentPageStack(QWidget):
    """A page stack as tall as the page it shows, not as its tallest page.

    QStackedWidget sizes itself (and its height-for-width) for every page at
    once, so a short section inherited the height of the longest one and the
    scroller ran on past its last card into empty space. Here only the
    visible page is in the layout: hidden widgets take no room.
    """

    currentChanged = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        self._pages = []
        self._current = -1

    def addWidget(self, widget):
        self._pages.append(widget)
        self._layout.addWidget(widget)
        if self._current < 0:
            self._current = 0
        else:
            widget.hide()
        return len(self._pages) - 1

    def count(self):
        return len(self._pages)

    def widget(self, index):
        return self._pages[index] if 0 <= index < len(self._pages) else None

    def indexOf(self, widget):
        return self._pages.index(widget) if widget in self._pages else -1

    def currentIndex(self):
        return self._current

    def currentWidget(self):
        return self.widget(self._current)

    def setCurrentIndex(self, index):
        if not 0 <= index < len(self._pages) or index == self._current:
            return
        previous = self.currentWidget()
        self._current = index
        self._pages[index].show()
        if previous is not None:
            previous.hide()
        self.currentChanged.emit(index)


class _FitHeightList(QListWidget):
    """A rail that ends right below its last row.

    A plain list fills the whole column, so a five-row menu drew a framed
    panel down to the bottom of the window and grew with every resize. This
    one asks for its rows' height; a window shorter than that still gets a
    scrolling rail, because the minimum stays small.
    """

    def content_height(self):
        rows = sum(self.sizeHintForRow(row) for row in range(self.count())
                   if not self.isRowHidden(row))
        chrome = self.height() - self.viewport().height()
        if not self.isVisible() or chrome <= 0:
            margins = self.contentsMargins()
            chrome = margins.top() + margins.bottom()
            viewport = self.viewportMargins()
            chrome += viewport.top() + viewport.bottom()
        return rows + max(0, chrome) + 2

    def sizeHint(self):
        return QSize(super().sizeHint().width(), self.content_height())

    def minimumSizeHint(self):
        return QSize(super().minimumSizeHint().width(),
                     min(self.content_height(), 120))

    def showEvent(self, event):
        super().showEvent(event)
        # The frame chrome is only known once the style has laid it out.
        self.updateGeometry()


class _ShortcutRow(QFrame):
    def __init__(self, label, field, clear, link):
        super().__init__()
        self.setObjectName("shortcutRow")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        horizontal = QBoxLayout.Direction.LeftToRight
        self._layout = QBoxLayout(horizontal, self)
        self._layout.setContentsMargins(4, 8, 4, 8)
        self._layout.setSpacing(8)
        self._controls = QBoxLayout(horizontal)
        self._controls.setSpacing(8)
        self._keys = QHBoxLayout()
        self._keys.setSpacing(8)
        field.setMaximumWidth(200)
        self._keys.addWidget(field, 1, Qt.AlignmentFlag.AlignTop)
        self._keys.addWidget(clear, 0, Qt.AlignmentFlag.AlignTop)
        self._controls.addLayout(self._keys)
        self._controls.addWidget(link, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._layout.addWidget(label, 1)
        self._layout.addLayout(self._controls)
        self._label = label
        self._link = link
        self._field = field
        self._clear = clear

    def resizeEvent(self, event):
        horizontal = QBoxLayout.Direction.LeftToRight
        vertical = QBoxLayout.Direction.TopToBottom
        width = self.contentsRect().width() - 8
        link_width = self._link.sizeHint().width()
        self._layout.setDirection(horizontal if width >= 420 + link_width else vertical)
        self._controls.setDirection(horizontal if width >= 156 + link_width else vertical)
        self._fit_height()
        super().resizeEvent(event)

    def event(self, event):
        if event.type() == QEvent.Type.LayoutRequest:
            self._fit_height()
        return super().event(event)

    def _fit_height(self):
        # Compute wrapped height explicitly so QBoxLayout never clips multi-line
        # descriptions or squeezes the key box underneath them.
        margins = self._layout.contentsMargins()
        inner_w = max(80, self.width() - margins.left() - margins.right())
        spacing = self._layout.spacing()
        lbl_h = self._label.sizeHint().height()
        if self._label.hasHeightForWidth():
            lbl_h = max(lbl_h, self._label.heightForWidth(inner_w))
        key_h = max(self._field.sizeHint().height(), self._clear.sizeHint().height(), 32)
        link_h = max(self._link.sizeHint().height(), 32)
        if self._controls.direction() == QBoxLayout.Direction.TopToBottom:
            ctrl_h = key_h + self._controls.spacing() + link_h
        else:
            ctrl_h = max(key_h, link_h)
        if self._layout.direction() == QBoxLayout.Direction.TopToBottom:
            height = margins.top() + margins.bottom() + lbl_h + spacing + ctrl_h + 6
        else:
            height = margins.top() + margins.bottom() + max(lbl_h, ctrl_h) + 4
        # The enclosing drawer stacks these rows in a scrolling column grid;
        # that grid can allocate only the row's minimumHeight when it
        # reflows to a single column, so never reserve less than what the
        # box layout itself needs for the current directions at this width.
        height = max(height, self._layout.totalHeightForWidth(self.width()))
        if self.minimumHeight() != height:
            self.setMinimumHeight(height)
            self.updateGeometry()


class _NoteItemDelegate(QStyledItemDelegate):
    """Crisp full-width card row for the Notes list."""

    NOTE_ROLE = Qt.ItemDataRole.UserRole + 2

    def sizeHint(self, option, index):
        return QSize(max(220, option.rect.width()), 84)

    def paint(self, painter, option, index):
        note = index.data(self.NOTE_ROLE)
        if not isinstance(note, dict):
            super().paint(painter, option, index)
            return
        colors = theme.palette()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(option.rect).adjusted(3, 3, -3, -3)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if selected:
            bg = QColor(colors.selected)
            border = QColor(colors.primary)
            border.setAlpha(190)
        elif hovered:
            bg = QColor(colors.hover)
            border = QColor(colors.border)
        else:
            bg = QColor(colors.surface_alt)
            border = QColor(colors.border)
            border.setAlpha(115)
        path = QPainterPath()
        path.addRoundedRect(rect, 10, 10)
        painter.fillPath(path, bg)
        painter.setPen(QPen(border, 1.0))
        painter.drawPath(path)

        # Left status glyph: done emerald check, pinned amber dot, or subtle ring
        gx = rect.left() + 16
        gy = rect.top() + 21
        is_done = bool(note.get("done"))
        is_pinned = bool(note.get("pinned"))
        if is_done:
            pen = QPen(QColor(colors.success), 1.9)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawPolyline(
                QPointF(gx - 4.5, gy + 0.5),
                QPointF(gx - 1.2, gy + 3.8),
                QPointF(gx + 4.8, gy - 3.6),
            )
        elif is_pinned:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colors.warning))
            painter.drawEllipse(QPointF(gx, gy), 4.4, 4.4)
        else:
            painter.setPen(QPen(QColor(colors.muted), 1.35))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(gx, gy), 4.2, 4.2)

        text_left = rect.left() + 32
        right_pad = 14.0

        # Timestamp (right-aligned on top row)
        stamp = (note.get("updated_at") or note.get("created_at") or "")
        short_stamp = ""
        if "T" in stamp:
            date_part, time_part = stamp.split("T", 1)
            time_hhmm = time_part[:5]
            today_iso = datetime.now().date().isoformat()
            if date_part == today_iso:
                short_stamp = time_hhmm
            else:
                short_stamp = f"{date_part[5:]} · {time_hhmm}"
        meta_font = QFont(option.font)
        meta_font.setPointSizeF(8.3)
        meta_metrics = QFontMetrics(meta_font)
        stamp_w = meta_metrics.horizontalAdvance(short_stamp) + 8 if short_stamp else 0
        if short_stamp:
            painter.setFont(meta_font)
            painter.setPen(QColor(colors.muted))
            painter.drawText(
                QRectF(rect.right() - right_pad - stamp_w, rect.top() + 10, stamp_w, 22),
                int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight),
                short_stamp,
            )

        title_width = max(60.0, rect.width() - 32.0 - right_pad - stamp_w - 8.0)
        title_font = QFont(option.font)
        title_font.setPointSizeF(10.0)
        title_font.setWeight(QFont.Weight.DemiBold)
        title_font.setStrikeOut(is_done)
        painter.setFont(title_font)
        painter.setPen(QColor(colors.muted if is_done else colors.text))
        title = (note.get("title") or t("Untitled note")).strip()
        if is_pinned:
            title = f"★ {title}"
        title_metrics = QFontMetrics(title_font)
        painter.drawText(
            QRectF(text_left, rect.top() + 10, title_width, 22),
            int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
            title_metrics.elidedText(title, Qt.TextElideMode.ElideRight, int(title_width)),
        )

        # Preview line
        body_width = max(60.0, rect.width() - 32.0 - right_pad)
        body_font = QFont(option.font)
        body_font.setPointSizeF(9.0)
        painter.setFont(body_font)
        painter.setPen(QColor(colors.muted))
        raw_body = " ".join((note.get("body") or "").split())
        preview = raw_body or t("Empty note")
        body_metrics = QFontMetrics(body_font)
        painter.drawText(
            QRectF(text_left, rect.top() + 33, body_width, 20),
            int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
            body_metrics.elidedText(preview, Qt.TextElideMode.ElideRight, int(body_width)),
        )

        # Bottom row: tags (left) + duration/engine pill (right)
        tags = note.get("tags") or []
        tag_text = "  ".join(f"#{tg}" for tg in tags[:5])
        dur = float(note.get("duration") or 0.0)
        eng = (note.get("stt_engine") or "").strip()
        badge_parts = []
        if dur > 0:
            mins, secs = divmod(int(dur), 60)
            badge_parts.append(f"{mins}:{secs:02d}")
        if eng:
            badge_parts.append(eng)
        badge_text = " · ".join(badge_parts)
        badge_w = meta_metrics.horizontalAdvance(badge_text) + 8 if badge_text else 0
        painter.setFont(meta_font)
        if badge_text:
            painter.setPen(QColor(colors.muted))
            painter.drawText(
                QRectF(rect.right() - right_pad - badge_w, rect.top() + 55, badge_w, 18),
                int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight),
                badge_text,
            )
        if tag_text:
            tag_w = max(40.0, body_width - badge_w - 8.0)
            painter.setPen(QColor(colors.violet))
            painter.drawText(
                QRectF(text_left, rect.top() + 55, tag_w, 18),
                int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                meta_metrics.elidedText(tag_text, Qt.TextElideMode.ElideRight, int(tag_w)),
            )
        painter.restore()


class _NavGroupDelegate(QStyledItemDelegate):
    """Draw compact section group headers above designated left-rail items."""

    GROUP_ROLE = Qt.ItemDataRole.UserRole + 1
    FULL_TITLE_ROLE = Qt.ItemDataRole.UserRole + 3
    HEADER_HEIGHT = 24
    COLLAPSED_GAP = 10

    def __init__(self, parent=None):
        super().__init__(parent)
        self.collapsed = False

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        group = index.data(self.GROUP_ROLE)
        if group:
            extra = (self.COLLAPSED_GAP if index.row() > 0 else 0) if self.collapsed else self.HEADER_HEIGHT
            size = QSize(size.width(), size.height() + extra)
        return size

    def paint(self, painter, option, index):
        group = index.data(self.GROUP_ROLE)
        if not group:
            super().paint(painter, option, index)
            return
        pal = theme.palette()
        if self.collapsed:
            if index.row() > 0:
                painter.save()
                painter.setPen(QColor(pal.border))
                y_sep = option.rect.top() + self.COLLAPSED_GAP // 2
                painter.drawLine(option.rect.left() + 8, y_sep, option.rect.right() - 8, y_sep)
                painter.restore()
                shifted = QStyleOptionViewItem(option)
                shifted.rect = option.rect.adjusted(0, self.COLLAPSED_GAP, 0, 0)
                super().paint(painter, shifted, index)
            else:
                super().paint(painter, option, index)
            return
        painter.save()
        if index.row() > 0:
            painter.setPen(QColor(pal.border))
            y_sep = option.rect.top() + 4
            painter.drawLine(option.rect.left() + 8, y_sep, option.rect.right() - 8, y_sep)
        font = QFont(option.font)
        font.setPointSize(max(8, font.pointSize() - 2))
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(pal.muted))
        label_rect = QRect(
            option.rect.left() + 10,
            option.rect.top() + (7 if index.row() > 0 else 4),
            max(0, option.rect.width() - 20),
            self.HEADER_HEIGHT - 6,
        )
        painter.drawText(label_rect, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), str(group).upper())
        painter.restore()

        shifted = QStyleOptionViewItem(option)
        shifted.rect = option.rect.adjusted(0, self.HEADER_HEIGHT, 0, 0)
        super().paint(painter, shifted, index)


class _NoteEditorDialog(QDialog):
    """Popup editor dialog for reading, editing and managing a single note."""

    closed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("toolSettingsDialog")
        self.setWindowTitle(t("Selected note"))
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.setMinimumSize(520, 440)
        self.resize(640, 520)

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)

    def reject(self):
        self.closed.emit()
        super().reject()


class SettingsDrawer(QDialog):
    """Uniform fixed-size contextual settings popup for a tool page.

    Every tool page opens a separate dialog instance with identical dimensions
    (720×560, clamped to the available screen on small displays) so settings
    stay legible and visually consistent across tabs.
    """

    POPUP_WIDTH = 720
    POPUP_HEIGHT = 560

    closed = pyqtSignal()
    save_requested = pyqtSignal()

    def __init__(self, title, cards, parent=None):
        super().__init__(parent)
        self.setObjectName("toolSettingsDialog")
        self.setWindowTitle(title)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.setModal(True)
        self.setFixedSize(*self._target_size(parent))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        header = QFrame()
        header.setObjectName("toolSettingsHeader")
        head = QHBoxLayout(header)
        head.setContentsMargins(18, 12, 14, 12)
        head.setSpacing(10)
        heading = QLabel(title)
        heading.setObjectName("drawerTitle")
        heading.setWordWrap(True)
        head.addWidget(heading, 1)
        close_btn = QPushButton("×")
        close_btn.setObjectName("drawerCloseButton")
        close_btn.setFixedSize(28, 28)
        close_btn.setToolTip(t("Close"))
        close_btn.clicked.connect(self._close)
        head.addWidget(close_btn)
        outer.addWidget(header)

        scroll = QScrollArea()
        scroll.setObjectName("toolSettingsScroll")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        body_wrap = QWidget()
        body_layout = QVBoxLayout(body_wrap)
        body_layout.setContentsMargins(16, 14, 16, 14)
        body_layout.setSpacing(12)
        for card in cards:
            card.setMinimumWidth(0)
            card.setSizePolicy(
                QSizePolicy.Policy.Expanding,
                QSizePolicy.Policy.Preferred,
            )
            body_layout.addWidget(card)
        body_layout.addStretch(1)
        scroll.setWidget(body_wrap)
        outer.addWidget(scroll, 1)

        footer = QFrame()
        footer.setObjectName("toolSettingsFooter")
        foot = QHBoxLayout(footer)
        foot.setContentsMargins(18, 10, 16, 10)
        foot.setSpacing(8)
        foot.addStretch(1)
        cancel_btn = QPushButton(t("Close"))
        cancel_btn.clicked.connect(self._close)
        save_btn = QPushButton(t("Save"))
        save_btn.setObjectName("saveButton")
        save_btn.clicked.connect(self._on_save)
        foot.addWidget(cancel_btn)
        foot.addWidget(save_btn)
        outer.addWidget(footer)
        self.hide()

    @classmethod
    def _target_size(cls, parent):
        width, height = cls.POPUP_WIDTH, cls.POPUP_HEIGHT
        if os.environ.get("QT_QPA_PLATFORM", "") != "offscreen":
            screen = (parent.screen() if parent is not None else None) or QGuiApplication.primaryScreen()
            if screen is not None:
                avail = screen.availableGeometry()
                width = min(width, max(480, avail.width() - 48))
                height = min(height, max(360, avail.height() - 72))
        return width, height

    def _center_on_parent(self):
        parent = self.parentWidget()
        if parent is None:
            return
        center = parent.frameGeometry().center()
        geo = self.frameGeometry()
        geo.moveCenter(center)
        screen = parent.screen() or QGuiApplication.primaryScreen()
        if screen is not None and os.environ.get("QT_QPA_PLATFORM", "") != "offscreen":
            avail = screen.availableGeometry()
            x = max(avail.left() + 8, min(geo.left(), avail.right() - geo.width() - 8))
            y = max(avail.top() + 8, min(geo.top(), avail.bottom() - geo.height() - 8))
            self.move(x, y)
            return
        self.move(geo.topLeft())

    def showEvent(self, event):  # noqa: N802 (Qt naming)
        self.setFixedSize(*self._target_size(self.parentWidget()))
        self._center_on_parent()
        super().showEvent(event)

    def _on_save(self):
        self.save_requested.emit()

    def _close(self):
        self.hide()
        self.closed.emit()

    def reject(self):
        self._close()

    def closeEvent(self, event):  # noqa: N802 (Qt naming)
        event.accept()
        self.closed.emit()


class ActivityProgressBar(QFrame):
    """Compact unified progress strip shown across the bottom footer."""

    stop_requested = pyqtSignal(str)
    HOLD_DONE_MS = 4500

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("activityBar")
        self.setProperty("failed", "false")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._current_job_id = ""
        self._jobs = {}
        self._hold = QTimer(self)
        self._hold.setSingleShot(True)
        self._hold.timeout.connect(self._hide_if_idle)

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 6, 10, 6)
        row.setSpacing(10)

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(3)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(10)
        self.stage_label = QLabel("")
        self.stage_label.setObjectName("activityTitle")
        self.stage_label.setMinimumWidth(0)
        self.stage_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.meta_label = QLabel("")
        self.meta_label.setObjectName("activityMeta")
        self.meta_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(self.stage_label, 1)
        top.addWidget(self.meta_label, 0)
        col.addLayout(top)

        self.bar = QProgressBar()
        self.bar.setObjectName("activityProgress")
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)
        col.addWidget(self.bar)
        row.addLayout(col, 1)

        self.stop_button = QPushButton(t("Stop"))
        self.stop_button.setObjectName("activityStopButton")
        self.stop_button.clicked.connect(lambda: self.stop_requested.emit(self._current_job_id))
        row.addWidget(self.stop_button, 0)
        self.hide()

    def update_job(self, info: job_progress.JobProgress):
        if info.active:
            self._jobs[info.job_id] = info
            self._hold.stop()
            self._render(info)
            return
        self._jobs.pop(info.job_id, None)
        if self._jobs:
            latest = max(self._jobs.values(), key=lambda j: j.timestamp)
            self._render(latest)
            return
        self._render(info)
        self._hold.start(self.HOLD_DONE_MS)

    def _hide_if_idle(self):
        if not self._jobs:
            self._current_job_id = ""
            self.hide()

    def clear_job(self, job_id):
        """Remove an active job without showing a completion banner."""
        self._jobs.pop(job_id, None)
        if self._jobs:
            latest = max(self._jobs.values(), key=lambda j: j.timestamp)
            self._render(latest)
            return
        if self._current_job_id == job_id:
            self._hold.stop()
            self._current_job_id = ""
            self.hide()

    def _render(self, info: job_progress.JobProgress):
        self._current_job_id = info.job_id
        lang = i18n.language()
        failed_flag = "true" if info.failed else "false"
        if self.property("failed") != failed_flag:
            self.setProperty("failed", failed_flag)
            self.style().unpolish(self)
            self.style().polish(self)

        title = f"{info.title}: {info.stage}" if info.title and info.stage else (info.stage or info.title)
        if info.total_seconds > 0 and info.done_seconds > 0 and info.active:
            title += f" ({job_progress.format_duration_tr(info.done_seconds, lang)} / {job_progress.format_duration_tr(info.total_seconds, lang)})"
        self.stage_label.setText(title)
        self.stage_label.setToolTip(f"{title}\n{info.detail}".strip() if info.detail else title)

        parts = []
        if info.percent is not None:
            pct = max(0.0, min(100.0, float(info.percent)))
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(round(pct * 10)))
            parts.append(f"%{int(round(pct))}" if lang == "tr" else f"{int(round(pct))}%")
        elif info.active:
            self.bar.setRange(0, 0)
        else:
            self.bar.setRange(0, 1000)
            self.bar.setValue(0 if info.failed else 1000)

        if info.detail and not info.active:
            parts.append(info.detail)
        elif info.active:
            if info.speed is not None and info.speed > 0:
                parts.append(job_progress.format_speed(info.speed, lang))
            if info.eta_seconds is not None:
                parts.append(t("{eta} left", eta=job_progress.format_duration_tr(info.eta_seconds, lang)))
            elif info.elapsed_seconds is not None and info.elapsed_seconds >= 1.0:
                parts.append(job_progress.format_duration_tr(info.elapsed_seconds, lang))
            if info.detail and not parts:
                parts.append(info.detail)
        self.meta_label.setText(" · ".join(parts))
        self.stop_button.setVisible(bool(info.active and info.cancellable))
        self.show()


class SaveBanner(QFrame):
    """The strip a save shows in the top header gap, then takes away itself.

    A save does not need an answer from anyone: the settings are already on
    disk, so the window keeps working and the confirmation leaves on its own.
    Nothing here accepts a click, and nothing has to be dismissed.
    """

    HEIGHT = 46
    HOLD_MS = 2400
    FADE_IN_MS = 150
    FADE_OUT_MS = 320

    def __init__(self, parent, anchor=None):
        super().__init__(parent)
        self.setObjectName("saveBanner")
        # The exact Save button to park by. Never looked up by objectName:
        # several page buttons share "primaryButton", and findChild returns
        # whichever comes first — that is why the pill used to jump around.
        self._anchor = anchor
        if parent is not None:
            parent.installEventFilter(self)
        self.setFixedHeight(self.HEIGHT)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        row = QHBoxLayout(self)
        row.setContentsMargins(13, 0, 13, 0)
        row.setSpacing(10)
        self.mark = QLabel("✓")
        self.mark.setObjectName("saveBannerMark")
        self.mark.setFixedSize(26, 26)
        self.mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.mark)
        self.label = QLabel("")
        self.label.setObjectName("saveBannerText")
        row.addWidget(self.label)
        row.addStretch(1)
        self._opacity = QGraphicsOpacityEffect(self)
        self._opacity.setOpacity(0.0)
        self.setGraphicsEffect(self._opacity)
        self._animation = QPropertyAnimation(self._opacity, b"opacity", self)
        self._animation.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self._animation.finished.connect(self._after_animation)
        self._hold = QTimer(self)
        self._hold.setSingleShot(True)
        self._hold.timeout.connect(self.fade_out)
        self.hide()

    def show_saved(self, text):
        self.label.setText(text)
        self.place()
        self.show()
        self.raise_()
        self._hold.stop()
        self._animate(1.0, self.FADE_IN_MS)
        self._hold.start(self.FADE_IN_MS + self.HOLD_MS)
        # A save straight after opening can land before the first layout:
        # the button row has no final geometry yet and the pill parks in
        # the wrong place until the next save. Re-place once settled.
        QTimer.singleShot(0, self._replace_when_settled)

    def _replace_when_settled(self):
        if self.isVisible():
            self.place()

    def fade_out(self):
        self._animate(0.0, self.FADE_OUT_MS)

    def place(self):
        """Float centered in the top header gap between brand and controls."""
        window = self.parentWidget()
        if window is None:
            return
        width = min(400, max(180, self.sizeHint().width()))
        margin = 16
        header_rule = getattr(window, "_header_rule", None)
        if header_rule is not None:
            brand_label = getattr(window, "brand_name_label", None)
            header_lang = getattr(window, "header_lang", None)
            rule_y = header_rule.mapTo(window, QPoint(0, 0)).y()
            if brand_label is not None and header_lang is not None:
                left_edge = brand_label.mapTo(window, QPoint(brand_label.width(), 0)).x() + 14
                # header_lang sits to the right of its muted "Language" caption;
                # walk header_lang's own parent layout so the pill never overlaps it.
                right_widget = header_lang
                lang_parent = header_lang.parentWidget()
                parent_layout = lang_parent.layout() if lang_parent is not None else None
                if parent_layout is not None:
                    for idx in range(parent_layout.count()):
                        item = parent_layout.itemAt(idx)
                        if item is not None and item.widget() is header_lang and idx > 0:
                            prev = parent_layout.itemAt(idx - 1)
                            if prev is not None and prev.widget() is not None:
                                right_widget = prev.widget()
                            break
                right_edge = right_widget.mapTo(window, QPoint(0, 0)).x() - 14
                # Narrow windows can leave less horizontal room in the header;
                # fall back cleanly just below the header rule, still centered.
                if right_edge - left_edge >= 180:
                    width = min(width, right_edge - left_edge)
                    left = left_edge + (right_edge - left_edge - width) // 2
                    top = max(8, (rule_y - self.HEIGHT) // 2)
                    self.setGeometry(left, top, width, self.HEIGHT)
                    return
            left = max(margin, (window.width() - width) // 2)
            top = min(max(8, rule_y + 10), max(0, window.height() - self.HEIGHT - 8))
            self.setGeometry(left, top, width, self.HEIGHT)
            return
        left = max(margin, (window.width() - width) // 2)
        self.setGeometry(left, 16, width, self.HEIGHT)

    def eventFilter(self, watched, event):  # noqa: N802 (Qt naming)
        if (watched is self.parentWidget() and self.isVisible()
                and event.type() in (QEvent.Type.Resize, QEvent.Type.Move,
                                     QEvent.Type.LayoutRequest)):
            self.place()
        return super().eventFilter(watched, event)

    # ---- internals -----------------------------------------------------

    def _animate(self, target, msec):
        self._animation.stop()
        self._animation.setDuration(msec)
        self._animation.setStartValue(self._opacity.opacity())
        self._animation.setEndValue(target)
        self._animation.start()

    def _after_animation(self):
        if self._opacity.opacity() <= 0.01:
            self.hide()


# What a device card says under the name. The keys are what audio.py guesses
# and the values are the text handed to t(), so the guess itself stays out of
# the translation table and only the one word that changes is in it.
CONNECTION_LABELS = {
    "bluetooth": "Bluetooth",
    "usb": "USB",
    "built-in": "Built-in",
}


class DeviceCardDelegate(QStyledItemDelegate):
    """Draws a device row as a card: the name, and under it how it is connected.

    One line per device was not enough to tell two rows apart — a machine with a
    headset, a USB interface and a laptop array shows three near-identical
    names, and the user has to open each one to find out. The second line says
    what the first one leaves out.

    The card only appears when there are enough rows to need it. A two-item
    box (Cloud/Local, a language) would spend twice the height saying less.
    """

    # Below this, the plain single-line row is the better look: there is no
    # scrolling to do and nothing to disambiguate.
    MIN_ROWS_FOR_CARDS = 5

    # The air around a card's two lines. sizeHint() and paint() both use these,
    # so the height promised and the height drawn can never drift apart.
    PAINT_PADDING_TOP = 5
    PAINT_PADDING_BOTTOM = 6
    PAINT_PADDING_X = 10
    BAR_WIDTH = 3

    def __init__(self, parent=None):
        super().__init__(parent)
        self._connection_text = {}

    def set_connection_text(self, index, text):
        """The second line for one row, or "" for none."""
        self._connection_text[index] = text or ""
        view = self.parent()
        if isinstance(view, QAbstractItemView):
            view.viewport().update()

    def set_connection_text_map(self, mapping):
        """Replace every row's second line at once."""
        self._connection_text = {int(i): (text or "")
                                 for i, text in mapping.items()}

    def connection_text(self, index):
        return self._connection_text.get(index, "")

    def sizeHint(self, option, index):
        hint = super().sizeHint(option, index)
        sub = self.connection_text(index.row())
        if not sub:
            return hint
        metrics = option.fontMetrics
        small = QFont(option.font)
        small.setPointSizeF(max(8.0, option.font.pointSizeF() - 1.5))
        small_metrics = QFontMetrics(small)
        # Both lines at their own leading, plus the padding paint() draws
        # around them, plus a few pixels so the last row is never the one that
        # gets clipped: metrics.lineSpacing() alone measured 5px short per card
        # and every second line sat on the row below it.
        height = (metrics.lineSpacing() + small_metrics.lineSpacing()
                  + self.PAINT_PADDING_TOP + self.PAINT_PADDING_BOTTOM + 2)
        return QSize(hint.width(), max(hint.height(), height))

    def paint(self, painter, option, index):
        sub = self.connection_text(index.row())
        if not sub:
            super().paint(painter, option, index)
            return

        painter.save()
        # The theme can be switched with the window open, so the palette is
        # read here rather than captured when the delegate was built.
        colors = theme.palette()
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if selected:
            painter.fillRect(option.rect, QColor(colors.selected))
            # The bar is what makes the chosen row findable at a glance in a
            # list this tall; without it the card is just another dark row.
            painter.fillRect(QRect(option.rect.left(), option.rect.top(),
                                   self.BAR_WIDTH, option.rect.height()),
                             QColor(colors.violet))
        elif hovered:
            painter.fillRect(option.rect, QColor(colors.hover))

        rect = option.rect.adjusted(
            self.PAINT_PADDING_X + self.BAR_WIDTH, self.PAINT_PADDING_TOP,
            -self.PAINT_PADDING_X, -self.PAINT_PADDING_BOTTOM)
        # Measured with the font that is about to be used, not the option's:
        # the name is drawn bold, and eliding against the unbolded metrics
        # leaves a name a few pixels too wide to fit (measured: a 233px name
        # elided for 240px and then drawn 246px wide, so it ran off the row).
        font = QFont(option.font)
        font.setBold(True)
        metrics = QFontMetrics(font)
        name_color = QColor(colors.text if (selected or hovered)
                            else colors.muted)
        sub_color = QColor(colors.violet if selected else colors.muted)
        painter.setFont(font)
        painter.setPen(name_color)
        name = metrics.elidedText(
            index.data(Qt.ItemDataRole.DisplayRole) or "",
            Qt.TextElideMode.ElideMiddle, rect.width())
        flags = (Qt.AlignmentFlag.AlignLeft
                 | Qt.AlignmentFlag.AlignVCenter)
        # The two lines share the row, split at the midpoint of the text area
        # rather than at metrics.lineSpacing(), so the card looks the same
        # whatever font is in use and the second line can never land on the
        # row below it.
        half = rect.height() // 2
        painter.drawText(QRect(rect.left(), rect.top(), rect.width(), half),
                         int(flags), name)
        small = QFont(option.font)
        small.setPointSizeF(max(8.0, option.font.pointSizeF() - 1.5))
        painter.setFont(small)
        painter.setPen(sub_color)
        painter.drawText(
            QRect(rect.left(), rect.top() + half, rect.width(), half),
            int(flags), sub)
        painter.restore()


class FitsOnScreenCombo(QComboBox):
    """One anchored picker for every choice, with search for long/model lists.

    Mouse release opens it after the originating click has finished. Children
    belong to the popup before being shown, so no temporary top-level control
    can steal Windows focus and immediately close the list.
    """


    def _cards_if_long(self, subs):
        """Turn on card rows when the list is long enough to need them.

        The threshold is the row count, because that is what the card is for:
        telling similar devices apart. A two-item box has nothing to
        disambiguate, and doubling its height to say the same thing less is
        worse than the plain row it replaces.
        """
        view = self.view()
        delegate = view.itemDelegate()
        if self.count() < DeviceCardDelegate.MIN_ROWS_FOR_CARDS:
            if isinstance(delegate, DeviceCardDelegate):
                view.setItemDelegate(None)
            return
        if not isinstance(delegate, DeviceCardDelegate):
            # Parented to the combo, not to the view. A view is itself parented
            # inside the combo's container, so a delegate parented there is
            # thrown away the moment setItemDelegate() returns (measured: the
            # view reporting None straight after). Parented to the combo it
            # lives exactly as long as the list does.
            delegate = DeviceCardDelegate(self)
            view.setItemDelegate(delegate)
        # subs is already (row, text) pairs, straight from the caller. Taking
        # them apart with enumerate() stored the whole pair as the text, and
        # the card then drew "(3, 'USB')" where a USB label belonged.
        for row, text in subs:
            delegate.set_connection_text(row, text)

    def _row_height(self):
        """The height of one row as it will actually be drawn.

        Read from the delegate rather than from the view: sizeHintForRow()
        reports the single-line height whatever delegate is installed, so a
        card list measured with it opens at half the height its rows need and
        the last card is exactly the one that gets cut. sizeHintForIndex() is
        no use either — it returns a whole QSize, not a height.

        Row 0 is the "default" entry, which carries no second line and so stays
        a plain row; measuring that one reports the plain height and halves
        the whole popup. The tallest row is asked for instead, because the
        popup has to fit the cards.
        """
        view = self.view()
        delegate = view.itemDelegate()
        opt = QStyleOptionViewItem()
        opt.font = view.font()
        opt.fontMetrics = view.fontMetrics()
        opt.palette = view.palette()
        opt.rect = QRect(0, 0, 100, 100)
        tallest = 0
        for row in range(self.count()):
            index = view.model().index(row, 0)
            if not index.isValid():
                continue
            hint = delegate.sizeHint(opt, index)
            if hint.isValid():
                tallest = max(tallest, hint.height())
        return tallest or view.sizeHintForRow(0) or 24

    def setEditable(self, editable):
        super().setEditable(editable)
        if editable:
            # Custom values are entered in the picker. The entire closed field
            # is a selection target, including the embedded line edit.
            self.lineEdit().setReadOnly(True)
            self.lineEdit().installEventFilter(self)

    def eventFilter(self, watched, event):
        if watched is getattr(self, "_picker_search", None) and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                self._picker_rows.setFocus()
                return True
        if watched is self.lineEdit() and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space, Qt.Key.Key_Down):
                self.showPopup()
                return True
        if watched is self.lineEdit() and event.type() == QEvent.Type.MouseButtonPress:
            if event.button() == Qt.MouseButton.LeftButton:
                return True
        if watched is self.lineEdit() and event.type() == QEvent.Type.MouseButtonRelease:
            if event.button() == Qt.MouseButton.LeftButton:
                QTimer.singleShot(0, self.showPopup)
                return True
        return super().eventFilter(watched, event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if self.rect().contains(event.position().toPoint()):
                QTimer.singleShot(0, self.showPopup)
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def showPopup(self):
        if self.isEnabled() and (self.count() or self.isEditable()):
            if self._menu_serves():
                self._menu_popup()
            else:
                self._search_picker()

    def _menu_serves(self):
        """Short plain lists open as a native menu, like the language menu.

        A menu sizes itself to its items, so the blank band a short picker
        list can leave behind is impossible. Search, editable values and
        the device cards stay on the picker, which exists for them.
        """
        if self.isEditable():
            return False
        if isinstance(self.view().itemDelegate(), DeviceCardDelegate):
            return False
        if self.count() > 8 or bool(self.property('searchable')):
            return False
        return True

    def _menu_popup(self):
        menu = QMenu(self)
        for index in range(self.count()):
            action = menu.addAction(self.itemText(index))
            action.setData(index)
            action.setCheckable(True)
            if index == self.currentIndex():
                action.setChecked(True)
        chosen = menu.exec(self.mapToGlobal(QPoint(0, self.height())))
        if chosen is not None:
            self.setCurrentIndex(chosen.data())

    def hidePopup(self):
        self._close_picker()
        super().hidePopup()

    def _close_picker(self):
        """Close and forget the live picker; safe when it is already gone.

        The picker is a Qt.Popup: Qt destroys it on its own when it closes
        (WA_DeleteOnClose) or when its owner window goes away, and the stale
        Python reference then points at a deleted C++ object. Every touch of
        that reference has to pass through here, or the process dies with an
        access violation instead of an exception.
        """
        picker, self._picker = getattr(self, "_picker", None), None
        if picker is not None and not sip.isdeleted(picker):
            picker.close()

    def _live_picker(self):
        picker = getattr(self, "_picker", None)
        if picker is None or sip.isdeleted(picker):
            self._picker = None
            return None
        return picker

    def _search_picker(self):
        existing = self._live_picker()
        if existing is not None:
            existing.close()
        dialog = QFrame(self.window(), Qt.WindowType.Popup)
        self._picker = dialog
        dialog.setObjectName("selectionPopup")
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setWindowTitle(t("Select"))
        screen = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        layout = QVBoxLayout(dialog)
        search = QLineEdit(dialog)
        search.setPlaceholderText(t("Search…"))
        search.setClearButtonEnabled(True)
        searchable = self.isEditable() or bool(self.property('searchable')) or self.count() > 8
        search.setVisible(searchable)
        rows = QListWidget(dialog)
        self._picker_search = search
        self._picker_rows = rows
        search.installEventFilter(self)
        rows.setWordWrap(True)
        source_delegate = self.view().itemDelegate()
        if isinstance(source_delegate, DeviceCardDelegate):
            delegate = DeviceCardDelegate(rows)
            delegate.set_connection_text_map({i: source_delegate.connection_text(i) for i in range(self.count())})
            rows.setItemDelegate(delegate)
        for index in range(self.count()):
            item = QListWidgetItem(self.itemText(index))
            item.setData(Qt.ItemDataRole.UserRole, index)
            rows.addItem(item)
        rows.setCurrentRow(self.currentIndex())
        def filter_rows(query):
            for index in range(rows.count()):
                connection = source_delegate.connection_text(index) if isinstance(source_delegate, DeviceCardDelegate) else ""
                rows.item(index).setHidden(query.casefold() not in (rows.item(index).text() + " " + connection).casefold())
            visible = [rows.item(i) for i in range(rows.count()) if not rows.item(i).isHidden()]
            if visible:
                rows.setCurrentItem(visible[0])
        search.textChanged.connect(filter_rows)
        def choose():
            item = rows.currentItem()
            if item is not None and not item.isHidden():
                self.setCurrentIndex(item.data(Qt.ItemDataRole.UserRole))
                self._picker = None   # closed by its own click; the reference goes with it
                dialog.close()
        custom = QPushButton(t("Use typed value"), dialog)
        custom.setVisible(self.isEditable())
        def use_custom():
            if search.text().strip():
                self.setEditText(search.text().strip())
                self._picker = None
                dialog.close()
        custom.clicked.connect(use_custom)
        def accept_search():
            if self.isEditable() and not any(not rows.item(i).isHidden() for i in range(rows.count())):
                use_custom()
            else:
                choose()
        rows.itemDoubleClicked.connect(lambda _: choose())
        rows.itemClicked.connect(lambda _: choose())
        rows.itemActivated.connect(lambda _: choose())
        search.returnPressed.connect(accept_search)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), dialog,
                  activated=lambda: (setattr(self, "_picker", None), dialog.close()))
        enter = QShortcut(QKeySequence(Qt.Key.Key_Return), rows, activated=choose)
        enter.setContext(Qt.ShortcutContext.WidgetShortcut)
        layout.addWidget(search)
        layout.addWidget(rows, 1)
        layout.addWidget(custom)
        # The rows' own heights, not a guess: the stylesheet padding and the
        # installed delegate both decide how tall a row draws, and a hardcoded
        # 34 let a 150% display push the last row past the popup edge where it
        # could only be reached by scrolling.
        row_height = max(rows.fontMetrics().height() + 18,
                         *(rows.sizeHintForRow(i) for i in range(rows.count())),
                         34)
        width = min(max(self.width(), 320), screen.width() - 16)
        visible_rows = min(self.count(), 6 if searchable else 8)
        # Space the layout itself takes: its margins, plus whatever visible
        # widget shares the column. The row count only gets the rest.
        # isVisible() cannot be asked here: the dialog has not been shown yet,
        # so every child reports False and the rows would be given a window
        # that is too short for them — the last one ends up under the edge.
        margins = layout.contentsMargins()
        chrome = margins.top() + margins.bottom() + rows.frameWidth() * 2
        if searchable:
            chrome += layout.spacing() + search.sizeHint().height()
        if self.isEditable():
            chrome += layout.spacing() + custom.sizeHint().height()
        height = min(440, row_height * visible_rows + chrome)
        if self.count() > visible_rows:
            # A list that scrolls draws the bar over its rows; without the
            # extra width the widest row is elided for no reason.
            width = min(screen.width() - 16,
                        width + rows.verticalScrollBar().sizeHint().width())
        anchor = self.mapToGlobal(QPoint(0, self.height()))
        above = self.mapToGlobal(QPoint(0, 0)).y() - screen.top()
        below = screen.bottom() - anchor.y() + 1
        upwards = below < height and above > below
        height = min(height, max(80, above if upwards else below), screen.height() - 16)
        x = max(screen.left() + 8, min(anchor.x(), screen.right() - width - 7))
        y = self.mapToGlobal(QPoint(0, 0)).y() - height if upwards else anchor.y()
        y = max(screen.top() + 8, min(y, screen.bottom() - height - 7))
        dialog.setGeometry(x, y, width, height)
        dialog.show()
        if searchable:
            search.setFocus()
        else:
            rows.setFocus()

    def _open_where_it_fits(self):
        """Move the popup so the whole list is on the screen, shrinking it to
        the room that exists when the full list fits neither below nor above.

        The view is not resized directly. A combo's view is wrapped in a QFrame
        that Qt lays out itself, so anything set on the view is undone on the
        next event. Only the popup window is placed here; Qt lays the rows out
        inside it and scrolls what does not fit.
        """
        popup = self.view().window()
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        box = self.mapToGlobal(self.rect().topLeft())
        row_h = self._row_height()
        frame = self.view().frameWidth() * 2 + 8
        full = max(1, self.count()) * row_h + frame
        placed = self._choose_placement(
            box.y(), box.y() + self.height(), full, row_h, frame,
            avail.top(), avail.bottom(),
            popup.geometry().top(), popup.geometry().bottom())
        if placed is None:
            return                              # Qt's placement fits; leave it
        top, height = placed
        rect = popup.geometry()
        popup.setGeometry(rect.x(), top, rect.width(), height)

    @staticmethod
    def _choose_placement(box_top, box_bottom, full, row_h, frame,
                          screen_top, screen_bottom, qt_top, qt_bottom):
        """Where the popup goes, as (top, height) — or None to keep Qt's.

        Qt lines the selected row up with the box, so its first choice can
        hang off the top even when the whole list would fit below — that is a
        real placement too, not only the bottom clipping. Cases in order: what
        Qt opened is fully visible; opens below at full height; opens above at
        full height; neither way fits, so the roomier side is taken and the
        list shrinks to it and scrolls — a full-height popup pushed off-screen
        reads as a list that shows nothing at all. Never shorter than three
        rows unless the screen itself is that short.
        """
        avail_h = screen_bottom - screen_top + 1
        full = min(full, avail_h - 24)
        # The floor, not a second full: at least three rows stay visible so a
        # shrunk list is still a list, unless the screen itself is shorter.
        min_h = min(3 * row_h + frame, avail_h - 24)
        below = screen_bottom - box_bottom
        above = box_top - screen_top
        if qt_top >= screen_top and qt_bottom <= screen_bottom:
            return None
        if below >= full:
            return box_bottom, full
        if above >= full:
            return box_top - full, full
        if below >= above:
            height = min(full, max(below, min_h))
            top = min(box_bottom, screen_bottom - height + 1)
            return max(top, screen_top), height
        height = min(full, max(above, min_h))
        return max(box_top - height, screen_top), height

    def keyPressEvent(self, event):
        # Qt decides this one for itself and does not consult the screen, so a
        # keyboard-opened list lands in the same clipped place the mouse-opened
        # one did. Routed through the same placement for the same reason.
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space,
                           Qt.Key.Key_Down, Qt.Key.Key_Up, Qt.Key.Key_F4):
            self.showPopup()
            event.accept()
        else:
            super().keyPressEvent(event)


class HotkeyEdit(QWidget):
    """Press-to-assign shortcut field, game-style.

    Click the field and it starts listening — the box highlights; the next
    combination pressed lands in it right away. Escape cancels the take,
    Backspace or Delete clears the shortcut, and nothing is applied until the
    settings window's Save button is pressed.
    """

    capture_started = pyqtSignal()
    capture_finished = pyqtSignal()
    # The user assigned (or cleared) a combination; carries the new text.
    # setCurrentText() never fires it, so mirrored fields cannot ping-pong.
    edited = pyqtSignal(str)

    # Windows owns these; RegisterHotKey can never take them.
    RESERVED = ("ctrl+alt+del", "ctrl+alt+delete")

    def __init__(self, placeholder="", parent=None):
        super().__init__(parent)
        self._placeholder = placeholder or t("Press shortcut keys…")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.line = QLineEdit(self)
        self.line.setReadOnly(True)
        self.line.setCursor(Qt.CursorShape.PointingHandCursor)
        self.line.setPlaceholderText(self._placeholder)
        self.line.installEventFilter(self)
        layout.addWidget(self.line)
        self.hint = QLabel("")
        self.hint.setObjectName("muted")
        self.hint.setWordWrap(True)
        self.hint.hide()
        layout.addWidget(self.hint)
        self.setFocusProxy(self.line)
        self._listening = False
        self._value_before_listen = ""

    def currentText(self):
        return self.line.text()

    def setCurrentText(self, text):
        self.line.setText(text or "")
        self._clear_hint()

    def clear(self):
        self.line.clear()
        self._clear_hint()

    def mousePressEvent(self, event):
        self._start_listen()
        self.line.setFocus(Qt.FocusReason.MouseFocusReason)
        super().mousePressEvent(event)

    def _clear_hint(self):
        if self.hint.isVisible():
            self.hint.hide()

    def _note(self, message):
        self.hint.setText(message)
        self.hint.show()

    def _start_listen(self):
        """A click starts the capture; one combination ends it again."""
        if self._listening:
            return
        self._listening = True
        self._capture_assigned = False
        self._value_before_listen = self.line.text()
        self._clear_hint()
        self.line.clear()
        self.line.setPlaceholderText(t("Press the keys now…"))
        self.line.setStyleSheet(f"border: 2px solid {theme.palette().violet};")
        self.capture_started.emit()

    def _stop_listen(self):
        if not self._listening:
            return
        if not self._capture_assigned:
            self.line.setText(self._value_before_listen)
        self._listening = False
        self.line.setPlaceholderText(self._placeholder)
        self.line.setStyleSheet("")
        self.capture_finished.emit()

    def eventFilter(self, obj, event):
        if obj is not self.line:
            return super().eventFilter(obj, event)
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress:
            self._start_listen()
        elif kind in (QEvent.Type.FocusOut, QEvent.Type.Hide):
            self._stop_listen()
        elif kind == QEvent.Type.ShortcutOverride:
            if not self._listening:
                return super().eventFilter(obj, event)
            # Reserve the event here; assign only on KeyPress. Qt sends both
            # events for one press, so assigning here used to capture twice.
            event.accept()
            return True
        elif kind == QEvent.Type.KeyPress:
            if (not self._listening and not event.isAutoRepeat() and event.key() in
                    (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space)):
                self._start_listen()
                return True
            if self._listening:
                try:
                    if self._capture(event):
                        return True
                except Exception:
                    logging.getLogger("wordarc.shortcut").exception(
                        "could not capture the pressed keys")
        return super().eventFilter(obj, event)

    def _assign(self, text):
        self._capture_assigned = True
        self.line.setText(text)
        self._clear_hint()
        self._note(t("Press Save to apply."))
        self._stop_listen()
        self.edited.emit(text)

    def assign(self, text):
        """Set a value as if the user had pressed it (mirrors follow)."""
        self._assign(text or "")

    def _capture(self, event):
        if event.isAutoRepeat():
            return True
        key = event.key()
        mods = (event.modifiers() & (Qt.KeyboardModifier.ControlModifier
                | Qt.KeyboardModifier.AltModifier
                | Qt.KeyboardModifier.MetaModifier
                | Qt.KeyboardModifier.ShiftModifier)).value
        if key == Qt.Key.Key_Escape:
            self.line.setText(self._value_before_listen)
            self._clear_hint()
            self._stop_listen()
            return True
        if key in (Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt,
                   Qt.Key.Key_Meta, Qt.Key.Key_unknown):
            return True
        if not mods and key in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            self._assign("")
            return True
        text = QKeySequence(mods | int(key)).toString(
            QKeySequence.SequenceFormat.PortableText)
        if event.modifiers() & Qt.KeyboardModifier.KeypadModifier:
            key_text = QKeySequence(int(key)).toString(
                QKeySequence.SequenceFormat.PortableText)
            if key_text in "0123456789*+-./" and len(key_text) == 1:
                prefix = text[:-len(key_text)]
                text = prefix + ("NumPlus" if key_text == "+"
                                 else "Num" + key_text)
        if text == "Print":
            text = "PrintScreen"
        elif text.endswith("+Print"):
            text = text[:-len("+Print")] + "+PrintScreen"
        if not text:
            return True
        if text.strip().lower().replace(" ", "") in self.RESERVED:
            self._note(t("Windows reserves this combination: {shortcut}",
                         shortcut=text))
            return True
        if hotkey.parse_shortcut(text) == (0, 0):
            self._note(t("This key combination cannot be assigned."))
            return True
        self._assign(text)
        return True


class WindowView:
    """Where a settings window sits and which page it shows.

    The language change rebuilds the window instead of retranslating every
    widget, and the rebuild used to hand back a window at its opening size, on
    the first tab, wherever Qt felt like placing it — which is what the change
    looked like from the outside: the window rearranging itself. This is the
    little that has to survive for the new window to land where the old one
    was.

    The screen is carried along with the rectangle: the new window is placed by
    its own geometry, and without the screen Qt would answer "which monitor is
    this on" from wherever it put the window by default, which can be the other
    one — and then the placement check slides a window from the second monitor
    onto the first.
    """

    def __init__(self, window):
        self.maximized = window.isMaximized()
        rect = window.normalGeometry() if self.maximized else window.geometry()
        self.rect = QRect(rect)
        # A monitor that has gone away leaves this None, and the window is
        # placed by Qt instead of being pushed onto a screen it was not on.
        self.screen = next(
            (screen for screen in QGuiApplication.screens()
             if screen.availableGeometry().intersects(self.rect)), None)
        # Stable ids, not row numbers: adding a page or a settings section
        # must not move the ones that are already there.
        self.page = window.current_page()
        self.section = window.current_section()
        self.panels = {name: getattr(window, name).currentIndex() for name in (
            "model_setup",)}

    def apply(self, window):
        """Put `window` back where the old one was."""
        if self.screen is not None:
            window.setScreen(self.screen)
            window.setGeometry(self.rect)
        window.navigate_to(self.page, self.section)
        for name, index in self.panels.items():
            getattr(window, name).setCurrentIndex(index)
        if self.maximized:
            window.setWindowState(Qt.WindowState.WindowMaximized)


class SettingsWindow(QDialog):
    recording_requested = pyqtSignal(str)
    screenshot_requested = pyqtSignal(str)
    screenshot_speak_requested = pyqtSignal(str)
    screenshot_target_requested = pyqtSignal(str, int)
    screenshot_ocr_file_requested = pyqtSignal(str)
    screenshot_translate_file_requested = pyqtSignal(str)
    screenshot_failed = pyqtSignal(str)
    audio_record_requested = pyqtSignal(dict)
    audio_record_pause_requested = pyqtSignal()
    audio_record_stop_requested = pyqtSignal()
    audio_record_cancel_requested = pyqtSignal()
    screen_record_requested = pyqtSignal(dict)
    screen_record_pause_requested = pyqtSignal()
    screen_record_stop_requested = pyqtSignal()
    screen_record_cancel_requested = pyqtSignal()
    screen_record_region_pick_requested = pyqtSignal()
    video_export_requested = pyqtSignal(str, str)
    note_record_requested = pyqtSignal()
    note_reprocess_requested = pyqtSignal(str)
    note_speak_requested = pyqtSignal(str)
    cancel_requested = pyqtSignal(str)
    applied = pyqtSignal()
    language_changed = pyqtSignal()
    update_check_requested = pyqtSignal()
    update_install_requested = pyqtSignal()
    update_cancel_requested = pyqtSignal()
    # True while a shortcut field is listening for keys: the global shortcuts
    # have to be parked, or RegisterHotKey swallows the combination first.
    shortcut_capture = pyqtSignal(bool)

    _models_loaded = pyqtSignal(list, str)
    _transcribe_models_loaded = pyqtSignal(list, str)
    _local_download_done = pyqtSignal(str, str)
    _local_download_progress = pyqtSignal(object)
    _test_done = pyqtSignal(int, bool, str)
    _local_inspected = pyqtSignal(str, int, object)
    _vulkan_selected = pyqtSignal(str)

    def __init__(self, conf, launch_command, meeting_command=None,
                 meetings=None, parent=None, tts=None):
        super().__init__(parent)
        self.conf = conf
        self._shared_tts = tts
        self._owns_tts = tts is None
        if not hasattr(conf, '_cuda_recovery'):
            from cuda_recovery import CudaRecovery
            self.cuda_recovery = CudaRecovery(conf)
        else:
            self.cuda_recovery = conf._cuda_recovery.__self__
        self.cuda_recovery.changed.connect(self._cuda_changed)
        self._download_stop = threading.Event()
        self._download_name = None
        self._download_cuda_only = False
        self._update_info = None
        self._local_snapshots = {}
        self._local_generation = 0
        self._engine_scan_dialog = None
        self._local_pending = set()
        self._local_inspected.connect(self._on_local_inspected)
        self._vulkan_selected.connect(self._on_vulkan_selected)
        self.launch_command = launch_command
        self.meeting_command = meeting_command or launch_command
        self.meetings = meetings
        self.note_store = None
        self._note_filter = "active"
        self._current_note_id = ""
        self._note_loading = False
        self._note_save_timer = QTimer(self)
        self._note_save_timer.setSingleShot(True)
        self._note_save_timer.setInterval(350)
        self._note_save_timer.timeout.connect(self._flush_note_edit)
        self._last_deleted_note = None
        self._note_undo_timer = QTimer(self)
        self._note_undo_timer.setSingleShot(True)
        self._note_undo_timer.setInterval(8000)
        self._note_undo_timer.timeout.connect(self._hide_note_undo)
        self._note_recording_state = "idle"
        self._sidebar_collapsed = False
        # Each provider keeps its own transcription model, so switching the
        # provider back and forth never overwrites the other one's.
        # No parent on purpose: the worker thread may still emit after this
        # window is closed, and a signal emitted on a deleted child crashes
        # the whole app. Without a parent the object outlives the window and
        # Qt drops signals to dead slots safely.
        self.transcriber = FileTranscriber(conf)
        # Stamps are written by the jobs independently of the window; a list left
        # open is refreshed every 5 seconds and stops while hidden.
        self._usage_timer = QTimer(self)
        self._usage_timer.timeout.connect(self._on_usage_tick)
        self.setObjectName("settingsRoot")
        self.setWindowTitle(t("WordArc"))
        self.setWindowIcon(brand_icon())
        self.resize(1040, 760)
        # Small screens must be able to shrink the window: the floor sits
        # well below the opening size and every tab scrolls vertically.
        self.setMinimumSize(520, 400)
        # A bare QDialog offers only the cross on Windows. The window is a
        # full workspace with scrollable tabs: it minimises and maximises
        # like any other window, so ask for the standard title-bar buttons.
        self.setWindowFlags(self.windowFlags()
                            | Qt.WindowType.WindowMinimizeButtonHint
                            | Qt.WindowType.WindowMaximizeButtonHint)
        if os.environ.get("QT_QPA_PLATFORM", "") != "offscreen":
            screen = QGuiApplication.primaryScreen()
            if screen is not None:
                avail = screen.availableGeometry()
                width, height = self._opening_size(avail.width(),
                                                  avail.height())
                self.resize(width, height)
                # Size is not position. A window sized to fit can still sit
                # where it was restored to — partly off the bottom of the
                # screen — and a dropdown near its last row then opens past
                # the screen edge with its final item cut in half, because Qt
                # places the popup inside the combo's own rectangle. Put the
                # window on the screen it opened on, fully inside it.
                self._fit_on_screen(avail)

        header = QWidget()
        header_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, header)
        self.header_layout = header_layout
        header_layout.setContentsMargins(2, 0, 2, 4)
        logo = QLabel()
        logo.setPixmap(brand_icon().pixmap(44, 44))
        logo.setFixedSize(48, 48)
        header_layout.addWidget(logo)
        identity = QVBoxLayout()
        identity.setSpacing(0)
        name = QLabel(f"{BRAND.name} v{BRAND.version}")
        name.setObjectName("brandName")
        name.setWordWrap(True)
        self.brand_name_label = name
        identity.addWidget(name)
        header_layout.addLayout(identity)
        header_layout.addStretch()
        lang_label = QLabel(t("Language"))
        lang_label.setObjectName("muted")
        header_layout.addWidget(lang_label)
        self.header_lang = QPushButton()
        self.header_lang.setObjectName("headerButton")
        self.header_lang.setMinimumWidth(96)
        self.header_lang.clicked.connect(self._toggle_lang)
        header_layout.addWidget(self.header_lang)
        theme_label = QLabel(t("Theme"))
        theme_label.setObjectName("muted")
        header_layout.addWidget(theme_label)
        self.header_theme = QPushButton()
        self.header_theme.setObjectName("headerButton")
        self.header_theme.setMinimumWidth(96)
        self.header_theme.clicked.connect(self._cycle_theme)
        # The application tab never had its own theme control; the alias stays
        # so external code keeps working.
        self.general_theme = self.header_theme
        header_layout.addWidget(self.header_theme)

        rule = QFrame()
        rule.setObjectName("headerRule")
        rule.setFixedHeight(1)
        self._header_rule = rule

        self.activity_bar = ActivityProgressBar(self)
        self.activity_bar.stop_requested.connect(self._stop_activity)

        content = self._build_navigation()

        # Footer holds only the transient ActivityProgressBar; Save lives inside
        # each tool settings popup and inside the Settings page itself.
        if not hasattr(self, "_settings_save_button"):
            self._settings_save_button = None

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(12)
        footer.addWidget(self.activity_bar, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        layout.addWidget(header)
        layout.addWidget(rule)
        layout.addWidget(content, 1)
        layout.addLayout(footer)

        # Floats centered in the header gap so it never shifts page layout.
        self.save_banner = SaveBanner(self)

        self._models_loaded.connect(self._on_models_loaded)
        self._transcribe_models_loaded.connect(self._on_transcribe_models_loaded)
        self._local_download_done.connect(self._on_local_download_done)
        self._local_download_progress.connect(self._on_local_download_progress)
        self._test_done.connect(self._on_test_done)
        self.transcriber.progress.connect(self._on_file_progress)
        self.transcriber.detailed_progress.connect(self.activity_bar.update_job)
        self.transcriber.finished.connect(self._on_file_finished)
        self.transcriber.failed.connect(self._on_file_failed)
        if self.meetings is not None:
            self.meetings.progress.connect(self._on_minutes_progress)
            if hasattr(self.meetings, "detailed_progress"):
                self.meetings.detailed_progress.connect(self._on_minutes_detail)
            self.meetings.finished.connect(self._on_minutes_finished)
            self.meetings.failed.connect(self._on_minutes_failed)
        self._load()
        self._refresh_shared_ai_summaries()
        self.transcribe_engine.currentIndexChanged.connect(self._refresh_local_controls)
        self.local_stt_model.currentIndexChanged.connect(self._refresh_local_controls)
        self.transcribe_model.currentTextChanged.connect(self._refresh_shared_ai_summaries)
        self.live_stt_model.currentIndexChanged.connect(self._refresh_shared_ai_summaries)
        self.cleanup_model.currentTextChanged.connect(self._refresh_shared_ai_summaries)
        self.cleanup_enabled.toggled.connect(self._refresh_local_controls)
        for box in (self.cleanup_enabled, self.meeting_cleanup,
                    self.file_cleanup):
            box.toggled.connect(self._refresh_cleanup_all)
        self.navigate_to("notes")

    # Stable tool pages in rail order (Notes first as default home view).
    TOOL_PAGES = [
        ("notes", "Notes",
         "Quick voice notes with automatic title, cleanup and archive."),
        ("dictation", "Dictation",
         "Record, transcribe and paste spoken text."),
        ("meeting", "Meeting",
         "Capture microphone and system audio reliably."),
        ("audio_file", "Audio file",
         "Transcribe an existing recording."),
        ("speak", "Speak",
         "Read Turkish text aloud with a small local voice."),
        ("audio_record", "Audio recording",
         "Record microphone or system audio directly to a file."),
        ("screen_record", "Screen recording",
         "Record a screen, dual screens, window, browser tab or area."),
        ("screenshot", "Screenshot",
         "Capture a region, write on it, then copy or save it."),
        ("settings", "Settings",
         "Models, language, startup and appearance."),
    ]
    NAV_GROUPS = {
        "notes": "Writing & Voice",
        "audio_record": "Record & Screen",
        "settings": "System",
    }
    # Old logical page ids keep working: aliases point at the page (and the
    # settings section) that absorbed them.
    PAGE_ALIASES = {"history": "dictation", "minutes": "meeting",
                    "shared_ai": "settings", "application": "settings"}
    # Streamlined global settings sections (tool-specific cards live in each
    # tool's right-hand SettingsDrawer).
    SETTINGS_SECTIONS = [
        ("audio_models", "Audio and models"),
        ("text_rules", "Text and terms"),
        ("api_keys", "API keys"),
        ("shortcuts", "Shortcuts"),
        ("application", "Application"),
    ]
    # Each tool page header toggles that tool's contextual SettingsDrawer.
    PAGE_SETTINGS = {
        "dictation": ("dictation", "Dictation settings"),
        "notes": ("notes", "Notes settings"),
        "meeting": ("meeting", "Meeting settings"),
        "audio_file": ("audio_file", "Audio file settings"),
        "speak": ("speak", "Speak settings"),
        "audio_record": ("audio_record", "Audio recording settings"),
        "screen_record": ("screen_record", "Screen recording settings"),
        "screenshot": ("screenshot", "Screenshot settings"),
    }
    SECTION_ALIASES = {"shared_ai": "audio_models",
                       "application": "application"}

    def _build_navigation(self):
        self._shared_ai_labels = []
        self._drawers = {}
        self._drawer_buttons = {}
        icon_color = theme.palette().text
        icons = {
            page_id: _nav_icon(page_id, icon_color)
            for page_id, _title, _description in self.TOOL_PAGES
        }
        builders = {
            "dictation": (self._dictation_tab, False),
            "notes": (self._notes_tab, False),
            "meeting": (self._meeting_tab, False),
            "audio_file": (self._file_tab, False),
            "speak": (self._speak_tab, False),
            "audio_record": (self._audio_record_tab, False),
            "screen_record": (self._screen_record_tab, False),
            "screenshot": (self._screenshot_tab, False),
        }
        drawer_builders = {
            "dictation": self._dictation_section_cards,
            "notes": self._notes_section_cards,
            "meeting": self._meeting_section_cards,
            "audio_file": lambda: self._audio_file_section_cards() + [self._file_rules_card()],
            "speak": self._speak_section_cards,
            "audio_record": self._audio_record_settings_cards,
            "screen_record": self._screen_record_settings_cards,
            "screenshot": self._screenshot_section_cards,
        }
        self.nav = _FitHeightList()
        self.nav.setObjectName("navRail")
        self._nav_delegate = _NavGroupDelegate(self.nav)
        self.nav.setItemDelegate(self._nav_delegate)
        self.pages = QStackedWidget()
        self._page_index = {}
        self._rail_icons = icons
        for page_id, title, description in self.TOOL_PAGES:
            label = t(title)
            entry = QListWidgetItem(icons[page_id], label)
            entry.setData(Qt.ItemDataRole.UserRole, page_id)
            entry.setData(_NavGroupDelegate.FULL_TITLE_ROLE, label)
            group_key = self.NAV_GROUPS.get(page_id)
            if group_key:
                entry.setData(_NavGroupDelegate.GROUP_ROLE, t(group_key))
            entry.setToolTip(label)
            self.nav.addItem(entry)
            if page_id == "settings":
                body = self._settings_page()
                wrapped, _scroller = self._wrap_page(body, description, True, None)
                self._settings_scroller = _scroller
            else:
                build, scroll = builders[page_id]
                body = build()
                drawer_cards = drawer_builders[page_id]()
                wrapped, _scroller = self._wrap_page(
                    body, description, scroll,
                    self.PAGE_SETTINGS.get(page_id),
                    drawer_cards=drawer_cards,
                    page_id=page_id,
                )
            self._page_index[page_id] = self.pages.addWidget(wrapped)
        self.nav.setCurrentRow(0)
        self.nav.currentItemChanged.connect(self._on_nav_changed)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.setMaximumWidth(250)
        self._nav_icon_size = self.nav.iconSize()
        self._refresh_audio_devices()

        # Left sidebar container: collapse toggle + nav rail + standalone tool settings button
        self.sidebar_container = QWidget()
        self.sidebar_layout = QVBoxLayout(self.sidebar_container)
        self.sidebar_layout.setContentsMargins(0, 0, 0, 0)
        self.sidebar_layout.setSpacing(8)

        self.sidebar_toggle_btn = QPushButton("‹")
        self.sidebar_toggle_btn.setObjectName("headerButton")
        self.sidebar_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sidebar_toggle_btn.setFixedHeight(28)
        self.sidebar_toggle_btn.setToolTip(t("Collapse sidebar"))
        self.sidebar_toggle_btn.setAccessibleName(t("Collapse sidebar"))
        self.sidebar_toggle_btn.clicked.connect(self._toggle_sidebar_collapsed)
        self.sidebar_layout.addWidget(self.sidebar_toggle_btn)

        self.sidebar_layout.addWidget(self.nav, 0)

        self.tool_settings_button = QPushButton("")
        self.tool_settings_button.setObjectName("pageSettingsButton")
        self.tool_settings_button.setCheckable(True)
        self.tool_settings_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tool_settings_button.setMinimumHeight(38)
        self.tool_settings_button.toggled.connect(self._on_tool_settings_toggled)
        self.sidebar_layout.addWidget(self.tool_settings_button)
        self.sidebar_layout.addStretch(1)

        self._apply_sidebar_state(self._sidebar_collapsed)
        self._sync_tool_settings_button()

        content = QWidget()
        self._nav_layout = QHBoxLayout(content)
        self._nav_layout.setContentsMargins(0, 0, 0, 0)
        self._nav_layout.setSpacing(12)
        self._nav_layout.addWidget(self.sidebar_container, 0)
        self._nav_layout.addWidget(self.pages, 1)
        return content

    def _toggle_sidebar_collapsed(self):
        self._apply_sidebar_state(not self._sidebar_collapsed)
        self.conf["sidebar_collapsed"] = self._sidebar_collapsed
        try:
            self.conf.save()
        except OSError:
            pass

    def _apply_sidebar_state(self, collapsed):
        self._sidebar_collapsed = bool(collapsed)
        if not hasattr(self, "sidebar_container"):
            return
        self._nav_delegate.collapsed = self._sidebar_collapsed
        for row in range(self.nav.count()):
            item = self.nav.item(row)
            full_title = str(item.data(_NavGroupDelegate.FULL_TITLE_ROLE) or item.text())
            item.setText("" if self._sidebar_collapsed else full_title)
            item.setToolTip(full_title)
        if self._sidebar_collapsed:
            self.sidebar_toggle_btn.setText("›")
            self.sidebar_toggle_btn.setToolTip(t("Expand sidebar"))
            self.sidebar_toggle_btn.setAccessibleName(t("Expand sidebar"))
            w = 56
            self.nav.setFixedWidth(w)
            self.sidebar_container.setFixedWidth(w)
            self.nav.setIconSize(QSize(18, 18))
        else:
            self.sidebar_toggle_btn.setText("‹")
            self.sidebar_toggle_btn.setToolTip(t("Collapse sidebar"))
            self.sidebar_toggle_btn.setAccessibleName(t("Collapse sidebar"))
            self.nav.setIconSize(getattr(self, "_nav_icon_size", QSize(16, 16)))
            w = self._rail_width(self.nav)
            self.nav.setMinimumWidth(w)
            self.nav.setMaximumWidth(max(190, w))
            self.sidebar_container.setMinimumWidth(w)
            self.sidebar_container.setMaximumWidth(max(190, w))
        # Re-evaluate item sizes cleanly
        self.nav.doItemsLayout()
        self.nav.updateGeometry()
        self._sync_tool_settings_button()
        if hasattr(self, "_nav_layout"):
            self._reflow_navigation()

    def _on_tool_settings_toggled(self, checked):
        page_id = self.current_page()
        drawer = getattr(self, "_drawers", {}).get(page_id)
        if drawer is None:
            if checked:
                with QSignalBlocker(self.tool_settings_button):
                    self.tool_settings_button.setChecked(False)
            return
        self._set_tool_drawer_open(drawer, checked)

    def _sync_tool_settings_button(self):
        btn = getattr(self, "tool_settings_button", None)
        if btn is None:
            return
        page_id = self.current_page()
        info = self.PAGE_SETTINGS.get(page_id)
        if info is None:
            btn.hide()
            return
        _section_id, button_key = info
        label = t(button_key)
        drawer = getattr(self, "_drawers", {}).get(page_id)
        if self._sidebar_collapsed:
            btn.setText("")
            btn.setIcon(_nav_icon("settings", theme.palette().text))
            btn.setIconSize(QSize(18, 18))
        else:
            btn.setIcon(QIcon())
            btn.setText(label)
        btn.setToolTip(label)
        btn.setAccessibleName(label)
        with QSignalBlocker(btn):
            btn.setChecked(bool(drawer is not None and drawer.isVisible()))
        btn.show()

    def _on_nav_changed(self, current, _previous):
        if current is None:
            return
        page_id = current.data(Qt.ItemDataRole.UserRole)
        index = self._page_index.get(page_id)
        if index is None:
            return
        self.pages.setCurrentIndex(index)
        self._sync_tool_settings_button()
        # A page is a different amount of content: re-fit so a later
        # dropdown never opens below the screen edge.
        self._fit_on_screen()

    def current_page(self):
        """Stable id of the visible tool page."""
        item = self.nav.currentItem() if hasattr(self, "nav") else None
        if item is not None:
            page_id = item.data(Qt.ItemDataRole.UserRole)
            if page_id in self._page_index:
                return page_id
        return "notes"

    def current_section(self):
        """Stable id of the visible settings section, else None."""
        selector = getattr(self, "settings_section_list", None)
        if selector is None or self.current_page() != "settings":
            return None
        item = selector.currentItem()
        if item is None:
            return self.SETTINGS_SECTIONS[0][0]
        return item.data(Qt.ItemDataRole.UserRole)

    @staticmethod
    def _column(widgets):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        expands = False
        for widget in widgets:
            expanding = widget.sizePolicy().verticalPolicy() in (QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
            layout.addWidget(widget, int(expanding))
            expands |= expanding
        if not expands:
            layout.addStretch()
        return panel

    @staticmethod
    def _card(title, controls):
        """A titled card holding controls directly; no teardown involved."""
        box, body = SettingsWindow._section_card(title, title)
        for control in controls:
            if isinstance(control, tuple):
                body.addWidget(SettingsWindow._label_row(*control))
            else:
                body.addWidget(control)
        return box

    @staticmethod
    def _book(groups):
        """Local Model/Download-style tabs inside one card area."""
        tabs = PanelTabs()
        for title, items in groups:
            tabs.add_panel(title, SettingsWindow._column(items))
        return tabs

    @staticmethod
    def _editor(widget, minimum=90):
        widget.setMinimumHeight(minimum)
        widget.setMaximumHeight(16777215)
        widget.setSizePolicy(QSizePolicy.Policy.Expanding,
                             QSizePolicy.Policy.Expanding)
        return widget

    def _record_controls(self, kind):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        button = QPushButton(t("Start recording"))
        button.setObjectName("primaryButton")
        cancel = QPushButton(t("Cancel recording"))
        cancel.hide()
        status = QLabel(t("Ready"))
        status.setObjectName("recordStatus")
        status.setWordWrap(True)
        button.clicked.connect(lambda: self._request_recording(kind))
        cancel.clicked.connect(lambda: self.cancel_requested.emit(kind))
        layout.addWidget(status)
        layout.addWidget(button)
        layout.addWidget(cancel)
        setattr(self, kind + "_record_button", button)
        setattr(self, kind + "_cancel_button", cancel)
        setattr(self, kind + "_record_status", status)
        setattr(self, kind + "_runtime_state", "idle")
        return panel

    def _request_recording(self, kind):
        state = getattr(self, kind + "_runtime_state")
        if state in ("busy", "working"):
            return
        # The settings still go to disk first (the take must use what is on
        # screen), but quietly: the "saved" banner belongs to the Save
        # button, not to every press of "start recording".
        if state == "idle" and not self._save(quiet=True):
            return
        self.recording_requested.emit(kind)

    def set_recording_state(self, kind, state, message=""):
        setattr(self, kind + "_runtime_state", state)
        busy = state in ("busy", "working")
        recording = state == "recording"
        button = getattr(self, kind + "_record_button")
        button.setText(t("Working…") if busy else
                       t("Stop and transcribe") if recording else t("Start recording"))
        button.setEnabled(not busy)
        getattr(self, kind + "_cancel_button").setVisible(recording)
        getattr(self, kind + "_record_status").setText(
            message or t("Recording…" if recording else "Working…" if busy else "Ready"))

    def set_dictation_result(self, text):
        self.dictation_output.setPlainText(text)
        self._load_history()

    def _wrap_page(self, page, description, scroll=True, settings=None,
                   drawer_cards=None, page_id=None):
        """Wrap a tool page cleanly with no description/settings header strip."""
        page.setObjectName("pageCard")
        page.setMinimumWidth(0)
        page.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        container = QWidget()
        container.setObjectName("page")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(4, 4, 4, 8)
        layout.setSpacing(8)
        if settings is not None and drawer_cards is not None and page_id:
            _section_id, button_key = settings
            drawer = SettingsDrawer(t(button_key), drawer_cards, parent=self)
            self._drawers[page_id] = drawer
            drawer.closed.connect(self._sync_tool_settings_button)
            drawer.save_requested.connect(self._save)
        scroller = None
        main_widget = page
        if scroll:
            scroller = QScrollArea()
            scroller.setFrameShape(QFrame.Shape.NoFrame)
            scroller.setWidgetResizable(True)
            scroller.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )
            scroller.setWidget(page)
            main_widget = scroller
        layout.addWidget(main_widget, 1)
        return container, scroller

    def _set_tool_drawer_open(self, drawer, opened):
        if opened:
            for other in getattr(self, "_drawers", {}).values():
                if other is not drawer and other.isVisible():
                    other.hide()
            drawer.show()
            drawer.raise_()
            drawer.activateWindow()
        else:
            drawer.hide()
        self._sync_tool_settings_button()

    def _close_all_tool_drawers(self):
        for other in getattr(self, "_drawers", {}).values():
            if other.isVisible():
                other.hide()
        self._sync_tool_settings_button()

    @staticmethod
    def _sync_drawer_button_closed(button):
        if button is not None and button.isChecked():
            with QSignalBlocker(button):
                button.setChecked(False)

    def _opening_size(self, avail_width, avail_height):
        """Opening size: remembered when valid, clamped to the screen."""
        saved = self.conf.get("settings_size") or []
        if len(saved) == 2:
            width, height = saved
        else:
            width, height = 1040, 760
        return (min(width, max(520, avail_width - 40)),
                min(height, max(400, avail_height - 80)))

    def _fit_on_screen(self, avail=None):
        """Slide the window fully onto the screen it is on, and shrink the
        window to that screen if it is taller.

        A dropdown opens inside the rectangle its combo occupies, so a combo in
        the last row of a window whose bottom hangs below the screen edge opens
        a popup whose bottom is that far below the screen too — and the last
        item is cut in half rather than scrolled, which is what a user sees as
        a list they cannot finish reading. The window is the cheapest place to
        fix it: nothing else has to know whether a given screen is short.
        """
        # A maximized window already fills the screen it is on, and moving it
        # here would only take the state away — setGeometry clears it — so a
        # user who maximized the window and then switched tabs watched it fall
        # back to its old size.
        if self.isMaximized() or self.isFullScreen():
            return
        if avail is None:
            # Which monitor the window is on is read from where it stands, not
            # from what Qt reports for it: a window that is open has a handle
            # and Qt's answer is right, but a window being placed before it is
            # shown has none yet, and Qt then guesses the screen the cursor is
            # on — which slid a window restored onto the second monitor over to
            # the first one.
            screen = (QGuiApplication.screenAt(self.frameGeometry().center())
                      or self.screen() or QGuiApplication.primaryScreen())
            if screen is None:
                return
            avail = screen.availableGeometry()
        # setGeometry() positions the window frame but sizes the client area,
        # and for a decorated window those are different rectangles. Measured
        # on the frame and compared against width()/x(), which leave the frame
        # out, a window never looked like it was already in place: every tab
        # switch called setGeometry() with the frame's size as the client size
        # and grew the window by its title bar and borders.
        frame = self.frameGeometry()
        rect = self.geometry()
        chrome = frame.height() - rect.height()  # title bar plus borders
        # Only the height is capped. The width is the user's: narrowing it to
        # the screen would fight the minimum width the window already sets,
        # and a window that is too wide just gets a horizontal scrollbar.
        # Tall content: let the window use the whole screen height. Every tab
        # scrolls, so this costs nothing and saves a clipped popup.
        height = min(rect.height(), max(0, avail.height() - chrome))
        x = min(max(frame.x(), avail.left()),
                max(avail.left(), avail.right() - rect.width() + 1))
        y = min(max(frame.y(), avail.top()),
                max(avail.top(), avail.bottom() - height - chrome + 1))
        if (height, x, y) == (rect.height(), frame.x(), frame.y()):
            return
        self.setGeometry(x, y, rect.width(), height)

    def open_tool_drawer(self, page_id, open_drawer=True):
        """Navigate to a tool page and open or close its settings drawer."""
        if not self.navigate_to(page_id):
            return False
        drawer = getattr(self, "_drawers", {}).get(page_id)
        if drawer is not None:
            self._set_tool_drawer_open(drawer, bool(open_drawer))
        return True

    def navigate_to(self, page_id, section=None):
        """Open a tool page, optionally at one settings section or drawer.

        Old logical ids keep working: "history" lands on dictation,
        "minutes" on meeting, "shared_ai"/"application" on the matching
        settings section, and tool sections open that tool's SettingsDrawer.
        """
        target = self.PAGE_ALIASES.get(page_id, page_id)
        if target == "settings" and section in getattr(self, "_drawers", {}):
            return self.open_tool_drawer(section, True)
        if target not in self._page_index:
            return False
        for row in range(self.nav.count()):
            if self.nav.item(row).data(Qt.ItemDataRole.UserRole) == target:
                self.nav.setCurrentRow(row)
                break
        if target == "settings":
            self._close_all_tool_drawers()
            section_key = section or page_id
            self.select_section(self.SECTION_ALIASES.get(section_key, section_key))
        elif section == "settings" and target in getattr(self, "_drawers", {}):
            self.open_tool_drawer(target, True)
        elif target in getattr(self, "_drawers", {}):
            self._close_all_tool_drawers()
        return True

    def select_section(self, section_id):
        """Select a settings section by stable id; unknown ids keep place."""
        selector = getattr(self, "settings_section_list", None)
        if selector is None:
            return False
        for row in range(selector.count()):
            if selector.item(row).data(Qt.ItemDataRole.UserRole) == section_id:
                selector.setCurrentRow(row)
                combo = getattr(self, "settings_section_combo", None)
                if combo is not None:
                    combo.blockSignals(True)
                    combo.setCurrentIndex(combo.findData(section_id))
                    combo.blockSignals(False)
                return True
        return False

    def _shared_ai_note(self):
        holder = QWidget()
        holder.setObjectName("sharedAiNote")
        row = QHBoxLayout(holder)
        row.setContentsMargins(12, 8, 8, 8)
        label = QLabel("")
        label.setObjectName("muted")
        label.setWordWrap(True)
        label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._shared_ai_labels.append(label)
        row.addWidget(label, 1)
        models = QPushButton(t("Audio and models"))
        models.clicked.connect(
            lambda: self.navigate_to("settings", "audio_models"))
        row.addWidget(models)
        rules = QPushButton(t("Text and terms"))
        rules.clicked.connect(
            lambda: self.navigate_to("settings", "text_rules"))
        row.addWidget(rules)
        return holder

    def _refresh_shared_ai_summaries(self, *_):
        if not hasattr(self, "transcribe_model"):
            return
        summary = t(
            "Transcription: {transcribe} · Cleanup: {cleanup}",
            transcribe=self._engine_summary(),
            cleanup=self.cleanup_model.currentText(),
        )
        for label in list(getattr(self, "_shared_ai_labels", [])):
            try:
                label.setText(summary)
            except RuntimeError:
                # The note was rebuilt under this list (a language change
                # swaps the pages out): a deleted label is dropped instead
                # of taking the update down with it.
                self._shared_ai_labels.remove(label)

    def _engine_summary(self):
        """One short phrase naming the engine that would answer now."""
        if self.transcribe_engine.currentData() == "local":
            label, _note = localspeech.model_label(
                self.local_stt_model.currentData() or localspeech.default_model())
            return label
        if self.transcribe_engine.currentData() == "live":
            model = (
                self.live_stt_model.currentText()
                if hasattr(self, "live_stt_model") else "Live Gemini"
            )
            return model
        return self.transcribe_model.currentText()

    def _refresh_local_controls(self, *_):
        """Show the rows that belong to the chosen engine, and the state of the
        model it names. Called on every engine or model change: this is the one
        place the user can tell a model they have from one they don't."""
        if not hasattr(self, "transcribe_engine"):
            return
        local = self.transcribe_engine.currentData() == "local"
        live = self.transcribe_engine.currentData() == "live"
        selected_model = self.local_stt_model.currentData()
        builtin = local and localspeech.is_builtin(selected_model)
        self.cloud_row.setVisible(not local and not live)
        self.transcribe_status.setVisible(not local and not live)
        if hasattr(self, "live_model_row"):
            self.live_model_row.setVisible(live)
        if hasattr(self, "live_row"):
            self.live_row.setVisible(live)
            self.live_model_note.setVisible(live)
        self.local_row.setVisible(local)
        self.local_status.setVisible(local)
        self.local_download_button.setText(t("Download"))
        if hasattr(self, "local_privacy_note"):
            self.local_privacy_note.setVisible(local)
            enabled = hasattr(self, "cleanup_enabled") and self.cleanup_enabled.isChecked()
            self.local_privacy_note.setText(t("Audio stays on this computer. Cleanup sends the text to Gemini when enabled." if enabled else "Audio stays on this computer. Cleanup is off; the raw transcript is used."))
        if hasattr(self, "local_language_note"):
            self.local_language_note.setVisible(builtin)
            if builtin:
                self.local_language_note.setText(t(
                    "TinyASR supports Turkish only and runs offline on CPU. "
                    "Switch to Whisper large-v3-turbo for other languages."))
        if builtin:
            # Built-in TinyASR needs no GPU probe, download or remove buttons.
            if hasattr(self, "device_row"):
                self.device_row.setVisible(False)
                self.local_device_note.setVisible(False)
            self._download_cuda_only = False
            self.local_download_button.setVisible(False)
            self.local_remove_button.setVisible(False)
            self.local_download_button.setEnabled(False)
            self.local_remove_button.setEnabled(False)
            current = localspeech.state(selected_model)
            if current.installed:
                self.local_status.setText(t(
                    "TinyASR (Turkish) is built in ({size}) and ready offline.",
                    size=localspeech.human_size(current.size)))
            else:
                self.local_status.setText(t(
                    "The built-in TinyASR Turkish model is missing. Reinstall WordArc to get it back."))
            return
        self.local_download_button.setVisible(local)
        self.local_remove_button.setVisible(local)
        if hasattr(self, "device_row"):
            self.device_row.setVisible(local)
            self.local_device_note.setVisible(local)
            if local and hasattr(self, "local_stt_device"):
                preference = self.local_stt_device.currentData() or "auto"
                snapshot = self._local_snapshots.get(preference)
                if snapshot is None:
                    self.local_device_note.setText(t("Checking local speech device…"))
                    self.local_status.setText(t("Checking local speech device…"))
                    self.local_download_button.setEnabled(False)
                    self.local_remove_button.setEnabled(False)
                    if preference not in self._local_pending:
                        self._local_pending.add(preference)
                        threading.Thread(target=self._inspect_local,
                                         args=(preference, self._local_generation), daemon=True).start()
                    return
                if isinstance(snapshot, str):
                    self.local_device_note.setText(snapshot)
                    self.local_status.setText(snapshot)
                    self.local_download_button.setEnabled(False)
                    self.local_remove_button.setEnabled(False)
                    return
                note = snapshot["note"]
                fallback = localspeech.last_fallback_note()
                if fallback:
                    note = f"{note} — {fallback}"
                self.local_device_note.setText(note)
                self.local_device_note.setToolTip(snapshot.get("runtime_path", ""))
        if self._download_name:
            if hasattr(self, "local_language_note"):
                self.local_language_note.setVisible(False)
            self.local_download_button.setEnabled(False)
            self.local_remove_button.setEnabled(False)
            return
        if not local:
            self.local_download_button.setEnabled(False)
            self.local_remove_button.setEnabled(False)
            return
        name = self.local_stt_model.currentData()
        preference = self.local_stt_device.currentData() or "auto"
        if snapshot["backend"] == "vulkan":
            for index in range(self.local_stt_model.count()):
                model = self.local_stt_model.itemData(index)
                if localspeech.is_builtin(model):
                    label, note = localspeech.model_label(model)
                    self.local_stt_model.setItemText(index, f"{label} — {t(note)}")
                    continue
                size = localspeech.human_size(snapshot["states"][model].expected)
                self.local_stt_model.setItemText(index, f"Whisper {model} — {size} (Vulkan)")
            if name in snapshot["cpu_only"]:
                self.local_device_note.setText(t("Vulkan model needs downloading; the existing CPU model remains available in Automatic mode."))
        else:
            for index in range(self.local_stt_model.count()):
                model = self.local_stt_model.itemData(index)
                label, note = localspeech.model_label(model)
                current_model = snapshot["states"][model]
                if not localspeech.is_builtin(model) and current_model.path.endswith(".bin"):
                    note = localspeech.human_size(current_model.expected)
                self.local_stt_model.setItemText(index, f"{label} — {t(note)}")
        current = snapshot["states"][name]
        if (snapshot["backend"] != "vulkan" or
                preference == "auto" and localspeech.vulkan_speech._failed) and current.path.endswith(".bin"):
            self.local_device_note.setText(t("CPU (whisper.cpp model)"))
        cuda_offer = (snapshot["backend"] != "vulkan"
                      and cuda_libs.offer(preference))
        if current.installed:
            import speech_sources
            shared = any(speech_sources.selected(kind, name) is not None for kind in ("ct2", "ggml"))
            self.local_remove_button.setText(t("Disconnect") if shared else t("Remove"))
            self.local_status.setText(t(
                "{name} is installed ({size}) and ready.",
                name=name, size=localspeech.human_size(current.size)))
            self.local_remove_button.setEnabled(True)
            if cuda_offer:
                self.local_status.setText(t(
                    "{name} is installed ({size}) and ready. GPU support "
                    "({cuda_size}) can be downloaded; until then the model "
                    "runs on CPU.",
                    name=name, size=localspeech.human_size(current.size),
                    cuda_size=localspeech.human_size(cuda_libs.download_size())))
                self._download_cuda_only = True
                self.local_download_button.setEnabled(True)
            else:
                self._download_cuda_only = False
                self.local_download_button.setEnabled(True)
                missing_engine = snapshot["backend"] == "vulkan" and not snapshot.get("runtime_ready", False)
                self.local_download_button.setText(t("Download engine") if missing_engine else t("Re-download"))
                if missing_engine:
                    self.local_status.setText(t("The model is installed, but the Vulkan engine is missing. Download the engine to continue."))
            return
        self.local_status.setText(t(
            "{name} is not downloaded yet — {size}. Downloaded once, it "
            "works offline after that.", name=name,
            size=localspeech.human_size(current.expected)))
        self._download_cuda_only = False
        self.local_download_button.setEnabled(True)
        self.local_remove_button.setEnabled(False)

    def _inspect_local(self, preference, generation=None):
        """No widgets here: driver probes and filesystem inspection may block."""
        try:
            names = localspeech.model_names()
            try:
                resolved = localspeech.get_best_device(preference)
                note = localspeech.describe_device(preference, resolved=resolved)
                storage_preference = resolved[0]
            except localspeech.LocalSpeechError as exc:
                note = str(exc)
                storage_preference = preference if preference != "auto" else "cpu"
            # Failed auto Vulkan sessions still keep GGML models visible.
            if preference == "auto" and localspeech.vulkan_speech._failed:
                storage_preference = "vulkan"
            snapshot = dict(
                note=note,
                runtime_ready=vulkan_runtime.ready() if storage_preference == "vulkan" else True,
                backend="vulkan" if storage_preference == "vulkan" else "cpu",
                states={name: localspeech.state(name, device_preference=storage_preference)
                        for name in names},
                cpu_only={name for name in names
                          if not localspeech.is_builtin(name)
                          and not localspeech.vulkan_speech.installed(name)
                          and localspeech._is_installed(name)})
            if snapshot["backend"] == "vulkan":
                if snapshot["runtime_ready"]:
                    snapshot["runtime_path"] = str(vulkan_runtime.resolve())
                    snapshot["note"] += "\n" + t("Vulkan engine ready. Hover here to see its location.")
                else:
                    snapshot["note"] += "\n" + t("The Vulkan engine is missing. Scan, select or download it in Settings.")
        except Exception as exc:
            logging.getLogger("wordarc.settings").warning(
                "local device inspection failed: %s", type(exc).__name__)
            snapshot = t("Could not check the local speech device.")
        try:
            self._local_inspected.emit(preference, self._local_generation if generation is None else generation, snapshot)
        except RuntimeError:
            pass  # window was deleted while the driver was answering

    def _on_local_inspected(self, preference, generation, snapshot):
        if generation != self._local_generation:
            return
        self._local_pending.discard(preference)
        self._local_snapshots[preference] = snapshot
        self._refresh_local_controls()
        if getattr(self, "_local_status_error", ""):
            self.local_status.setText(self._local_status_error)

    def _download_local_model(self):
        self._local_status_error = ""
        name = self.local_stt_model.currentData()
        preference = self.local_stt_device.currentData() or "auto"
        cuda_only = self._download_cuda_only and cuda_libs.offer(preference)
        if self._download_name or not name:
            return
        snapshot = self._local_snapshots.get(preference, {})
        current = snapshot.get("states", {}).get(name) if isinstance(snapshot, dict) else None
        if localspeech.is_builtin(name):
            return
        repair_vulkan = (preference == "vulkan" or current is not None and current.path.endswith(".bin"))
        model_installed = bool(current and current.installed)
        force = model_installed and not cuda_only and not (repair_vulkan and not snapshot.get("runtime_ready", False))
        if force and not confirm_box(self, t("Re-download"), t(
                "Download {name} again? The current model stays available until the replacement is verified.", name=name)):
            return
        # Install-time system check: missing Python packages are offered for
        # automatic install; a driver without the GPU runtime is offered the
        # runtime download first. Nothing missing -> straight on.
        status = (dict(packages_missing=[], driver=False, gpu_ready=True)
                  if repair_vulkan else localspeech.prerequisite_status())
        missing = list(status["packages_missing"])
        cuda_first = False
        if missing:
            if not confirm_box(self, t("Install"), t(
                    "The local engine needs {packages}. Install them "
                    "automatically and continue with the setup?",
                    packages=", ".join(missing))):
                return
        elif not cuda_only and cuda_libs.offer(preference):
            size = localspeech.human_size(cuda_libs.download_size())
            if confirm_box(self, t("Download"), t(
                    "GPU support ({size}) is not installed yet. Download it "
                    "first, then the {name} model? Answering No downloads "
                    "only the model for CPU use.",
                    size=size, name=name)):
                cuda_first = True
        self._download_name = name
        self._download_stop.clear()
        self.local_stt_model.setEnabled(False)
        self.local_stt_device.setEnabled(False)
        self.local_download_button.setEnabled(False)
        self.local_remove_button.setEnabled(False)
        self.download_cancel.setEnabled(True)
        self.download_panel.show()
        self.model_setup.setTabVisible(1, True)
        self.model_setup.setCurrentIndex(1)
        title = t("GPU support") if cuda_only else name
        self.download_title.setText(t("Downloading {name}…", name=title))
        self.download_details.setText(t("Connecting…"))
        self.download_bar.setRange(0, 0)
        self.local_status.setText(t("Downloading {name}…", name=title))
        def work():
            try:
                if missing:
                    self._deliver("_local_download_progress",
                                  localspeech.DownloadProgress(
                                      name, 0, 0, 0.0, None,
                                      t("Installing…"), "installing"))
                    localspeech.install_missing_packages(missing)
                if cuda_first or cuda_only:
                    self._fetch_cuda_support(name)
                if repair_vulkan:
                    vulkan_runtime.ensure(
                        should_stop=self._download_stop.is_set,
                        progress=lambda done, total: self._deliver(
                            "_local_download_progress", localspeech.DownloadProgress(
                                name, done, total, 0.0, None, t("Vulkan engine"), "download")))
                    localspeech.vulkan_speech._devices_cache = ()
                    localspeech.vulkan_speech._failed = False
                    localspeech.vulkan_speech._failure_note = ""
                if not cuda_only:
                    localspeech.download(
                        name, should_stop=self._download_stop.is_set,
                        device_preference="vulkan" if repair_vulkan else preference,
                        force=force,
                        on_progress=lambda progress: self._deliver(
                            "_local_download_progress", progress))
                self._deliver("_local_download_done", name, "")
            except Exception as exc:
                self._deliver("_local_download_done", name, str(exc))
        threading.Thread(target=work, daemon=True).start()

    def _scan_vulkan_engine(self):
        if self._download_name:
            return
        from engine_scan_ui import EngineScanDialog
        if self._engine_scan_dialog is not None and self._engine_scan_dialog.isVisible():
            self._engine_scan_dialog.raise_()
            self._engine_scan_dialog.activateWindow()
            return
        self._engine_scan_dialog = EngineScanDialog(self)
        self._engine_scan_dialog.selected.connect(self._on_engine_source_selected)
        self._engine_scan_dialog.download_requested.connect(
            self._on_scan_download_requested)
        self._engine_scan_dialog.show()
        self._engine_scan_dialog.start()

    def _on_scan_download_requested(self):
        """The scan found no models: close it and show the model download."""
        if self._engine_scan_dialog is not None:
            self._engine_scan_dialog.accept()
        self.navigate_to("settings", "audio_models")

    def _toggle_all_cleanup(self, checked):
        """Master switch: set dictation, meeting and file cleanup together."""
        for box in (self.cleanup_enabled, self.meeting_cleanup,
                    self.file_cleanup):
            with QSignalBlocker(box):
                box.setChecked(checked)
        self._refresh_cleanup_all()

    def _refresh_cleanup_all(self):
        states = (self.cleanup_enabled.isChecked(),
                  self.meeting_cleanup.isChecked(),
                  self.file_cleanup.isChecked())
        with QSignalBlocker(self.cleanup_all):
            self.cleanup_all.setChecked(all(states))
        names = (t("Dictation"), t("Meeting"), t("Audio file"))
        chips = []
        colors = theme.palette()
        for name, on in zip(names, states):
            color = colors.success if on else colors.muted
            label = name if on else f"<s>{name}</s>"
            chips.append(f"<span style='color:{color}'>●</span> {label}")
        self.cleanup_scope.setText(" &nbsp;&nbsp; ".join(chips))

    def _on_engine_source_selected(self, choice):
        model = choice["model"]
        # Apply the combination together: intermediate "local + old auto"
        # state must not start a second device worker while selection changes.
        blockers = [QSignalBlocker(combo) for combo in (
            self.transcribe_engine, self.local_stt_device, self.local_stt_model)]
        self._select_data(self.transcribe_engine, "local")
        self._select_data(self.local_stt_device, choice["device"])
        self._select_data(self.local_stt_model, model.name)
        del blockers
        self.conf["transcribe_engine"] = "local"
        self.conf["local_stt_device"] = choice["device"]
        self.conf["local_stt_model"] = model.name
        try:
            self.conf.save()
        except OSError as exc:
            warn_box(self, t("Could not save settings"), str(exc))
        self._refresh_engine_inspection()

    def _refresh_engine_inspection(self):
        self._local_status_error = ""
        self._local_generation += 1
        self._local_pending.clear()
        self._local_snapshots.clear()
        # A new engine setup voids old failure verdicts; the next recording
        # probes again instead of replaying them.
        localspeech.reset_cuda_state(self.conf)
        # Resolving/probing stays on the inspection worker, never the Qt thread.
        vulkan_runtime._cached = None
        vulkan_runtime._checked.clear()
        localspeech.vulkan_speech._devices_cache = ()
        localspeech.vulkan_speech._failed = False
        localspeech.vulkan_speech._failure_note = ""
        self._refresh_local_controls()

    def _select_vulkan_engine(self):
        if self._download_name:
            return
        path, _ = QFileDialog.getOpenFileName(self, t("Select Vulkan engine"), "", "whisper-cli.exe (whisper-cli.exe)")
        if not path:
            return
        # Use the existing background inspection for validation and persistence.
        def work():
            try:
                vulkan_runtime.select(path)
                localspeech.vulkan_speech._devices_cache = ()
                self._deliver("_vulkan_selected", "")
            except Exception as exc:
                self._deliver("_vulkan_selected", str(exc))
        threading.Thread(target=work, daemon=True).start()

    def _on_vulkan_selected(self, error):
        if error:
            self.local_status.setText(error)
        else:
            self._refresh_engine_inspection()

    def _fetch_cuda_support(self, name):
        """Download the GPU runtime, reporting through the model progress UI."""
        def _progress(done, total):
            self._deliver("_local_download_progress",
                          localspeech.DownloadProgress(
                              name, done, total or 0, 0.0,
                              None, t("GPU support"), "download"))
        cuda_libs.ensure(progress=_progress,
                         should_stop=self._download_stop.is_set)

    def _on_local_download_progress(self, progress):
        if progress.name != self._download_name:
            return
        self.download_title.setText(t("Downloading {name}…", name=progress.name))
        pct = None
        detail_text = ""
        if progress.total:
            self.download_bar.setRange(0, 1000)
            pct = min(100.0, progress.completed * 100.0 / progress.total)
            self.download_bar.setValue(min(1000, int(progress.completed * 1000 / progress.total)))
            eta = t("Calculating…") if progress.remaining is None else t("{seconds} s", seconds=round(progress.remaining))
            detail_text = t(
                "{done} / {total} · {speed}/s · Remaining: {eta}",
                done=localspeech.human_size(progress.completed) or "0 MB",
                total=localspeech.human_size(progress.total),
                speed=localspeech.human_size(progress.speed) or "0 KB", eta=eta)
            self.download_details.setText(detail_text)
        phase_text = (t("Verifying files…") if progress.phase == "verifying" else
                      t("Retrying connection…") if progress.phase == "retrying" else progress.filename)
        self.download_file.setText(phase_text)
        if hasattr(self, "activity_bar"):
            self.activity_bar.update_job(job_progress.JobProgress(
                job_id="model_download",
                title=t("Model download"),
                stage=t("Downloading {name}…", name=progress.name),
                percent=pct,
                eta_seconds=progress.remaining,
                detail=detail_text or phase_text,
                cancellable=True,
                active=True,
            ))

    def _on_local_download_done(self, name, error):
        if name != self._download_name:
            return
        cuda_only = self._download_cuda_only
        self._download_cuda_only = False
        cancelled = self._download_stop.is_set()
        self._download_name = None
        self.local_stt_model.setEnabled(True)
        self.local_stt_device.setEnabled(True)
        self.download_cancel.setEnabled(False)
        self._local_snapshots.clear()
        self._refresh_local_controls()
        if error:
            what = t("GPU support") if cuda_only else name
            message = t("Download stopped. Press Download to resume.") if cancelled else t("Could not download {name}: {error}", name=what, error=error)
            self._local_status_error = message
            self.local_status.setText(message)
            self.download_title.setText(message)
            self.download_title.setToolTip(message)
            self.download_bar.setRange(0, 1000)
            if hasattr(self, "activity_bar"):
                self.activity_bar.update_job(job_progress.JobProgress(
                    job_id="model_download",
                    title=t("Model download"),
                    stage=message,
                    cancellable=False,
                    active=False,
                    failed=not cancelled,
                ))
        else:
            self.download_bar.setRange(0, 1000)
            self.download_bar.setValue(1000)
            # A new runtime/model/packages void old failure verdicts.
            localspeech.reset_cuda_state(self.conf)
            ready = t("GPU support ready.") if cuda_only else t("Model ready: {name}", name=name)
            self.download_title.setText(ready)
            self.download_file.setText("")
            self.save_banner.show_saved(ready)
            if hasattr(self, "activity_bar"):
                self.activity_bar.update_job(job_progress.JobProgress(
                    job_id="model_download",
                    title=t("Model download"),
                    stage=ready,
                    percent=100.0,
                    cancellable=False,
                    active=False,
                ))

    def _remove_local_model(self):
        name = self.local_stt_model.currentData()
        if not name or localspeech.is_builtin(name):
            return
        preference = self.local_stt_device.currentData() or "auto"
        import speech_sources
        if any(speech_sources.selected(kind, name) is not None for kind in ("ct2", "ggml")):
            if confirm_box(self, t("Disconnect"), t("Disconnect this shared model? Its files stay available to other applications.")):
                localspeech.remove(name, device_preference=preference)
                self._refresh_engine_inspection()
            return
        if not confirm_box(self, t("Remove"), t(
                "Delete the downloaded {name} model? {size} goes back to the "
                "disk. Nothing else is touched.", name=name,
                size=localspeech.human_size(localspeech.state(name, device_preference=preference).size))):
            return
        localspeech.remove(name, device_preference=preference)
        self._local_snapshots.clear()
        self._refresh_local_controls()

    THEME_ORDER = ("dark", "light")
    THEME_LABELS = {"dark": "Dark", "light": "Light"}

    def _refresh_header_lang(self):
        code = self.conf["ui_language"]
        label = dict(i18n.LANGUAGES).get(code, "English")
        self.header_lang.setText(label)

    def _refresh_header_theme(self):
        mode = self.conf["theme_mode"]
        if mode not in self.THEME_ORDER:
            mode = "dark"
        self.header_theme.setText(t(self.THEME_LABELS[mode]))

    def _refresh_nav_icons(self):
        if not hasattr(self, "nav"):
            return
        icon_color = theme.palette().text
        for row in range(self.nav.count()):
            item = self.nav.item(row)
            page_id = item.data(Qt.ItemDataRole.UserRole)
            icon = _nav_icon(page_id, icon_color)
            self._rail_icons[page_id] = icon
            item.setIcon(icon)
        self._sync_tool_settings_button()

    def _toggle_lang(self):
        """Header language button: pick one of 13 languages from the menu, apply at once."""
        from PyQt6.QtWidgets import QMenu
        menu = QMenu(self)
        current = self.conf["ui_language"]
        for code, label in i18n.LANGUAGES:
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(code == current)
            action.triggered.connect(lambda _=False, c=code: self._apply_lang(c))
        menu.exec(self.header_lang.mapToGlobal(self.header_lang.rect().bottomLeft()))

    def _apply_lang(self, code):
        """Save the selected language and rebuild the window."""
        if code == self.conf["ui_language"]:
            return
        self.conf["ui_language"] = code
        self.conf["ui_language_explicit"] = True
        self._select_data(self.ui_language, code)
        try:
            self.conf.save()
        except OSError:
            logging.getLogger("wordarc.ui").warning(
                "language changed but could not be persisted")
        i18n.set_language(code)
        self._refresh_header_lang()
        # The window rebuilds itself on the signal, and the app installs Qt's
        # translator before it does, so both languages change together.
        self.language_changed.emit()

    def _cycle_theme(self):
        """Step to the next theme; each click applies immediately."""
        try:
            mode = self.THEME_ORDER[
                (self.THEME_ORDER.index(self.conf["theme_mode"]) + 1)
                % len(self.THEME_ORDER)
            ]
        except ValueError:
            mode = "dark"
        self.conf["theme_mode"] = mode
        self._refresh_header_theme()
        theme.ThemeManager.apply(mode, QGuiApplication.instance())
        self._refresh_nav_icons()
        try:
            self.conf.save()
        except OSError:
            logging.getLogger("wordarc.ui").warning(
                "theme changed but could not be persisted")

    # ---- pages ---------------------------------------------------------

    def _dictation_tab(self):
        """Dictation workspace: capture on the left, transcript on the right.

        The page is built final, in place: no later pass moves these
        controls around, so every widget the window keeps a reference to
        stays alive as long as the window does.
        """
        self.mic = FitsOnScreenCombo()
        self.mic.setProperty("searchable", True)
        self.refresh_audio_devices = QPushButton(t("Reload"))
        self.refresh_audio_devices.clicked.connect(self._refresh_audio_devices)
        self.language = FitsOnScreenCombo()
        for label, code in LANGUAGES:
            self.language.addItem(t(label), code)
        self.duck_background = QCheckBox(
            t("Lower background audio while dictating"))
        self.duck_background.setToolTip(t(
            "Lowers the speaker/headphone volume while recording, then "
            "restores it. Playback keeps playing."))
        self.duck_reduction = QSpinBox()
        self.duck_reduction.setRange(5, 95)
        self.duck_reduction.setSuffix(" %")
        self.duck_background.toggled.connect(self.duck_reduction.setEnabled)
        self.cleanup_enabled = QCheckBox(t("Clean the transcript with a model"))
        controls = self._card("Dictation", [
            ("Microphone", self._row(self.mic, self.refresh_audio_devices)),
            ("Speech language", self.language),
            self.duck_background,
            ("Reduction", self.duck_reduction),
            self.cleanup_enabled,
        ])
        left = self._column([self._record_controls("dictation"), controls])

        self.dictation_output = QPlainTextEdit()
        self.dictation_output.setReadOnly(True)
        self._editor(self.dictation_output, 160)
        self.dictation_output.setPlaceholderText(t("Your next dictation appears here."))
        copy = QPushButton(t("Copy"))
        copy.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.dictation_output.toPlainText()))
        result = self._card("Latest dictation", [self.dictation_output, copy])
        result.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

        right = self._column([
            result, self._history_box(),
        ])
        return Workspace(left, right)

    def _dictation_section_cards(self):
        """Rarely-touched dictation cards: limits, output and cleanup rules.

        Built here, placed in the Dictation settings section; the tool page
        keeps only action, status, result and history.
        """
        self.max_seconds = QSpinBox()
        self.max_seconds.setRange(10, 3600)
        self.max_seconds.setSuffix(t(" s"))
        self.skip_silent = QCheckBox(t("Skip silent recordings (don't call the API)"))
        self.keep_audio = QCheckBox(t("Keep audio files (%LOCALAPPDATA%\\WordArc\\recordings)"))
        self.silence_db = QSpinBox()
        self.silence_db.setRange(-80, -20)
        self.silence_db.setSuffix(" dB")
        self.silence_db.setToolTip(t(
            "Speech also has to rise {margin} dB above the recording's own noise "
            "floor, so this absolute floor rarely needs touching. Lower it if quiet "
            "speech gets dropped; raise it if noise still gets through.",
            margin=10,
        ))
        self.filter_hallucinations = QCheckBox(
            t("Discard stock phrases models invent for near-silent audio")
        )
        self.filter_hallucinations.setToolTip(
            t("Whisper answers silence with things like “Thanks for watching”.")
        )
        advanced = QGroupBox(t("Advanced"))
        advanced.setObjectName("nestedCard")
        advanced_layout = QVBoxLayout(advanced)
        advanced_form = QFormLayout()
        advanced_form.setContentsMargins(0, 0, 0, 0)
        advanced_form.addRow(t("Silence threshold"), self.silence_db)
        advanced_layout.addLayout(advanced_form)
        # Beside the threshold row the checkbox would lose the whole label
        # column and elide; full card width fits it.
        advanced_layout.addWidget(self.filter_hallucinations)
        recording, body = self._section_card(
            "Recording", "How long a recording may run, and what is kept.")
        self.shortcut = self._shortcut_box("Ctrl+Space")
        self.shortcut_status = QLabel("")
        self.shortcut_status.setObjectName("muted")
        self.shortcut_status.setWordWrap(True)
        body.addWidget(self._label_row("Shortcut", self.shortcut))
        body.addWidget(self.shortcut_status)
        body.addWidget(self._label_row("Longest recording", self.max_seconds))
        body.addWidget(self.skip_silent)
        body.addWidget(self.keep_audio)
        body.addWidget(advanced)

        self.auto_paste = QCheckBox(t("Paste the text into the focused window"))
        self.paste_shortcut = self._shortcut_box()
        self.paste_shortcut.setToolTip(
            t("Terminals usually want Ctrl+Shift+V. Change this if pasting does nothing.")
        )
        self.restore_clipboard = QCheckBox(t("Restore the previous clipboard after pasting"))
        output = self._card("Output", [
            self.auto_paste,
            ("Paste key", self.paste_shortcut),
            self.restore_clipboard,
        ])

        self.translate_enabled = QCheckBox(t("Translate dictation to English"))
        self.translate_mode = FitsOnScreenCombo()
        self.translate_mode.addItem(t("Academic English"), "academic")
        self.translate_mode.addItem(t("Game English"), "game")
        cleanup = self._card("Cleanup", [
            self.translate_enabled,
            self.translate_mode,
            self._shared_ai_note(),
        ])
        return [recording, output, cleanup]

    def _notes_tab(self):
        """Full-width Notes list with compact single-row toolbar and popup editor."""
        wrapper = QWidget()
        root = QVBoxLayout(wrapper)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # Responsive toolbar: stays on one row on wide windows, wraps cleanly on narrow windows.
        self.note_search = QLineEdit()
        self.note_search.setPlaceholderText(t("Search notes…"))
        self.note_search.setClearButtonEnabled(True)
        self.note_search.setFixedWidth(175)
        self.note_search.textChanged.connect(lambda _txt: self.refresh_notes())

        self._note_filter_buttons = {}
        toolbar_items = [self.note_search]
        for key, label in (
            ("active", "Active"),
            ("done", "Done"),
            ("archive", "Archive"),
            ("all", "All"),
        ):
            btn = QPushButton(t(label))
            btn.setObjectName("modePill")
            btn.setCheckable(True)
            btn.setChecked(key == self._note_filter)
            btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, k=key: self._set_note_filter(k))
            self._note_filter_buttons[key] = btn
            toolbar_items.append(btn)

        self.note_record_btn = QPushButton(t("Voice note"))
        self.note_record_btn.setObjectName("primaryButton")
        self.note_record_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.note_record_btn.clicked.connect(self.note_record_requested.emit)
        self.note_new_btn = QPushButton(t("New note"))
        self.note_new_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.note_new_btn.clicked.connect(self._create_blank_note)
        toolbar_items.extend([self.note_record_btn, self.note_new_btn])

        toolbar_widget = _FlowRow(toolbar_items, spacing=6)
        root.addWidget(toolbar_widget)

        # Safety / recovery notice (hidden unless needed)
        self.note_alert_bar = QFrame()
        self.note_alert_bar.setObjectName("sharedAiNote")
        alert_layout = QHBoxLayout(self.note_alert_bar)
        alert_layout.setContentsMargins(10, 6, 10, 6)
        self.note_alert_label = QLabel("")
        self.note_alert_label.setWordWrap(True)
        alert_layout.addWidget(self.note_alert_label, 1)
        self.note_alert_bar.hide()
        root.addWidget(self.note_alert_bar)

        # Undo delete bar (hidden by default)
        self.note_undo_bar = QFrame()
        self.note_undo_bar.setObjectName("sharedAiNote")
        undo_layout = QHBoxLayout(self.note_undo_bar)
        undo_layout.setContentsMargins(10, 6, 10, 6)
        self.note_undo_label = QLabel(t("Note deleted."))
        undo_layout.addWidget(self.note_undo_label, 1)
        undo_btn = QPushButton(t("Undo"))
        undo_btn.clicked.connect(self._undo_delete_note)
        undo_layout.addWidget(undo_btn)
        self.note_undo_bar.hide()
        root.addWidget(self.note_undo_bar)

        # Full-width Notes card
        list_card = QGroupBox(t("Notes"))
        list_layout = QVBoxLayout(list_card)
        list_layout.setContentsMargins(10, 8, 10, 10)
        list_layout.setSpacing(6)
        self.note_list = QListWidget()
        self.note_list.setItemDelegate(_NoteItemDelegate(self.note_list))
        self.note_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.note_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.note_list.setMouseTracking(True)
        self.note_list.itemClicked.connect(self._on_note_item_clicked)
        self.note_list.currentItemChanged.connect(self._on_note_selected)
        self.note_empty_label = QLabel(t("No notes here yet. Press your shortcut or click Voice note."))
        self.note_empty_label.setObjectName("muted")
        self.note_empty_label.setWordWrap(True)
        self.note_empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        list_layout.addWidget(self.note_list, 1)
        list_layout.addWidget(self.note_empty_label)
        self.note_status_label = QLabel("")
        self.note_status_label.setObjectName("muted")
        self.note_status_label.hide()
        list_layout.addWidget(self.note_status_label)
        list_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        root.addWidget(list_card, 1)

        # Popup editor dialog (opened when user clicks a note or creates a new one)
        self._note_dialog = _NoteEditorDialog(self)
        self._note_dialog.closed.connect(self._flush_note_edit)
        dialog_root = QVBoxLayout(self._note_dialog)
        dialog_root.setContentsMargins(16, 14, 16, 14)
        dialog_root.setSpacing(10)

        self.note_title_edit = QLineEdit()
        self.note_title_edit.setPlaceholderText(t("Note title"))
        title_font = QFont(self.note_title_edit.font())
        title_font.setPointSizeF(12.5)
        title_font.setWeight(QFont.Weight.Bold)
        self.note_title_edit.setFont(title_font)
        self.note_title_edit.textChanged.connect(self._schedule_note_save)
        dialog_root.addWidget(self.note_title_edit)

        action_row = QWidget()
        action_layout = QHBoxLayout(action_row)
        action_layout.setContentsMargins(0, 0, 0, 0)
        action_layout.setSpacing(6)
        self.note_pin_btn = QPushButton(t("Pin"))
        self.note_pin_btn.setObjectName("modePill")
        self.note_pin_btn.setCheckable(True)
        self.note_pin_btn.clicked.connect(self._toggle_current_note_pin)
        self.note_done_btn = QPushButton(t("Done"))
        self.note_done_btn.setObjectName("modePill")
        self.note_done_btn.setCheckable(True)
        self.note_done_btn.clicked.connect(self._toggle_current_note_done)
        self.note_archive_btn = QPushButton(t("Archive"))
        self.note_archive_btn.clicked.connect(self._toggle_current_note_archive)
        self.note_delete_btn = QPushButton(t("Delete"))
        self.note_delete_btn.setObjectName("dangerButton")
        self.note_delete_btn.clicked.connect(self._delete_current_note)
        action_layout.addWidget(self.note_pin_btn)
        action_layout.addWidget(self.note_done_btn)
        action_layout.addWidget(self.note_archive_btn)
        action_layout.addStretch(1)
        action_layout.addWidget(self.note_delete_btn)
        dialog_root.addWidget(action_row)

        self.note_tags_edit = QLineEdit()
        self.note_tags_edit.setPlaceholderText(t("Tags (comma separated, e.g. work, idea)"))
        self.note_tags_edit.textChanged.connect(self._schedule_note_save)
        dialog_root.addWidget(self.note_tags_edit)

        self.note_body_edit = QPlainTextEdit()
        self._editor(self.note_body_edit, 220)
        self.note_body_edit.setPlaceholderText(t("Write or dictate your note…"))
        self.note_body_edit.textChanged.connect(self._schedule_note_save)
        dialog_root.addWidget(self.note_body_edit, 1)

        # Collapsible raw transcript section
        self.note_raw_toggle = QPushButton("▸ " + t("Raw transcript"))
        self.note_raw_toggle.setObjectName("linkButton")
        self.note_raw_toggle.setCheckable(True)
        self.note_raw_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.note_raw_toggle.toggled.connect(self._toggle_raw_transcript)
        self.note_meta_label = QLabel("")
        self.note_meta_label.setObjectName("muted")
        raw_head = QHBoxLayout()
        raw_head.setContentsMargins(0, 0, 0, 0)
        raw_head.addWidget(self.note_raw_toggle)
        raw_head.addStretch(1)
        raw_head.addWidget(self.note_meta_label)
        dialog_root.addLayout(raw_head)

        self.note_raw_view = QPlainTextEdit()
        self.note_raw_view.setReadOnly(True)
        self._editor(self.note_raw_view, 90)
        self.note_raw_view.hide()
        dialog_root.addWidget(self.note_raw_view)

        # Bottom utility bar
        util_row = QWidget()
        util_layout = QHBoxLayout(util_row)
        util_layout.setContentsMargins(0, 0, 0, 0)
        util_layout.setSpacing(6)
        self.note_copy_btn = QPushButton(t("Copy"))
        self.note_copy_btn.clicked.connect(self._copy_current_note)
        self.note_speak_btn = QPushButton(t("Read aloud"))
        self.note_speak_btn.clicked.connect(self._speak_current_note)
        self.note_reprocess_btn = QPushButton(t("Reprocess"))
        self.note_reprocess_btn.clicked.connect(self._reprocess_current_note)
        self.note_export_md_btn = QPushButton(t("Export .md"))
        self.note_export_md_btn.clicked.connect(self._export_current_note_md)
        self.note_dialog_close_btn = QPushButton(t("Close"))
        self.note_dialog_close_btn.clicked.connect(self._note_dialog.close)
        util_layout.addWidget(self.note_copy_btn)
        util_layout.addWidget(self.note_speak_btn)
        util_layout.addWidget(self.note_reprocess_btn)
        util_layout.addWidget(self.note_export_md_btn)
        util_layout.addStretch(1)
        util_layout.addWidget(self.note_dialog_close_btn)
        dialog_root.addWidget(util_row)

        self._note_editor_widgets = (
            self.note_title_edit, self.note_tags_edit, self.note_body_edit,
            self.note_pin_btn, self.note_done_btn, self.note_archive_btn,
            self.note_delete_btn, self.note_copy_btn, self.note_speak_btn,
            self.note_reprocess_btn, self.note_export_md_btn, self.note_raw_toggle,
        )
        self._set_note_editor_enabled(False)
        return wrapper

    def _notes_section_cards(self):
        """Contextual settings drawer cards for Quick Voice Notes."""
        recording, body = self._section_card(
            "Shortcut and recording",
            "Choose a key, speech engine and limits for voice notes.",
        )
        self.note_shortcut = self._shortcut_box(t("Not set"))
        body.addWidget(self._label_row("Shortcut", self.note_shortcut))
        self.note_shortcut_status = QLabel("")
        self.note_shortcut_status.setObjectName("muted")
        self.note_shortcut_status.setWordWrap(True)
        body.addWidget(self.note_shortcut_status)

        self.note_stt_engine = FitsOnScreenCombo()
        self.note_stt_engine.addItem(t("Same as dictation"), "")
        for label, value in localspeech.ENGINES:
            self.note_stt_engine.addItem(t(label), value)
        body.addWidget(self._label_row("Speech engine", self.note_stt_engine))

        self.note_language = FitsOnScreenCombo()
        self.note_language.addItem(t("Same as dictation"), "")
        for label, code in LANGUAGES:
            self.note_language.addItem(t(label), code)
        body.addWidget(self._label_row("Speech language", self.note_language))

        self.note_max_seconds = QSpinBox()
        self.note_max_seconds.setRange(10, 3600)
        self.note_max_seconds.setSuffix(t(" s"))
        body.addWidget(self._label_row("Longest recording", self.note_max_seconds))

        self.note_keep_audio = QCheckBox(
            t("Keep audio files (%LOCALAPPDATA%\\WordArc\\recordings)"))
        body.addWidget(self.note_keep_audio)

        cleanup, cbody = self._section_card(
            "Cleanup and prompt",
            "Structure transcripts into titled, readable notes with a dedicated prompt.",
        )
        self.note_cleanup_enabled = QCheckBox(
            t("Clean and structure notes with a model"))
        cbody.addWidget(self.note_cleanup_enabled)

        self.note_model = FitsOnScreenCombo()
        self.note_model.setEditable(True)
        self.note_model.addItems(CLEANUP_MODELS)
        cbody.addWidget(self._label_row("Model", self.note_model))

        self.note_reasoning = FitsOnScreenCombo()
        for label, value in REASONING_LEVELS:
            self.note_reasoning.addItem(t(label), value)
        cbody.addWidget(self._label_row("Reasoning", self.note_reasoning))

        self.note_prompt = QPlainTextEdit()
        self._editor(self.note_prompt, 150)
        cbody.addWidget(self._label_row("Note prompt", self.note_prompt))

        reset_prompt = QPushButton(t("Reset to default"))
        reset_prompt.clicked.connect(
            lambda: self.note_prompt.setPlainText(cfg.default_note_prompt()))
        cbody.addWidget(reset_prompt)

        safety, sbody = self._section_card(
            "Backup and safety",
            "Notes are saved atomically with automatic daily snapshots outside the install folder.",
        )
        safety_info = QLabel(t(
            "Stored in %LOCALAPPDATA%\\WordArc\\notes (kept across updates and uninstalls)."))
        safety_info.setObjectName("muted")
        safety_info.setWordWrap(True)
        sbody.addWidget(safety_info)

        backup_btn = QPushButton(t("Backup notes (JSON)"))
        backup_btn.clicked.connect(self._backup_notes_json)
        export_all_btn = QPushButton(t("Export all (Markdown)"))
        export_all_btn.clicked.connect(self._export_all_notes_md)
        restore_btn = QPushButton(t("Restore from backup"))
        restore_btn.clicked.connect(self._restore_notes_json)
        sbody.addWidget(backup_btn)
        sbody.addWidget(export_all_btn)
        sbody.addWidget(restore_btn)

        return [recording, cleanup, safety]

    # ---- notes helpers -------------------------------------------------

    def set_note_store(self, store):
        self.note_store = store
        self.refresh_notes()

    def _ensure_note_store(self):
        if self.note_store is None:
            self.note_store = notes.NoteStore()
        return self.note_store

    def set_note_recording_state(self, state):
        self._note_recording_state = state
        if state == "recording":
            self.note_record_btn.setText(t("Stop and save note"))
            self.note_record_btn.setEnabled(True)
        elif state == "busy":
            self.note_record_btn.setText(t("Saving note…"))
            self.note_record_btn.setEnabled(False)
        else:
            self.note_record_btn.setText(t("Voice note"))
            self.note_record_btn.setEnabled(True)

    def _set_note_filter(self, key):
        self._flush_note_edit()
        self._note_filter = key
        for k, btn in self._note_filter_buttons.items():
            btn.setChecked(k == key)
        self.refresh_notes()

    def open_note(self, note_id):
        self.navigate_to("notes")
        store = self._ensure_note_store()
        note = store.get(note_id)
        if note is not None:
            if note.get("archived"):
                self._note_filter = "archive"
            elif note.get("done"):
                self._note_filter = "done"
            else:
                self._note_filter = "active"
            for k, btn in self._note_filter_buttons.items():
                btn.setChecked(k == self._note_filter)
        self.refresh_notes(select_id=note_id)
        if note is not None:
            self._open_note_dialog(note_id)

    def _on_note_item_clicked(self, item):
        if item is None:
            return
        note_id = item.data(Qt.ItemDataRole.UserRole)
        if note_id:
            self._open_note_dialog(note_id)

    def _open_note_dialog(self, note_id):
        note = self._ensure_note_store().get(note_id)
        if note is None:
            return
        self._load_note_into_editor(note)
        self._note_dialog.setWindowTitle(note.get("title") or t("Selected note"))
        self._note_dialog.show()
        self._note_dialog.raise_()
        self._note_dialog.activateWindow()

    def refresh_notes(self, select_id=None):
        if not hasattr(self, "note_list"):
            return
        store = self._ensure_note_store()
        if store.write_blocked:
            self.note_alert_label.setText(t(
                "Notes file could not be recovered safely. Writes are paused to protect existing data."))
            self.note_alert_bar.show()
        elif store.recovered_from:
            self.note_alert_label.setText(t(
                "Notes recovered from backup: {path}", path=store.recovered_from))
            self.note_alert_bar.show()
        else:
            self.note_alert_bar.hide()

        counts = store.counts()
        labels = {
            "active": t("Active"),
            "done": t("Done"),
            "archive": t("Archive"),
            "all": t("All"),
        }
        for k, btn in self._note_filter_buttons.items():
            btn.setText(f"{labels[k]} ({counts.get(k, 0)})")
            btn.setChecked(k == self._note_filter)

        target_id = select_id if select_id is not None else self._current_note_id
        query = self.note_search.text() if hasattr(self, "note_search") else ""
        items = store.list_notes(status=self._note_filter, query=query)

        self.note_list.blockSignals(True)
        self.note_list.clear()
        selected_row = -1
        for idx, note in enumerate(items):
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, note["id"])
            item.setData(_NoteItemDelegate.NOTE_ROLE, note)
            self.note_list.addItem(item)
            if note["id"] == target_id:
                selected_row = idx
        if selected_row < 0 and items:
            selected_row = 0
        if selected_row >= 0:
            self.note_list.setCurrentRow(selected_row)
            chosen = items[selected_row]
            self._load_note_into_editor(chosen)
        else:
            self._current_note_id = ""
            self._load_note_into_editor(None)
        self.note_list.blockSignals(False)
        has_items = bool(items)
        self.note_list.setVisible(has_items)
        self.note_empty_label.setVisible(not has_items)

    def _on_note_selected(self, current, _previous):
        self._flush_note_edit()
        if current is None:
            self._current_note_id = ""
            self._load_note_into_editor(None)
            return
        note_id = current.data(Qt.ItemDataRole.UserRole)
        note = self._ensure_note_store().get(note_id)
        self._load_note_into_editor(note)

    def _set_note_editor_enabled(self, enabled):
        for w in self._note_editor_widgets:
            w.setEnabled(enabled)

    def _load_note_into_editor(self, note):
        self._note_loading = True
        try:
            if note is None:
                self._current_note_id = ""
                self.note_title_edit.setText("")
                self.note_tags_edit.setText("")
                self.note_body_edit.setPlainText("")
                self.note_raw_view.setPlainText("")
                self.note_meta_label.setText("")
                self.note_pin_btn.setChecked(False)
                self.note_done_btn.setChecked(False)
                self.note_archive_btn.setText(t("Archive"))
                self._set_note_editor_enabled(False)
                return
            self._current_note_id = note["id"]
            self.note_title_edit.setText(note.get("title", ""))
            self.note_tags_edit.setText(", ".join(note.get("tags") or []))
            self.note_body_edit.setPlainText(note.get("body", ""))
            raw = note.get("raw_transcript", "")
            self.note_raw_view.setPlainText(raw)
            self.note_pin_btn.setChecked(bool(note.get("pinned")))
            self.note_done_btn.setChecked(bool(note.get("done")))
            self.note_archive_btn.setText(
                t("Unarchive") if note.get("archived") else t("Archive"))
            meta_parts = []
            dur = float(note.get("duration") or 0.0)
            if dur > 0:
                mins, secs = divmod(int(dur), 60)
                meta_parts.append(f"{mins}:{secs:02d}")
            eng = (note.get("stt_engine") or "").strip()
            if eng:
                meta_parts.append(eng)
            self.note_meta_label.setText(" · ".join(meta_parts))
            self._set_note_editor_enabled(True)
            self.note_raw_toggle.setEnabled(bool(raw))
        finally:
            self._note_loading = False

    def _schedule_note_save(self):
        if self._note_loading or not self._current_note_id:
            return
        self._note_save_timer.start()

    def _flush_note_edit(self):
        if self._note_save_timer.isActive():
            self._note_save_timer.stop()
        if self._note_loading or not self._current_note_id:
            return
        store = self._ensure_note_store()
        updated = store.update_note(
            self._current_note_id,
            title=self.note_title_edit.text().strip() or t("Untitled note"),
            tags=notes.normalize_tags(self.note_tags_edit.text()),
            body=self.note_body_edit.toPlainText(),
        )
        if updated is not None:
            for i in range(self.note_list.count()):
                item = self.note_list.item(i)
                if item.data(Qt.ItemDataRole.UserRole) == updated["id"]:
                    item.setData(_NoteItemDelegate.NOTE_ROLE, updated)
                    self.note_list.viewport().update()
                    break

    def _create_blank_note(self):
        self._flush_note_edit()
        store = self._ensure_note_store()
        note = store.add_note(title=t("New note"), body="")
        if self._note_filter not in ("active", "all"):
            self._note_filter = "active"
        self.refresh_notes(select_id=note["id"])
        self._open_note_dialog(note["id"])
        self.note_title_edit.setFocus()
        self.note_title_edit.selectAll()

    def _toggle_current_note_pin(self):
        if not self._current_note_id:
            return
        self._flush_note_edit()
        self._ensure_note_store().toggle_pin(self._current_note_id)
        self.refresh_notes(select_id=self._current_note_id)

    def _toggle_current_note_done(self):
        if not self._current_note_id:
            return
        self._flush_note_edit()
        self._ensure_note_store().toggle_done(self._current_note_id)
        self.refresh_notes(select_id=self._current_note_id)

    def _toggle_current_note_archive(self):
        if not self._current_note_id:
            return
        self._flush_note_edit()
        self._ensure_note_store().toggle_archive(self._current_note_id)
        self.refresh_notes(select_id=self._current_note_id)

    def _delete_current_note(self):
        if not self._current_note_id:
            return
        self._flush_note_edit()
        removed = self._ensure_note_store().delete_note(self._current_note_id)
        if removed is not None:
            self._last_deleted_note = removed
            self.note_undo_label.setText(
                t("Deleted: {title}", title=removed.get("title") or t("Untitled note")))
            self.note_undo_bar.show()
            self._note_undo_timer.start()
        self._current_note_id = ""
        if hasattr(self, "_note_dialog") and self._note_dialog.isVisible():
            self._note_dialog.hide()
        self.refresh_notes()

    def _undo_delete_note(self):
        if self._last_deleted_note is None:
            return
        restored = self._ensure_note_store().restore_note(self._last_deleted_note)
        self._last_deleted_note = None
        self._hide_note_undo()
        if restored is not None:
            self.refresh_notes(select_id=restored["id"])

    def _hide_note_undo(self):
        self._note_undo_timer.stop()
        self.note_undo_bar.hide()

    def _toggle_raw_transcript(self, checked):
        arrow = "▾ " if checked else "▸ "
        self.note_raw_toggle.setText(arrow + t("Raw transcript"))
        self.note_raw_view.setVisible(bool(checked))

    def _copy_current_note(self):
        if not self._current_note_id:
            return
        self._flush_note_edit()
        note = self._ensure_note_store().get(self._current_note_id)
        if note is not None:
            QGuiApplication.clipboard().setText(notes.format_note_text(note))
            self.note_status_label.setText(t("Copied."))
            self.note_status_label.show()

    def _speak_current_note(self):
        if not self._current_note_id:
            return
        self._flush_note_edit()
        note = self._ensure_note_store().get(self._current_note_id)
        if note is not None:
            text = notes.format_note_text(note)
            if text:
                self.note_speak_requested.emit(text)

    def _reprocess_current_note(self):
        if not self._current_note_id:
            return
        self._flush_note_edit()
        self.note_reprocess_requested.emit(self._current_note_id)

    def _export_current_note_md(self):
        if not self._current_note_id:
            return
        self._flush_note_edit()
        note = self._ensure_note_store().get(self._current_note_id)
        if note is None:
            return
        safe_name = "".join(c if c.isalnum() or c in " -_" else "_" for c in note["title"]).strip() or "note"
        path, _ = QFileDialog.getSaveFileName(
            self, t("Export .md"), f"{safe_name}.md", "Markdown (*.md)")
        if not path:
            return
        try:
            Path(path).write_text(notes.format_note_markdown(note), encoding="utf-8")
            self.note_status_label.setText(t("Saved: {path}", path=path))
        except OSError as exc:
            warn_box(self, t("Error"), str(exc))

    def _backup_notes_json(self):
        stamp = datetime.now().date().isoformat()
        path, _ = QFileDialog.getSaveFileName(
            self, t("Backup notes (JSON)"), f"wordarc-notes-backup-{stamp}.json",
            "JSON (*.json)")
        if not path:
            return
        try:
            count = self._ensure_note_store().export_json(path)
            self.note_status_label.setText(t("Backed up {count} notes.", count=count))
        except OSError as exc:
            warn_box(self, t("Error"), str(exc))

    def _export_all_notes_md(self):
        stamp = datetime.now().date().isoformat()
        path, _ = QFileDialog.getSaveFileName(
            self, t("Export all (Markdown)"), f"wordarc-notes-{stamp}.md",
            "Markdown (*.md)")
        if not path:
            return
        try:
            count = self._ensure_note_store().export_markdown(path)
            self.note_status_label.setText(t("Exported {count} notes.", count=count))
        except OSError as exc:
            warn_box(self, t("Error"), str(exc))

    def _restore_notes_json(self):
        path, _ = QFileDialog.getOpenFileName(
            self, t("Restore from backup"), "", "JSON (*.json)")
        if not path:
            return
        try:
            added, updated = self._ensure_note_store().import_json(path)
            self.refresh_notes()
            self.note_status_label.setText(
                t("Restored: {added} added, {updated} updated.",
                  added=added, updated=updated))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            warn_box(self, t("Error"), str(exc))

    def _speak_section_cards(self):
        """The voice output cards: one home for format, speed and shortcuts.

        Moved out of the Application section so the Speak tool owns them;
        the page kept a second copy of format/speed, which is gone.
        """
        reading, body = self._section_card(
            "Reading aloud", "Turkish text-to-speech on the Speak tab.")
        self.tts_status = QLabel("")
        self.tts_status.setWordWrap(True)
        self.tts_status.setObjectName("muted")
        body.addWidget(self._label_row("Model status", self.tts_status))
        self.tts_format = FitsOnScreenCombo()
        for value in ("opus", "mp3", "wav"):
            self.tts_format.addItem(value, value)
        body.addWidget(self._label_row("Default format", self.tts_format))
        self.tts_speed = FitsOnScreenCombo()
        for label, value in (("0.9x", 0.9), ("1x", 1.0), ("1.5x", 1.5), ("2x", 2.0)):
            self.tts_speed.addItem(label, value)
        body.addWidget(self._label_row("Default speed", self.tts_speed))
        self.tts_autoplay = QCheckBox(t("Play automatically when ready"))
        body.addWidget(self.tts_autoplay)
        self.tts_shortcut = self._shortcut_box("Ctrl+Shift+O")
        body.addWidget(self._label_row(
            "Read-selection shortcut", self.tts_shortcut))
        self.tts_stop_shortcut = self._shortcut_box("Ctrl+Shift+X")
        body.addWidget(self._label_row("Stop shortcut", self.tts_stop_shortcut))
        return [reading]

    def _general_cards(self):
        """Application cards, in section order. Built once, placed by the
        settings composer; nothing here depends on page position."""
        cards = []
        startup_box, body = self._section_card(
            "Startup", "What happens when Windows and WordArc start.")
        self.start_with_windows = QCheckBox(
            t("Start WordArc when Windows starts")
        )
        self.start_with_windows.setToolTip(t(
            "Starts WordArc for this Windows user without administrator permission."
        ))
        if cfg.PORTABLE_ROOT is not None:
            self.start_with_windows.setEnabled(False)
        start_row = QHBoxLayout()
        start_row.addWidget(self.start_with_windows)
        start_row.addStretch()
        start_row.addWidget(WaveAccent())
        body.addLayout(start_row)
        self.close_to_tray = QCheckBox(t(
            "Keep running in the system tray when the window is closed"
        ))
        self.close_to_tray.setToolTip(t(
            "When disabled, the title-bar close button, Escape and Alt+F4 quit WordArc."
        ))
        body.addWidget(self.close_to_tray)
        cards.append(startup_box)

        interface, body = self._section_card(
            "Interface", "Language and appearance.")
        self.ui_language = FitsOnScreenCombo()
        for label, code in UI_LANGUAGES:
            self.ui_language.addItem(t(label), code)
        self.ui_language.setToolTip(
            t("Applies as soon as you save: the window is rebuilt in that language.")
        )
        body.addWidget(self._label_row("Interface language", self.ui_language))

        self.corner = FitsOnScreenCombo()
        for value in CORNERS:
            self.corner.addItem(t(value), value)
        body.addWidget(self._label_row("Indicator corner", self.corner))

        self.meter_style = FitsOnScreenCombo()
        for label, value in overlay.meter_styles():
            self.meter_style.addItem(t(label), value)
        self.meter_style.setToolTip(t(
            "How the sound wave is drawn on the recording indicator. "
            "Spectrum and Capsules glow as you speak louder; Wave is a single "
            "flowing line."))
        body.addWidget(self._label_row("Sound wave style", self.meter_style))
        # Every style shown as it actually draws: the names alone ("Wave",
        # "Capsules") cannot say what the difference looks like, and a user
        # who picks blind ends up thinking the setting does nothing.
        self.meter_previews = []
        meter_holders = []
        for label, value in overlay.meter_styles():
            column = QVBoxLayout()
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(3)
            caption = QLabel(t(label))
            caption.setObjectName("muted")
            caption.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            widget = overlay.MeterPreview(value)
            self.meter_previews.append(widget)
            column.addWidget(widget, 0, Qt.AlignmentFlag.AlignHCenter)
            column.addWidget(caption)
            holder = QWidget()
            holder.setLayout(column)
            holder.setFixedWidth(overlay.MeterPreview.WIDTH + 8)
            meter_holders.append(holder)
        previews_row = _FlowRow(meter_holders, spacing=8)
        body.addWidget(previews_row)
        cards.append(interface)

        selection, body = self._section_card(
            "Text selection bar", "Show a small toolbar next to selected text.")
        self.selection_bar_enabled = QCheckBox(t("Show quick actions when I select text"))
        self.selection_bar_enabled.setToolTip(t(
            "Off by default. Applies as soon as you save; no restart needed."))
        body.addWidget(self.selection_bar_enabled)
        preview = QLabel("   ·   ".join((t("Copy"), t("Translate"), t("Explain"),
                                        t("Summarize"), t("Speak"))))
        preview.setWordWrap(True)
        preview.setFrameShape(QFrame.Shape.StyledPanel)
        preview.setMargin(8)
        preview.setToolTip(t("Show a small toolbar next to selected text."))
        body.addWidget(preview)
        cards.append(selection)

        def highlight_preview():
            """Keep the selected format's preview visibly marked."""
            chosen = self.meter_style.currentData()
            for widget in self.meter_previews:
                widget.set_selected(widget.style == chosen)
        self.meter_style.currentIndexChanged.connect(highlight_preview)
        self._highlight_meter_preview = highlight_preview

        updates, body = self._section_card(
            "Updates", "Newer versions of WordArc.")
        self.update_status = QLabel("")
        self.update_status.setWordWrap(True)
        self.update_status.setObjectName("muted")
        body.addWidget(self.update_status)
        self.update_progress = QProgressBar()
        self.update_progress.setRange(0, 100)
        self.update_progress.setVisible(False)
        body.addWidget(self.update_progress)
        update_row = QHBoxLayout()
        self.update_check_button = QPushButton(t("Check for updates"))
        self.update_check_button.clicked.connect(
            self.update_check_requested.emit)
        self.update_install_button = QPushButton(t("Download and install"))
        self.update_install_button.clicked.connect(
            self.update_install_requested.emit)
        self.update_install_button.setVisible(False)
        self.update_cancel_button = QPushButton(t("Cancel"))
        self.update_cancel_button.clicked.connect(
            self.update_cancel_requested.emit)
        self.update_cancel_button.setVisible(False)
        update_row.addWidget(self.update_check_button)
        update_row.addWidget(self.update_install_button)
        update_row.addWidget(self.update_cancel_button)
        update_row.addStretch(1)
        body.addLayout(update_row)
        self.show_update_current()
        cards.append(updates)

        support, body = self._section_card(
            "Support", "When something breaks.")
        diagnostics = QPushButton(t("Open diagnostics folder"))
        diagnostics.clicked.connect(self._open_diagnostics)
        diag_row = QHBoxLayout()
        diag_row.addWidget(diagnostics)
        diag_row.addStretch(1)
        body.addLayout(diag_row)
        cards.append(support)
        return cards

    def _api_keys_card(self):
        """API keys section card: the key list with its own actions."""
        # API keys first, then model selection. Two rows: the list with its two
        # main actions on top, the row actions underneath.
        keys, keys_body = self._section_card(
            "Keys", "Your Gemini API keys, used one after another.")
        key_help = QLabel(t("Stored only in Windows Credential Manager."))
        key_help.setWordWrap(True)
        key_help.setObjectName("muted")
        keys_body.addWidget(key_help)

        stats_row = QHBoxLayout()
        stats_row.setSpacing(8)
        self.gemini_today_value = QLabel("0")
        self.gemini_total_value = QLabel("0")
        for value, caption in ((self.gemini_today_value, t("Used today")),
                               (self.gemini_total_value, t("All time"))):
            frame = QGroupBox()
            frame.setObjectName("statCard")
            frame_layout = QVBoxLayout(frame)
            frame_layout.setSpacing(2)
            frame_layout.setContentsMargins(12, 8, 12, 8)
            value.setObjectName("statValue")
            caption_label = QLabel(caption)
            caption_label.setObjectName("muted")
            frame_layout.addWidget(value)
            frame_layout.addWidget(caption_label)
            stats_row.addWidget(frame)
        keys_body.addLayout(stats_row)

        # Cards replace the old single-column list: one framed card per key
        # with its own actions, plus a strip with today's and all-time use.
        self._gemini_selected = 0
        self._gemini_testing = None
        self._gemini_test_results = {}
        self._gemini_card_buttons = {}
        self.gemini_keys_list = QWidget()
        self.gemini_cards_layout = QVBoxLayout(self.gemini_keys_list)
        self.gemini_cards_layout.setSpacing(8)
        self.gemini_cards_layout.setContentsMargins(0, 0, 0, 0)
        self.gemini_cards_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.gemini_empty_label = QLabel(
            t("Add an API key to use cloud models."))
        self.gemini_empty_label.setObjectName("muted")
        self.gemini_empty_label.setWordWrap(True)
        self.gemini_cards_layout.addWidget(self.gemini_empty_label)
        keys_body.addWidget(self.gemini_keys_list)

        self.gemini_add_button = QPushButton(t("Add API"))
        self.gemini_add_button.setObjectName("accentButton")
        self.gemini_add_button.clicked.connect(self._add_gemini_key)
        self._gemini_add_row = QWidget()
        top_row = QHBoxLayout(self._gemini_add_row)
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.addWidget(self.gemini_add_button)
        top_row.addStretch(1)
        keys_body.addWidget(self._gemini_add_row)

        self._gemini_editor_index = None
        self.gemini_editor_panel = self._build_gemini_editor()
        self.gemini_editor_panel.hide()
        keys_body.addWidget(self.gemini_editor_panel)

        self.gemini_test_label = QLabel("")
        self.gemini_test_label.setObjectName("muted")
        self.gemini_test_label.setWordWrap(True)
        keys_body.addWidget(self.gemini_test_label)
        self._editor(self.gemini_keys_list, 120)
        return keys

    def _build_gemini_editor(self):
        """Inline add/edit form inside the Keys card (replaces tiny QDialog)."""
        panel = QFrame()
        panel.setObjectName("keyEditorPanel")
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)
        self.gemini_editor_title = QLabel(t("New API key"))
        self.gemini_editor_title.setObjectName("keyEditorTitle")
        close_btn = QPushButton("×")
        close_btn.setObjectName("drawerCloseButton")
        close_btn.setFixedSize(28, 28)
        close_btn.setToolTip(t("Close"))
        close_btn.clicked.connect(self._close_gemini_editor)
        head.addWidget(self.gemini_editor_title, 1)
        head.addWidget(close_btn)
        outer.addLayout(head)

        key_field_col = QVBoxLayout()
        key_field_col.setContentsMargins(0, 0, 0, 0)
        key_field_col.setSpacing(6)
        key_lbl = QLabel(t("Gemini API key"))
        key_lbl.setMinimumWidth(0)
        key_field_col.addWidget(key_lbl)

        key_wrap = QHBoxLayout()
        key_wrap.setContentsMargins(0, 0, 0, 0)
        key_wrap.setSpacing(8)
        self.gemini_key_input = QLineEdit()
        self.gemini_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.gemini_key_input.setMinimumWidth(0)
        self.gemini_key_input.setFixedHeight(38)
        self.gemini_key_input.setPlaceholderText("AIza...")
        self.gemini_key_input.returnPressed.connect(self._commit_gemini_editor)
        self.gemini_key_input.textChanged.connect(self._clear_gemini_editor_error)
        self.gemini_key_toggle = QPushButton(t("Show"))
        self.gemini_key_toggle.setCheckable(True)
        self.gemini_key_toggle.setFixedHeight(38)
        self.gemini_key_toggle.toggled.connect(self._toggle_gemini_key_echo)
        key_wrap.addWidget(self.gemini_key_input, 1, Qt.AlignmentFlag.AlignVCenter)
        key_wrap.addWidget(self.gemini_key_toggle, 0, Qt.AlignmentFlag.AlignVCenter)
        key_field_col.addLayout(key_wrap)

        key_hint = QLabel(t(
            "Maximum 5 API keys; switches to the next one when quota runs out."))
        key_hint.setObjectName("muted")
        key_hint.setWordWrap(True)
        key_hint.setMinimumWidth(0)
        key_field_col.addWidget(key_hint)
        outer.addLayout(key_field_col)

        label_field_col = QVBoxLayout()
        label_field_col.setContentsMargins(0, 0, 0, 0)
        label_field_col.setSpacing(6)
        label_lbl = QLabel(t("API label (optional)"))
        label_lbl.setMinimumWidth(0)
        label_field_col.addWidget(label_lbl)

        self.gemini_label_input = QLineEdit()
        self.gemini_label_input.setMinimumWidth(0)
        self.gemini_label_input.setFixedHeight(38)
        self.gemini_label_input.setPlaceholderText(t("e.g. Office, Backup 1"))
        self.gemini_label_input.returnPressed.connect(self._commit_gemini_editor)
        label_field_col.addWidget(self.gemini_label_input)

        self.gemini_label_hint = QLabel("")
        self.gemini_label_hint.setObjectName("muted")
        self.gemini_label_hint.setWordWrap(True)
        self.gemini_label_hint.setMinimumWidth(0)
        label_field_col.addWidget(self.gemini_label_hint)
        outer.addLayout(label_field_col)

        # Keep vertical margins generous on wrapped hints.
        key_hint.setContentsMargins(0, 1, 0, 2)
        self.gemini_label_hint.setContentsMargins(0, 1, 0, 2)

        self.gemini_editor_error = QLabel("")
        self.gemini_editor_error.setWordWrap(True)
        self.gemini_editor_error.setStyleSheet(
            f"color: {theme.palette().danger}; font-weight: 600;")
        self.gemini_editor_error.hide()
        outer.addWidget(self.gemini_editor_error)

        rule = QFrame()
        rule.setObjectName("keyEditorRule")
        rule.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(rule)

        foot = QHBoxLayout()
        foot.setContentsMargins(0, 2, 0, 0)
        foot.setSpacing(8)
        foot.addStretch(1)
        self.gemini_editor_cancel = QPushButton(t("Cancel"))
        self.gemini_editor_cancel.clicked.connect(self._close_gemini_editor)
        self.gemini_editor_submit = QPushButton(t("Add"))
        self.gemini_editor_submit.setObjectName("primaryButton")
        self.gemini_editor_submit.clicked.connect(self._commit_gemini_editor)
        foot.addWidget(self.gemini_editor_cancel, 0, Qt.AlignmentFlag.AlignVCenter)
        foot.addWidget(self.gemini_editor_submit, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(foot)
        return panel

    def _speech_card(self):
        """Speech-to-text card plus its download panel (separate tab)."""
        stt, stt_body = self._section_card(
            "Speech to text", "The model that turns speech into text.")

        self.transcribe_engine = FitsOnScreenCombo()
        for label, value in localspeech.ENGINES:
            self.transcribe_engine.addItem(t(label), value)
        self.transcribe_engine.setToolTip(t(
            "Local transcribes on this computer and sends no audio anywhere. "
            "Batch Transcription and Instant Transcription use Gemini and need "
            "an API key: Batch Transcription types up a recording after it "
            "ends, Instant Transcription streams your speech as you speak "
            "and shows the words while you are still talking."))
        self.local_stt_model = FitsOnScreenCombo()
        self.local_stt_model.setProperty("searchable", True)
        for name in localspeech.model_names():
            label, note = localspeech.model_label(name)
            # The model name is the same in both languages; the note beside it
            # is what the user is choosing between, so that one is translated.
            self.local_stt_model.addItem(f"{label} — {t(note)}", name)
        self.local_stt_model.setToolTip(t(
            "Whisper large-v3-turbo is the default multilingual model for hardest audio. "
            "TinyASR is built in, works offline on CPU, and supports Turkish only."))
        self.local_stt_device = FitsOnScreenCombo()
        for label, value in localspeech.DEVICE_CHOICES:
            self.local_stt_device.addItem(t(label), value)
        self.local_stt_device.setToolTip(t(
            "Automatic uses NVIDIA CUDA, then AMD Vulkan, then CPU. "
            "AMD Vulkan needs a separate model download. An explicit GPU "
            "choice asks before switching to CPU after a failure."))
        self.local_stt_device.currentIndexChanged.connect(
            self._refresh_local_controls)
        self.local_download_button = QPushButton(t("Download"))
        self.local_download_button.clicked.connect(self._download_local_model)
        self.local_remove_button = QPushButton(t("Remove"))
        self.local_remove_button.clicked.connect(self._remove_local_model)
        self.transcribe_model = FitsOnScreenCombo()
        self.transcribe_model.setEditable(True)
        self.transcribe_model.addItems(TRANSCRIBE_MODELS)
        self.refresh_transcribe_models = QPushButton(t("Fetch model list"))
        self.refresh_transcribe_models.clicked.connect(self._load_transcribe_models)

        stt_body.addWidget(self._label_row(
            "Where it runs", self.transcribe_engine))
        # Both model rows go away in the other mode, not just their buttons: a
        # model box the chosen engine ignores is a control that does nothing.
        self.local_row = self._label_row(
            "Local model", self._row(self.local_stt_model,
                                     self.local_download_button,
                                     self.local_remove_button))
        stt_body.addWidget(self.local_row)
        scan = QPushButton(t("Find engines and models…"))
        scan.clicked.connect(self._scan_vulkan_engine)
        choose = QPushButton(t("Select engine…"))
        choose.clicked.connect(self._select_vulkan_engine)
        self.device_row = self._label_row("Device", self._row(self.local_stt_device, scan, choose))
        stt_body.addWidget(self.device_row)
        self.local_device_note = _WrappedLabel()
        self.local_device_note.setObjectName("muted")
        self.local_device_note.setWordWrap(True)
        stt_body.addWidget(self.local_device_note)
        self.local_status = _WrappedLabel()
        self.local_status.setObjectName("muted")
        self.local_status.setWordWrap(True)
        stt_body.addWidget(self.local_status)
        self.local_language_note = _WrappedLabel()
        self.local_language_note.setObjectName("sharedAiNote")
        self.local_language_note.setWordWrap(True)
        self.local_language_note.hide()
        stt_body.addWidget(self.local_language_note)
        self.local_privacy_note = _WrappedLabel()
        self.local_privacy_note.setObjectName("muted")
        self.local_privacy_note.setWordWrap(True)
        stt_body.addWidget(self.local_privacy_note)
        self.download_panel = QWidget()
        self.download_panel.setObjectName("sharedAiNote")
        download_layout = QVBoxLayout(self.download_panel)
        self.download_title = QLabel()
        self.download_title.setWordWrap(True)
        self.download_bar = QProgressBar()
        self.download_bar.setTextVisible(True)
        self.download_details = QLabel()
        self.download_details.setObjectName("muted")
        self.download_details.setWordWrap(True)
        self.download_file = QLabel()
        self.download_file.setObjectName("muted")
        self.download_file.setWordWrap(True)
        self.download_cancel = QPushButton(t("Stop"))
        self.download_cancel.clicked.connect(self._download_stop.set)
        for widget in (self.download_title, self.download_bar, self.download_details,
                       self.download_file, self.download_cancel):
            download_layout.addWidget(widget)
        self.download_panel.hide()
        stt_body.addWidget(self.download_panel)
        self.cloud_row = self._label_row(
            "Cloud model", self._stacked_model_row(
                self.transcribe_model, self.refresh_transcribe_models))
        stt_body.addWidget(self.cloud_row)
        self.live_stt_model = FitsOnScreenCombo()
        for label, value in livespeech.LIVE_MODELS:
            self.live_stt_model.addItem(label, value)
            self.live_stt_model.setItemData(
                self.live_stt_model.count() - 1, value, Qt.ItemDataRole.ToolTipRole)
        self.live_stt_model.setToolTip(t(
            "Default is Gemini Transcribe Live 1. Switch to Gemini 3.5 Transcribe Live "
            "if Live 1 disconnects with high-demand errors."))
        self.live_model_row = self._label_row(
            "Live model", self.live_stt_model)
        stt_body.addWidget(self.live_model_row)
        self.live_transcription_mode = FitsOnScreenCombo()
        self.live_transcription_mode.addItem(t("Smart"), "smart")
        self.live_transcription_mode.addItem(t("Verbatim"), "verbatim")
        self.live_transcription_mode.setToolTip(t(
            "Smart removes filler words while you speak. Verbatim keeps "
            "every word, including fillers."))
        self.live_row = self._label_row(
            "Live transcript mode", self.live_transcription_mode)
        stt_body.addWidget(self.live_row)
        self.live_model_note = QLabel("")
        self.live_model_note.setObjectName("muted")
        self.live_model_note.setWordWrap(True)
        self.live_model_note.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        stt_body.addWidget(self.live_model_note)
        self.live_model_note.setText(t(
            "If the default live model drops with high-demand errors, switch to "
            "Gemini 3.5 Transcribe Live above. The model under Transcript cleanup "
            "tidies the text afterwards."))
        # QLabel inside _section_card can underestimate wrapped height under QTabWidget
        # on the first layout pass; reserve enough height for all languages.
        self.live_model_note.setMinimumHeight(112)
        self.transcribe_status = QLabel("")
        self.transcribe_status.setObjectName("muted")
        self.transcribe_status.setWordWrap(True)
        stt_body.addWidget(self.transcribe_status)
        self._refresh_local_controls()
        return stt, self.download_panel

    def _cleanup_master_card(self):
        """Transcript cleanup options without the long instruction editor."""
        orr, orr_body = self._section_card(
            "Transcript cleanup", "The model that tidies transcripts.")
        self.cleanup_all = QCheckBox(t("Clean all transcripts with a model"))
        self.cleanup_all.setToolTip(t(
            "Master switch for dictation, meeting and audio file cleanup. "
            "Each tab can still be changed on its own afterwards."))
        self.cleanup_all.toggled.connect(self._toggle_all_cleanup)
        orr_body.addWidget(self.cleanup_all)
        self.cleanup_scope = QLabel()
        self.cleanup_scope.setWordWrap(True)
        self.cleanup_scope.setTextFormat(Qt.TextFormat.RichText)
        self.cleanup_scope.setObjectName("muted")
        orr_body.addWidget(self.cleanup_scope)
        self.cleanup_model = FitsOnScreenCombo()
        self.cleanup_model.setEditable(True)
        self.cleanup_model.addItems(CLEANUP_MODELS)
        self.refresh_models = QPushButton(t("Fetch model list"))
        self.refresh_models.clicked.connect(self._load_models)
        orr_body.addWidget(self._label_row(
            "Model", self._stacked_model_row(
                self.cleanup_model, self.refresh_models)))

        self.cleanup_reasoning = FitsOnScreenCombo()
        for label, value in REASONING_LEVELS:
            self.cleanup_reasoning.addItem(t(label), value)
        self.cleanup_reasoning.setToolTip(
            t("How long a thinking model may reason before it answers. Cleanup is "
              "a light job, so more thinking mostly costs time and tokens. Models "
              "that cannot think ignore this.")
        )
        orr_body.addWidget(self._label_row("Thinking", self.cleanup_reasoning))

        self.models_label = QLabel("")
        self.models_label.setObjectName("muted")
        self.models_label.setWordWrap(True)
        orr_body.addWidget(self.models_label)
        self.cleanup_prompt = QPlainTextEdit()
        self.cleanup_prompt.setMinimumHeight(180)
        self.cleanup_prompt.hide()
        return orr

    def _cleanup_rules_card(self):
        """The long cleanup instruction with its own editor page."""
        reset_cleanup = QPushButton(t("Reset to default"))
        reset_cleanup.clicked.connect(
            lambda: self.cleanup_prompt.setPlainText(cfg.default_cleanup_prompt())
        )
        holder = QWidget()
        reset_row = QHBoxLayout(holder)
        reset_row.addStretch(1)
        reset_row.addWidget(reset_cleanup)
        self.cleanup_prompt.show()
        return self._card("Cleanup rules", [
            self._editor(self.cleanup_prompt, 180), holder,
        ])

    def _file_rules_card(self):
        """Audio file cleanup instruction (subtitle-oriented, separate rules)."""
        self.file_cleanup_prompt = QPlainTextEdit()
        self.file_cleanup_prompt.setMinimumHeight(140)
        self.file_cleanup_prompt.setMaximumHeight(220)
        reset_file_prompt = QPushButton(t("Reset to default"))
        reset_file_prompt.clicked.connect(
            lambda: self.file_cleanup_prompt.setPlainText(cfg.default_file_cleanup_prompt())
        )
        holder = QWidget()
        reset_row = QHBoxLayout(holder)
        reset_row.addStretch(1)
        reset_row.addWidget(reset_file_prompt)
        return self._card("Audio file cleanup", [
            self._label_row(
                "Audio file cleanup instruction", self.file_cleanup_prompt),
            holder,
        ])

    def _glossary_card(self):
        """Names-and-terms glossary card."""
        glossary, glossary_body = self._section_card(
            "Names and terms", "Words the models should spell right.")
        glossary_hint = QLabel(t(
            "Names and terms you say often (optional). They go to the transcription "
            "model as a hint, and to the cleanup model as a glossary, so it can repair "
            "the ones that still come out wrong."
        ))
        glossary_hint.setObjectName("muted")
        glossary_hint.setWordWrap(True)
        glossary_body.addWidget(glossary_hint)
        self.transcribe_prompt = QPlainTextEdit()
        self.transcribe_prompt.setMaximumHeight(100)
        glossary_body.addWidget(self.transcribe_prompt)
        self._editor(self.transcribe_prompt, 140)
        return glossary

    def _meeting_tab(self):
        """Meeting workspace: sources on the left, minutes on the right."""
        sound, body = self._section_card(
            "Sound", "Your microphone plus whatever comes out of your speakers.")
        self.meeting_mic = FitsOnScreenCombo()
        self.meeting_mic.setProperty("searchable", True)
        meeting_mic_reload = QPushButton(t("Reload"))
        meeting_mic_reload.clicked.connect(self._refresh_audio_devices)
        body.addWidget(self._label_row(
            "Microphone", self._row(self.meeting_mic, meeting_mic_reload)))

        self.meeting_system = FitsOnScreenCombo()
        self.meeting_system.setProperty("searchable", True)
        self.meeting_system.addItem(t("Current output"), "")
        for name, desc in audio.list_monitors():
            self.meeting_system.addItem(desc, name)
        body.addWidget(self._label_row("Meeting audio source", self.meeting_system))

        note = QLabel(t(
            "Wear headphones if you can. Through speakers your microphone hears "
            "the other side as well, and although a line that lands on both "
            "channels at once is dropped again, the repair is never as clean as "
            "not needing it."
        ))
        note.setObjectName("muted")
        note.setWordWrap(True)
        sound.setToolTip(note.text())
        note.hide()
        body.addWidget(note)

        people, body = self._section_card(
            "Who is talking", "Labels for the two sides of the conversation.")
        self.meeting_self_name = QLineEdit()
        self.meeting_self_name.setPlaceholderText(t("Me"))
        body.addWidget(self._label_row("You", self.meeting_self_name))
        self.meeting_other_name = QLineEdit()
        self.meeting_other_name.setPlaceholderText(t("Other side"))
        body.addWidget(self._label_row("The other end", self.meeting_other_name))
        self.meeting_participants = QPlainTextEdit()
        self.meeting_participants.setMaximumHeight(70)
        self.meeting_participants.setPlaceholderText(t("One name per line"))
        body.addWidget(self._label_row("Expected", self.meeting_participants))
        self._editor(self.meeting_participants, 60)
        people_note = QLabel(t(
            "Everyone on the far end shares one label: they reach you as a single "
            "mixed signal. The names go to the transcription model so they come "
            "out spelled right, and to the minutes, which may use one for a line "
            "only when the conversation itself makes clear who was speaking."
        ))
        people_note.setObjectName("muted")
        people_note.setWordWrap(True)
        body.addWidget(people_note)

        left = self._column([self._record_controls("meeting"), sound])
        right = self._column([
            people, self._minutes_box(),
        ])
        # The cards below were built straight into this page; grouping them
        # into columns only reparents them, nothing is torn down.
        return Workspace(left, right)

    def _meeting_section_cards(self):
        """Rarely-touched meeting cards: limits, models and the instruction.

        Built here, placed in the Meeting settings section; the tool page
        keeps only action, status, sources, names and minutes.
        """
        recording, body = self._section_card(
            "Recording", "How long a meeting may run, and what is kept.")
        self.meeting_max_minutes = QSpinBox()
        self.meeting_max_minutes.setRange(5, 600)
        self.meeting_max_minutes.setSuffix(t(" min"))
        body.addWidget(self._label_row("Longest meeting", self.meeting_max_minutes))
        self.meeting_keep_audio = QCheckBox(
            t("Keep the recording after the minutes are written")
        )
        self.meeting_keep_audio.setToolTip(t(
            "Every stopped recording is kept, so a meeting can be retried "
            "with another engine from the Meeting tab. Only Cancel or Delete "
            "removes it."
        ))
        body.addWidget(self.meeting_keep_audio)
        privacy = QLabel(t(
            "Meeting minutes and transcripts are stored as readable text files "
            "under %LOCALAPPDATA%\\WordArc\\meetings."))
        privacy.setObjectName("muted")
        privacy.setWordWrap(True)
        body.addWidget(privacy)
        self.meeting_shortcut = self._shortcut_box(t("none"))
        body.addWidget(self._label_row("Shortcut", self.meeting_shortcut))
        self.meeting_shortcut_status = QLabel("")
        self.meeting_shortcut_status.setObjectName("muted")
        self.meeting_shortcut_status.setWordWrap(True)
        body.addWidget(self.meeting_shortcut_status)

        models, body = self._section_card(
            "Minutes", "The model that turns the transcript into minutes.")
        self.meeting_model = FitsOnScreenCombo()
        self.meeting_model.setEditable(True)
        self.meeting_model.addItems(MEETING_MODELS)
        body.addWidget(self._label_row("Model", self.meeting_model))
        self.meeting_stt_engine = FitsOnScreenCombo()
        self.meeting_stt_engine.addItem(t("Same as dictation"), "")
        for label, value in localspeech.ENGINES:
            self.meeting_stt_engine.addItem(t(label), value)
        self.meeting_stt_engine.setToolTip(t(
            "Which engine turns the recording into text. This is not the "
            "minutes model above it. Same as dictation follows the dictation "
            "choice; a dictation Live choice falls back to Batch and says so. "
            "Local never uploads the audio: a local failure is reported, "
            "the cloud is not used instead."))
        body.addWidget(self._label_row("Transcription", self.meeting_stt_engine))
        self.meeting_reasoning = FitsOnScreenCombo()
        for label, value in REASONING_LEVELS:
            self.meeting_reasoning.addItem(t(label), value)
        self.meeting_reasoning.setToolTip(t(
            "Unlike cleanup, this one is worth some thinking: it has to hold a "
            "whole meeting in its head and work out what was actually decided."
        ))
        body.addWidget(self._label_row("Thinking", self.meeting_reasoning))
        self.meeting_language = FitsOnScreenCombo()
        self.meeting_language.addItem(t("Same as dictation"), "")
        for label, code in LANGUAGES:
            self.meeting_language.addItem(t(label), code)
        body.addWidget(self._label_row("Speech language", self.meeting_language))
        self.meeting_cleanup = QCheckBox(t("Clean the transcript up first"))
        self.meeting_cleanup.setToolTip(t(
            "Runs the cleanup model over the transcript before the minutes are "
            "written, keeping the timestamps and the speaker labels."
        ))
        body.addWidget(self.meeting_cleanup)
        body.addWidget(self._shared_ai_note())

        prompt_card, prompt_body = self._section_card(
            "Minutes instruction", "System instruction given to the minutes model.")
        self.meeting_prompt = QPlainTextEdit()
        self.meeting_prompt.setMinimumHeight(200)
        self._editor(self.meeting_prompt, 180)
        prompt_body.addWidget(self.meeting_prompt)
        reset = QPushButton(t("Reset to default"))
        reset.clicked.connect(
            lambda: self.meeting_prompt.setPlainText(cfg.default_meeting_prompt())
        )
        reset_row = QHBoxLayout()
        reset_row.addStretch(1)
        reset_row.addWidget(reset)
        prompt_body.addLayout(reset_row)
        return [recording, models, prompt_card]

    def _cuda_changed(self):
        self._local_snapshots.clear()
        if hasattr(self, 'local_stt_device'):
            self.local_stt_device.setCurrentIndex(self.local_stt_device.findData('cpu'))

    # Global shortcuts page rows: (group, field attribute, icon page, title,
    # description, tool page that owns the field, empty-box placeholder).
    SHORTCUT_ROWS = (
        ("Writing & Voice", "shortcut", "dictation", "Dictation",
         "Turns speech into text and pastes it at the cursor.",
         "dictation", "Ctrl+Space"),
        ("Writing & Voice", "note_shortcut", "notes", "Quick note",
         "Starts or stops a voice note recording.",
         "notes", ""),
        ("Writing & Voice", "meeting_shortcut", "meeting", "Meeting",
         "Starts or stops a meeting recording.", "meeting", ""),
        ("Writing & Voice", "tts_shortcut", "speak", "Read selected text",
         "Reads the selected text aloud.", "speak", ""),
        ("Writing & Voice", "tts_stop_shortcut", "speak", "Stop reading",
         "Stops reading aloud.", "speak", ""),
        ("Record & Screen", "screenshot_shortcut", "screenshot",
         "Select and capture an area",
         "Freezes the screen so you can select and annotate an area.",
         "screenshot", ""),
        ("Record & Screen", "all_screens_shortcut", "screenshot",
         "Save all screens instantly",
         "Saves every monitor at once into the screenshot folder and "
         "copies it to the clipboard.", "screenshot", ""),
        ("Record & Screen", "audio_record_shortcut", "audio_record",
         "Audio recording", "Starts or stops an audio recording.",
         "audio_record", ""),
        ("Record & Screen", "screen_record_shortcut", "screen_record",
         "Screen recording", "Starts or stops a screen recording.",
         "screen_record", ""),
    )

    def _shortcuts_overview_card(self):
        """Every global shortcut, editable in place.

        Each box here mirrors the box on the tool's own page or drawer: a
        key pressed in either one shows up in the other at once, and Save
        writes the one shared value. The link only opens the tool for its
        other options.
        """
        card, body = self._section_card(
            "Global shortcuts",
            "All active keyboard shortcuts across WordArc tools.",
        )
        intro = QLabel(t(
            "A shortcut changed here is the same one as in the tool's own "
            "settings; both update together."))
        intro.setObjectName("muted")
        intro.setWordWrap(True)
        body.addWidget(intro)
        self._shortcut_mirrors = []
        icon_color = theme.palette().violet
        group = None
        rows = self.SHORTCUT_ROWS
        for index, (group_key, attr, icon_page, title, description,
                    tool_page, placeholder) in enumerate(rows):
            partner = getattr(self, attr, None)
            if partner is None:
                continue
            if group_key != group:
                group = group_key
                heading = QLabel(t(group_key).upper())
                heading.setObjectName("shortcutGroup")
                body.addWidget(heading)
            last = index + 1 == len(rows) or rows[index + 1][0] != group_key
            label = QWidget()
            line = QHBoxLayout(label)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(12)
            icon = QLabel()
            icon.setObjectName("shortcutIcon")
            icon.setFixedSize(32, 32)
            icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
            icon.setPixmap(_nav_icon(icon_page, icon_color).pixmap(18, 18))
            line.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
            text = QVBoxLayout()
            text.setContentsMargins(0, 0, 0, 0)
            text.setSpacing(1)
            name = QLabel(t(title))
            name.setObjectName("shortcutName")
            name.setWordWrap(True)
            detail = QLabel(t(description))
            detail.setObjectName("muted")
            detail.setWordWrap(True)
            text.addWidget(name)
            text.addWidget(detail)
            line.addLayout(text, 1)
            mirror = self._shortcut_box(placeholder or t("Not set"))
            mirror.setToolTip(t(
                "Click and press the keys. Esc cancels, Delete clears."))
            mirror.setAccessibleName(t(title))
            mirror.setCurrentText(partner.currentText())
            mirror.edited.connect(
                lambda text_, other=partner: other.setCurrentText(text_))
            partner.edited.connect(
                lambda text_, other=mirror: other.setCurrentText(text_))
            clear = QPushButton("×")
            clear.setObjectName("shortcutClear")
            clear.setFixedSize(32, 32)
            clear.setToolTip(t("Clear shortcut"))
            clear.setAccessibleName(t("Clear shortcut"))
            clear.clicked.connect(
                lambda _=False, box=mirror: box.assign(""))
            link = QPushButton(t("Tool settings") + "  ›")
            link.setObjectName("linkButton")
            link.setCursor(Qt.CursorShape.PointingHandCursor)
            link.setFixedHeight(32)
            link.ensurePolished()
            # No fixed minimum: the row must be able to shrink this button
            # below its full caption at the narrowest window sizes instead
            # of overflowing the row (the caption elides via the button's
            # own text handling at the allocated width).
            link.setMinimumWidth(0)
            link.clicked.connect(
                lambda _=False, p=tool_page: self.open_tool_drawer(p, True))
            row = _ShortcutRow(label, mirror, clear, link)
            row.setProperty("last", last)
            body.addWidget(row)
            self._shortcut_mirrors.append((mirror, partner))
        foot = QLabel(t(
            "Click a box and press the keys. Esc cancels, Delete clears. "
            "Save applies the change."))
        foot.setObjectName("muted")
        foot.setWordWrap(True)
        body.addWidget(foot)
        return card

    def _settings_page(self):
        """Settings page: 5 shared sections (tool settings live in drawers)."""
        keys = self._api_keys_card()
        stt, download_panel = self._speech_card()
        orr = self._cleanup_master_card()
        rules = self._cleanup_rules_card()
        glossary = self._glossary_card()
        shortcuts_card = self._shortcuts_overview_card()
        general = self._general_cards()

        self.model_setup = self._book([
            ("Model", [stt]), ("Download", [download_panel]),
        ])
        self.model_setup.tabBar().setAutoHide(True)
        self.model_setup.setTabVisible(1, False)

        bodies = {
            "audio_models": [Workspace(self.model_setup,
                                       self._column([orr]))],
            "text_rules": [Workspace(self._column([rules]),
                                     self._column([glossary]))],
            "api_keys": [keys],
            "shortcuts": [shortcuts_card],
            "application": general,
        }
        self.settings_section_list = _FitHeightList()
        self.settings_section_list.setObjectName("settingsSectionList")
        self.settings_sections = _CurrentPageStack()
        self._section_index = {}
        for section_id, title in self.SETTINGS_SECTIONS:
            entry = QListWidgetItem(t(title))
            entry.setData(Qt.ItemDataRole.UserRole, section_id)
            entry.setToolTip(t(title))
            self.settings_section_list.addItem(entry)
            column = self._column(bodies[section_id])
            # The stack follows the visible section's own height, so a
            # tall section scrolls without stretching the short ones.
            self._section_index[section_id] = self.settings_sections.addWidget(column)
        self.settings_section_list.setCurrentRow(0)
        self.settings_section_list.currentItemChanged.connect(
            self._on_section_changed)
        self.settings_section_list.setMaximumWidth(190)
        # The layout squeezes a rail with no minimum, and a resize to the
        # same size fires no event: pin the measured width at build.
        section_width = self._rail_width(self.settings_section_list)
        self.settings_section_list.setMinimumWidth(section_width)
        self.settings_section_list.setMaximumWidth(
            max(190, section_width))
        # Narrow windows give the section rail no room: a compact picker
        # takes its place and the sections use the full content width.
        self.settings_section_combo = FitsOnScreenCombo()
        for section_id, title in self.SETTINGS_SECTIONS:
            self.settings_section_combo.addItem(t(title), section_id)
        self.settings_section_combo.hide()
        self.settings_section_combo.currentIndexChanged.connect(
            self._on_section_picked)
        page = QWidget()
        self._settings_layout = QVBoxLayout(page)
        self._settings_layout.setContentsMargins(0, 0, 0, 0)
        self._settings_layout.setSpacing(12)
        self._settings_layout.addWidget(self.settings_section_combo)
        self._settings_body = QHBoxLayout()
        self._settings_body.setContentsMargins(0, 0, 0, 0)
        self._settings_body.setSpacing(12)
        self._settings_body.addWidget(self.settings_section_list, 0,
                                      Qt.AlignmentFlag.AlignTop)
        self._settings_body.addWidget(self.settings_sections, 1)
        self._settings_layout.addLayout(self._settings_body, 1)
        save_row = QHBoxLayout()
        save_row.setContentsMargins(0, 6, 0, 0)
        save_row.addStretch(1)
        settings_save = QPushButton(t("Save"))
        settings_save.setObjectName("saveButton")
        settings_save.clicked.connect(self._save)
        self._settings_save_button = settings_save
        save_row.addWidget(settings_save)
        self._settings_layout.addLayout(save_row)
        return page

    def _on_section_picked(self, index):
        if index < 0:
            return
        self.select_section(self.settings_section_combo.itemData(index))

    def _on_section_changed(self, current, _previous):
        if current is None:
            return
        section_id = current.data(Qt.ItemDataRole.UserRole)
        index = self._section_index.get(section_id)
        if index is None:
            return
        self.settings_sections.setCurrentIndex(index)
        # A shorter section must also shrink the scroller's page: the layout
        # only ever grows it on its own, which left empty space to scroll.
        scroller = getattr(self, "_settings_scroller", None)
        if scroller is not None:
            QCoreApplication.postEvent(scroller, QEvent(QEvent.Type.LayoutRequest))
        self._fit_on_screen()

    def _minutes_box(self):
        box = QGroupBox(t("Minutes"))
        box.setSizePolicy(QSizePolicy.Policy.Preferred,
                          QSizePolicy.Policy.Expanding)
        layout = QVBoxLayout(box)

        self.minutes_list = EmptyListWidget(t("No meetings yet."))
        self.minutes_list.setWordWrap(True)
        self.minutes_list.setMinimumHeight(70)
        self.minutes_list.setMaximumHeight(110)
        self.minutes_list.currentItemChanged.connect(self._show_minutes)
        self.minutes_list.itemDoubleClicked.connect(self._open_meeting_doc)
        layout.addWidget(self.minutes_list)

        self.minutes_status = QLabel("")
        self.minutes_status.setWordWrap(True)
        layout.addWidget(self.minutes_status)

        self.minutes_view = QPlainTextEdit()
        self.minutes_view.setReadOnly(True)
        self._editor(self.minutes_view, 100)
        self.minutes_view.setMinimumHeight(200)
        self.minutes_view.setPlaceholderText(t("Pick a meeting to read it."))
        layout.addWidget(self.minutes_view)

        copy = QPushButton(t("Copy"))
        copy.clicked.connect(
            lambda: QGuiApplication.clipboard().setText(self.minutes_view.toPlainText())
        )
        self.minutes_retry = QPushButton(t("Write it up"))
        self.minutes_retry.clicked.connect(self._retry_minutes)
        self.minutes_retry.setEnabled(False)
        folder = QPushButton(t("Open the folder"))
        folder.clicked.connect(
            lambda: QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(cfg.MEETINGS_DIR))
            )
        )
        open_rec = QPushButton(t("Open recording"))
        open_rec.setToolTip(t(
            "Play the selected meeting's WAV file with the default app."))
        open_rec.clicked.connect(self._open_meeting_recording)
        delete = QPushButton(t("Delete selected"))
        delete.setObjectName("dangerButton")
        delete.clicked.connect(self._delete_minutes)
        reload_ = QPushButton(t("Reload"))
        reload_.clicked.connect(self._load_minutes)
        row = QHBoxLayout()
        row.addWidget(copy)
        row.addWidget(self.minutes_retry)
        row.addStretch(1)
        layout.addLayout(row)
        more = self._button_grid(folder, open_rec, delete, reload_)
        layout.addWidget(more)
        return box

    def _file_tab(self):
        """Audio file workspace: pick a file on the left, read on the right."""

        file_card, body = self._section_card(
            "Audio file", "Pick an audio or video file to transcribe.")
        file_card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        body.setAlignment(Qt.AlignmentFlag(0))
        self.file_drop = AudioDropArea()
        self.file_drop.dropped.connect(self._select_file)
        body.addWidget(self.file_drop, 1)
        content = QVBoxLayout(self.file_drop)
        content.setContentsMargins(16, 18, 16, 18)
        content.setSpacing(12)
        content.addStretch()
        content.addWidget(WaveAccent())
        hint = QLabel(t("Drop an audio or video file here"))
        hint.setWordWrap(True)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        content.addWidget(hint)
        pick = QPushButton(t("Choose file…"))
        pick.clicked.connect(self._choose_file)
        content.addWidget(pick, 0, Qt.AlignmentFlag.AlignHCenter)
        self.file_label = QLabel(t("No file selected"))
        self.file_label.setTextFormat(Qt.TextFormat.PlainText)
        self.file_label.setObjectName("muted")
        self.file_label.setWordWrap(True)
        self.file_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.file_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        content.addWidget(self.file_label)
        content.addStretch()

        transcript, body = self._section_card(
            "Transcript", "The finished text.")
        transcript.setSizePolicy(QSizePolicy.Policy.Preferred,
                                 QSizePolicy.Policy.Expanding)
        self.file_run = QPushButton(t("Transcribe"))
        self.file_run.setObjectName("primaryButton")
        self.file_run.clicked.connect(self._run_file)
        self.file_stop = QPushButton(t("Stop"))
        self.file_stop.clicked.connect(self.transcriber.stop)
        self.file_stop.setEnabled(False)
        run_row = QHBoxLayout()
        run_row.addWidget(self.file_run)
        run_row.addWidget(self.file_stop)
        run_row.addStretch(1)
        body.addLayout(run_row)

        self.file_status = QLabel("")
        self.file_status.setWordWrap(True)
        body.addWidget(self.file_status)

        self.file_output = QPlainTextEdit()
        self.file_output.setPlaceholderText("…")
        self.file_output.setMinimumHeight(200)
        self._editor(self.file_output, 140)
        body.addWidget(self.file_output)

        copy = QPushButton(t("Copy"))
        copy.clicked.connect(
            lambda: QGuiApplication.clipboard().setText(self.file_output.toPlainText())
        )
        save = QPushButton(t("Save as .txt"))
        save.clicked.connect(self._save_transcript)
        self.file_save_srt = QPushButton(t("Save as .srt"))
        self.file_save_srt.setToolTip(
            t("Subtitles, timed from the segments. Needs the timestamps option.")
        )
        self.file_save_srt.setEnabled(False)
        self.file_save_srt.clicked.connect(self._save_subtitles)
        body.addWidget(_FlowRow((copy, save, self.file_save_srt)))
        left = self._column([file_card])
        right = self._column([
            transcript,
        ])
        # The cards above were built straight into this page; grouping them
        # into columns only reparents them, nothing is torn down.
        self.file_workspace = Workspace(left, right)
        return self.file_workspace

    def _audio_file_section_cards(self):
        """Rarely-touched file cards: output options and cleanup rules.

        Built here, placed in the Audio file settings section; the tool page
        keeps only picking the file, starting the run and reading it.
        """
        options, body = self._section_card(
            "Options", "How the transcript should look.")
        self.file_timestamps = QCheckBox(t("Add timestamps"))
        self.file_timestamps.setToolTip(t(
            "Prefixes every chunk with [mm:ss], so the transcript can be "
            "saved as subtitles (.srt)."
        ))
        body.addWidget(self.file_timestamps)

        self.file_cleanup = QCheckBox(t("Run the cleanup model afterwards"))
        self.file_cleanup.setToolTip(t(
            "With its own rules, under Cleanup rules: written for subtitles, so "
            "the lines keep their place and nothing is shortened."
        ))
        body.addWidget(self.file_cleanup)
        body.addWidget(self._shared_ai_note())
        return [options]

    def _speak_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setSpacing(14)

        text_card, body = self._section_card(
            "Text to read", "The Turkish text to read aloud.")
        self.speak_input = QPlainTextEdit()
        self.speak_input.setMinimumHeight(100)
        # The box grows with its content instead of demanding a fixed
        # eight-line hint: short text always fits the panel, long pastes
        # scroll inside it like every other tab.
        self.speak_input.setSizeAdjustPolicy(
            QAbstractScrollArea.SizeAdjustPolicy.AdjustToContents)
        body.addWidget(self.speak_input)

        self.speak_read = QPushButton(t("Read aloud"))
        self.speak_read.setObjectName("primaryButton")
        self.speak_read.clicked.connect(self._run_speak)

        recent, body = self._section_card(
            "Recent readings", "Audio files saved from this tab.")
        self.speak_recent = EmptyListWidget(t("No readings yet."))
        self.speak_recent.setMaximumHeight(130)
        self.speak_recent.itemDoubleClicked.connect(self._open_speak_item)
        body.addWidget(self.speak_recent)
        folder = QPushButton(t("Open the folder"))
        folder.clicked.connect(
            lambda: QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(self._speak_dir()))))
        reload_ = QPushButton(t("Reload"))
        reload_.clicked.connect(self._load_speak_recent)
        recent_row = QHBoxLayout()
        recent_row.addWidget(folder)
        recent_row.addWidget(reload_)
        recent_row.addStretch(1)
        body.addLayout(recent_row)

        files_card, body = self._section_card(
            "Files", "Text and PDF files to turn into audio, in order.")
        self.speak_files = QListWidget()
        self.speak_files.setMaximumHeight(110)
        body.addWidget(self.speak_files)
        add = QPushButton(t("Add files…"))
        add.clicked.connect(self._add_speak_files)
        convert = QPushButton(t("Convert all to audio"))
        convert.setObjectName("accentButton")
        convert.clicked.connect(self._convert_speak_files)
        clear = QPushButton(t("Clear list"))
        clear.clicked.connect(self.speak_files.clear)
        files_row = QHBoxLayout()
        files_row.addWidget(add)
        files_row.addWidget(convert)
        files_row.addWidget(clear)
        files_row.addStretch(1)
        body.addLayout(files_row)
        self._batch = []

        # One panel visible at a time, like the dictation tab: the page
        # itself never scrolls, each panel scrolls inside its own space.
        self.speak_panels = PanelTabs()
        self.speak_panels.add_panel("Text", text_card)
        self.speak_panels.add_panel("Files", files_card)
        self.speak_panels.add_panel("Recent", recent)
        layout.addWidget(self.speak_panels, 1)

        footer = QHBoxLayout()
        footer.addWidget(self.speak_read)
        self.speak_stop = QPushButton(t("Stop"))
        self.speak_stop.clicked.connect(self._stop_speak)
        self.speak_stop.setEnabled(False)
        footer.addWidget(self.speak_stop)
        save = QPushButton(t("Save audio…"))
        save.clicked.connect(self._save_speak)
        footer.addWidget(save)
        self.speak_status = QLabel("")
        self.speak_status.setWordWrap(True)
        self.speak_status.setObjectName("muted")
        footer.addWidget(self.speak_status, 1)
        layout.addLayout(footer)

        self.tts = self._shared_tts or tts_ema.TtsWorker()
        self.tts.progress.connect(self.speak_status.setText)
        if hasattr(self.tts, "detailed_progress"):
            self.tts.detailed_progress.connect(self.activity_bar.update_job)
        self.tts.finished.connect(self._on_speak_done)
        self.tts.failed.connect(self._on_speak_failed)
        if self.tts.busy:
            self.speak_stop.setEnabled(True)
        self._load_speak_recent()
        return page

    @staticmethod
    def _speak_dir():
        import pathlib
        root = pathlib.Path(cfg.DATA_DIR) / "readings"
        root.mkdir(parents=True, exist_ok=True)
        return root

    def _speak_speed(self):
        try:
            return float(self.tts_speed.currentData() or 0.9)
        except (TypeError, ValueError):
            return 0.9

    def _run_speak(self):
        text = self.speak_input.toPlainText().strip()
        if not text:
            self.speak_status.setText(t("There is no readable text."))
            return
        if self.tts.busy:
            self.speak_status.setText(t("Already reading…"))
            return
        self.speak_stop.setEnabled(True)
        self.speak_status.setText(t("Reading…"))
        self.tts.speak(text, self._speak_speed())

    def _stop_speak(self):
        self.tts.stop()

    def _save_speak(self):
        text = self.speak_input.toPlainText().strip()
        if not text:
            self.speak_status.setText(t("There is no readable text."))
            return
        if self.tts.busy:
            self.speak_status.setText(t("Already reading…"))
            return
        fmt = self.tts_format.currentData() or self.conf["tts_format"]
        start = os.path.join(self.conf["tts_last_dir"] or str(self._speak_dir()),
                             f"reading.{fmt}")
        path, _ = QFileDialog.getSaveFileName(
            self, t("Save audio"), start,
            f"{t('Audio files')} (*.{fmt})")
        if not path:
            return
        self.conf["tts_last_dir"] = os.path.dirname(path)
        self.speak_stop.setEnabled(True)
        self.speak_status.setText(t("Reading…"))
        self.tts.save(text, path, fmt, self._speak_speed())

    def _on_speak_done(self, path, seconds):
        self.speak_stop.setEnabled(False)
        if path and path in self._batch:
            self._batch.remove(path)
            self._mark_speak_file(path, "✓")
            self._load_speak_recent()
            if not self._batch:
                self.speak_status.setText(t("Saved: {path}", path=path))
                sounds.play()
            return
        if path:
            self.speak_status.setText(t("Saved: {path}", path=path))
            self._load_speak_recent()
            sounds.play()
            if self.conf["tts_autoplay"]:
                self.tts.play_last()
        else:
            self.speak_status.setText(
                t("Reading finished: {name}", name=f"{seconds:.0f} sn"))

    def _on_speak_failed(self, message):
        self.speak_stop.setEnabled(False)
        if message == t("Reading stopped."):
            self.speak_status.setText(message)
            return
        if self._batch and ": " in message:
            import pathlib
            name = message.split(": ", 1)[0]
            for row in range(self.speak_files.count()):
                item = self.speak_files.item(row)
                stored = item.data(Qt.ItemDataRole.UserRole) or ""
                if pathlib.Path(stored).name == name:
                    item.setText(f"✗ {stored}")
        self.speak_status.setText(t("Failed: {error}", error=message))

    def _mark_speak_file(self, path, mark):
        import pathlib
        name = pathlib.Path(path).stem
        for row in range(self.speak_files.count()):
            item = self.speak_files.item(row)
            stored = item.data(Qt.ItemDataRole.UserRole) or ""
            if stored and pathlib.Path(stored).stem == name:
                item.setText(f"{mark} {stored}")

    def _add_speak_files(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, t("Add files…"),
            self.conf["tts_last_dir"] or str(self._speak_dir()),
            f"{t('Text and PDF files')} (*.txt *.md *.markdown *.pdf)")
        known = {self.speak_files.item(i).data(Qt.ItemDataRole.UserRole)
                 for i in range(self.speak_files.count())}
        for path in paths:
            if path in known:
                continue
            self.speak_files.addItem(f"· {path}")
            self.speak_files.item(self.speak_files.count() - 1).setData(
                Qt.ItemDataRole.UserRole, path)
            known.add(path)
        if paths:
            self.conf["tts_last_dir"] = os.path.dirname(paths[0])

    def _convert_speak_files(self):
        if self.tts.busy:
            self.speak_status.setText(t("Already reading…"))
            return
        paths = [self.speak_files.item(i).data(Qt.ItemDataRole.UserRole)
                 for i in range(self.speak_files.count())]
        paths = [p for p in paths if p]
        if not paths:
            self.speak_status.setText(t("There is no readable text."))
            return
        self._batch = []
        self.speak_stop.setEnabled(True)
        self.speak_status.setText(t("Reading…"))
        self.tts.convert_files(
            paths, self._speak_dir(),
            self.tts_format.currentData() or self.conf["tts_format"],
            self._speak_speed())
        # Batch membership is tracked by output path; pre-register the
        # expected outputs so completion marks the right rows.
        import pathlib
        fmt = self.tts_format.currentData() or self.conf["tts_format"]
        self._batch = [str(self._speak_dir() / f"{pathlib.Path(p).stem}.{fmt}")
                       for p in paths]

    def _load_speak_recent(self):
        self.speak_recent.clear()
        try:
            files = sorted(list(self._speak_dir().glob("*.opus"))
                           + list(self._speak_dir().glob("*.mp3"))
                           + list(self._speak_dir().glob("*.wav")),
                           key=lambda p: p.stat().st_mtime, reverse=True)[:20]
        except OSError:
            files = []
        for path in files:
            size = path.stat().st_size // 1024
            self.speak_recent.addItem(f"{path.name} · {size} KB")
        if not files:
            self.speak_recent.addItem(t("No readings yet."))

    def _open_speak_item(self, item):
        name = item.text().split(" · ")[0]
        target = self._speak_dir() / name
        if target.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def _audio_record_tab(self):
        """Standalone audio recorder: source, format, controls, recent files."""
        self.audio_rec_status = QLabel(t("Ready"))
        self.audio_rec_status.setObjectName("recordStatus")
        self.audio_rec_status.setWordWrap(True)

        self.audio_rec_start_btn = QPushButton(t("Start recording"))
        self.audio_rec_start_btn.setObjectName("primaryButton")
        self.audio_rec_start_btn.clicked.connect(self._request_audio_record)
        self.audio_rec_pause_btn = QPushButton(t("Pause"))
        self.audio_rec_pause_btn.clicked.connect(self.audio_record_pause_requested.emit)
        self.audio_rec_pause_btn.hide()
        self.audio_rec_cancel_btn = QPushButton(t("Cancel"))
        self.audio_rec_cancel_btn.clicked.connect(self.audio_record_cancel_requested.emit)
        self.audio_rec_cancel_btn.hide()

        self.audio_rec_source = FitsOnScreenCombo()
        for label, value in (
            ("Microphone", "mic"),
            ("System audio", "system"),
            ("Microphone and system", "both"),
        ):
            self.audio_rec_source.addItem(t(label), value)

        self.audio_rec_format = FitsOnScreenCombo()
        for value in ("wav", "mp3", "opus"):
            self.audio_rec_format.addItem(value.upper(), value)

        self.audio_rec_mic = FitsOnScreenCombo()
        self.audio_rec_mic.setProperty("searchable", True)
        self.audio_rec_system = FitsOnScreenCombo()
        self.audio_rec_system.setProperty("searchable", True)
        reload_devs = QPushButton(t("Reload"))
        reload_devs.clicked.connect(self._refresh_audio_devices)

        self.audio_rec_shortcut_status = QLabel("")
        self.audio_rec_shortcut_status.setObjectName("muted")
        self.audio_rec_shortcut_status.setWordWrap(True)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addWidget(self.audio_rec_start_btn, 1)
        btn_row.addWidget(self.audio_rec_pause_btn)
        btn_row.addWidget(self.audio_rec_cancel_btn)
        btn_holder = QWidget()
        btn_holder.setLayout(btn_row)

        controls = self._card("Audio recording", [
            self.audio_rec_status,
            btn_holder,
            ("Source", self.audio_rec_source),
            ("Format", self.audio_rec_format),
            ("Microphone", self._row(self.audio_rec_mic, reload_devs)),
            ("System audio", self.audio_rec_system),
            self.audio_rec_shortcut_status,
        ])

        self.audio_rec_list = EmptyListWidget(t("No audio recordings yet."))
        self.audio_rec_list.setMinimumHeight(200)
        self.audio_rec_list.itemDoubleClicked.connect(self._open_audio_rec)
        play_btn = QPushButton(t("Open"))
        play_btn.clicked.connect(self._open_audio_rec)
        transcribe_btn = QPushButton(t("Transcribe"))
        transcribe_btn.setObjectName("accentButton")
        transcribe_btn.clicked.connect(self._transcribe_audio_rec)
        folder_btn = QPushButton(t("Open the folder"))
        folder_btn.clicked.connect(self._open_audio_rec_folder)
        del_btn = QPushButton(t("Delete selected"))
        del_btn.setObjectName("dangerButton")
        del_btn.clicked.connect(self._delete_audio_rec)
        rel_btn = QPushButton(t("Reload"))
        rel_btn.clicked.connect(self._load_audio_recordings)

        recent = self._card("Recordings", [
            self.audio_rec_list,
            self._button_grid(play_btn, transcribe_btn, folder_btn, del_btn, rel_btn, single_below=330),
        ])
        recent.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self._load_audio_recordings()
        return Workspace(self._column([controls]), self._column([recent]))

    def _audio_record_settings_cards(self):
        self.audio_rec_dir = QLineEdit()
        browse = QPushButton(t("Choose folder…"))
        browse.clicked.connect(self._choose_audio_rec_directory)
        self.audio_record_shortcut = self._shortcut_box()
        card = self._card("Audio recording settings", [
            ("Save folder", self._row(self.audio_rec_dir, browse)),
            ("Shortcut", self.audio_record_shortcut),
        ])
        return [card]

    def _choose_audio_rec_directory(self):
        current = self.audio_rec_dir.text().strip() or str(audio_recorder.default_audio_dir(self.conf))
        folder = QFileDialog.getExistingDirectory(self, t("Choose audio folder"), current)
        if folder:
            self.audio_rec_dir.setText(folder)

    def _request_audio_record(self):
        state = getattr(self, "_audio_rec_state", "idle")
        if state in ("recording", "paused"):
            self.audio_record_stop_requested.emit()
            return
        if not self._save(quiet=True):
            return
        self.audio_record_requested.emit({
            "source": self.audio_rec_source.currentData() or "mic",
            "format": self.audio_rec_format.currentData() or "wav",
            "mic_target": self.audio_rec_mic.currentData() or "",
            "system_target": self.audio_rec_system.currentData() or "",
            "output_dir": self.audio_rec_dir.text().strip(),
        })

    def set_audio_recording_state(self, state, message="", paused=False):
        self._audio_rec_state = state
        active = state in ("recording", "paused")
        self.audio_rec_start_btn.setText(t("Stop recording") if active else t("Start recording"))
        self.audio_rec_pause_btn.setVisible(active)
        self.audio_rec_pause_btn.setText(t("Resume") if paused else t("Pause"))
        self.audio_rec_cancel_btn.setVisible(active)
        self.audio_rec_status.setText(message or (t("Paused") if paused else t("Recording…") if active else t("Ready")))
        if not active:
            self._load_audio_recordings()

    def _load_audio_recordings(self):
        if not hasattr(self, "audio_rec_list"):
            return
        self.audio_rec_list.clear()
        custom = self.audio_rec_dir.text().strip() if hasattr(self, "audio_rec_dir") else self.conf.get("audio_record_directory", "")
        for row in audio_recorder.list_recordings(custom or None):
            kb = max(1, round(row["size"] / 1024))
            item = QListWidgetItem(f"{row['name']} · {kb} KB")
            item.setData(Qt.ItemDataRole.UserRole, row["path"])
            self.audio_rec_list.addItem(item)

    def _selected_audio_rec_path(self):
        item = self.audio_rec_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else ""

    def _open_audio_rec(self, *_):
        path = self._selected_audio_rec_path()
        if path and os.path.isfile(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _transcribe_audio_rec(self):
        path = self._selected_audio_rec_path()
        if not path or not os.path.isfile(path):
            return
        self.navigate_to("audio_file")
        self._select_file(path)

    def _open_audio_rec_folder(self):
        custom = self.audio_rec_dir.text().strip() if hasattr(self, "audio_rec_dir") else ""
        folder = custom or str(audio_recorder.default_audio_dir(self.conf))
        os.makedirs(folder, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _delete_audio_rec(self):
        path = self._selected_audio_rec_path()
        if not path:
            return
        try:
            media_tools.trash_file(path)
        except OSError as exc:
            warn_box(self, t("Error"), str(exc))
        self._load_audio_recordings()

    def _screen_record_tab(self):
        """Five-mode screen recorder: single, dual, window, browser tab, area."""
        self._screen_rec_mode = "screen"
        self._screen_rec_region = None
        self.screen_rec_mode_buttons = {}

        mode_specs = (
            ("screen", "Single screen"),
            ("dual_screen", "Dual screen"),
            ("window", "Window"),
            ("tab", "Browser tab"),
            ("region", "Custom area"),
        )
        mode_pills = []
        for mode_id, label in mode_specs:
            btn = QPushButton(t(label))
            btn.setObjectName("modePill")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _=False, m=mode_id: self._select_screen_mode(m))
            self.screen_rec_mode_buttons[mode_id] = btn
            mode_pills.append(btn)
        mode_row = _ColumnGrid(mode_pills, max_columns=3, spacing=6)

        self.screen_rec_target_stack = QStackedWidget()
        self._screen_rec_mode_index = {}

        # 0: Single screen
        self.screen_rec_monitor = FitsOnScreenCombo()
        mon_reload = QPushButton(t("Reload"))
        mon_reload.clicked.connect(lambda: self._refresh_screen_targets("screen"))
        p_screen = self._column([self._label_row("Screen", self._row(self.screen_rec_monitor, mon_reload))])
        self._screen_rec_mode_index["screen"] = self.screen_rec_target_stack.addWidget(p_screen)

        # 1: Dual screen
        self.screen_rec_dual_layout = FitsOnScreenCombo()
        for label, value in (
            ("Side by side", "side_by_side"),
            ("Separate files", "separate"),
            ("Picture in picture", "pip"),
        ):
            self.screen_rec_dual_layout.addItem(t(label), value)
        self.screen_rec_dual_info = QLabel("")
        self.screen_rec_dual_info.setObjectName("muted")
        self.screen_rec_dual_info.setWordWrap(True)
        dual_reload = QPushButton(t("Reload"))
        dual_reload.clicked.connect(lambda: self._refresh_screen_targets("dual_screen"))
        p_dual = self._column([
            self._label_row("Dual layout", self._row(self.screen_rec_dual_layout, dual_reload)),
            self.screen_rec_dual_info,
        ])
        self._screen_rec_mode_index["dual_screen"] = self.screen_rec_target_stack.addWidget(p_dual)

        # 2: Window
        self.screen_rec_window = FitsOnScreenCombo()
        self.screen_rec_window.setProperty("searchable", True)
        win_reload = QPushButton(t("Reload"))
        win_reload.clicked.connect(lambda: self._refresh_screen_targets("window"))
        p_win = self._column([self._label_row("Window", self._row(self.screen_rec_window, win_reload))])
        self._screen_rec_mode_index["window"] = self.screen_rec_target_stack.addWidget(p_win)

        # 3: Browser tab
        self.screen_rec_tab = FitsOnScreenCombo()
        self.screen_rec_tab.setProperty("searchable", True)
        tab_reload = QPushButton(t("Reload"))
        tab_reload.clicked.connect(lambda: self._refresh_screen_targets("tab"))
        self.screen_record_crop_tab = QCheckBox(t("Crop browser toolbar (page only)"))
        p_tab = self._column([
            self._label_row("Browser tab", self._row(self.screen_rec_tab, tab_reload)),
            self.screen_record_crop_tab,
        ])
        self._screen_rec_mode_index["tab"] = self.screen_rec_target_stack.addWidget(p_tab)

        # 4: Custom region
        self.screen_rec_pick_region = QPushButton(t("Select area on screen…"))
        self.screen_rec_pick_region.clicked.connect(self.screen_record_region_pick_requested.emit)
        self.screen_rec_region_label = QLabel(t("No area selected yet."))
        self.screen_rec_region_label.setObjectName("muted")
        self.screen_rec_region_label.setWordWrap(True)
        p_region = self._column([self.screen_rec_pick_region, self.screen_rec_region_label])
        self._screen_rec_mode_index["region"] = self.screen_rec_target_stack.addWidget(p_region)

        self.screen_record_include_system = QCheckBox(t("Include system audio"))
        self.screen_record_include_mic = QCheckBox(t("Include microphone"))
        self.screen_record_fps = FitsOnScreenCombo()
        for fps in screen_recorder.FPS_OPTIONS:
            self.screen_record_fps.addItem(f"{fps} FPS", fps)

        self.screen_rec_status = QLabel(t("Ready"))
        self.screen_rec_status.setObjectName("recordStatus")
        self.screen_rec_status.setWordWrap(True)
        self.screen_rec_start_btn = QPushButton(t("Start recording"))
        self.screen_rec_start_btn.setObjectName("primaryButton")
        self.screen_rec_start_btn.clicked.connect(self._request_screen_record)
        self.screen_rec_pause_btn = QPushButton(t("Pause"))
        self.screen_rec_pause_btn.clicked.connect(self.screen_record_pause_requested.emit)
        self.screen_rec_pause_btn.hide()
        self.screen_rec_cancel_btn = QPushButton(t("Cancel"))
        self.screen_rec_cancel_btn.clicked.connect(self.screen_record_cancel_requested.emit)
        self.screen_rec_cancel_btn.hide()

        self.screen_rec_shortcut_status = QLabel("")
        self.screen_rec_shortcut_status.setObjectName("muted")
        self.screen_rec_shortcut_status.setWordWrap(True)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        btn_row.addWidget(self.screen_rec_start_btn, 1)
        btn_row.addWidget(self.screen_rec_pause_btn)
        btn_row.addWidget(self.screen_rec_cancel_btn)
        btn_holder = QWidget()
        btn_holder.setLayout(btn_row)

        mode_card = self._card("Capture mode", [
            mode_row,
            self.screen_rec_target_stack,
        ])
        control_card = self._card("Recording", [
            self.screen_rec_status,
            btn_holder,
            self.screen_record_include_system,
            self.screen_record_include_mic,
            ("Frame rate", self.screen_record_fps),
            self.screen_rec_shortcut_status,
        ])

        self.screen_rec_list = EmptyListWidget(t("No video recordings yet."))
        self.screen_rec_list.setMinimumHeight(200)
        self.screen_rec_list.itemDoubleClicked.connect(self._open_screen_rec)
        open_btn = QPushButton(t("Open"))
        open_btn.clicked.connect(self._open_screen_rec)
        transcribe_btn = QPushButton(t("Transcribe"))
        transcribe_btn.setObjectName("accentButton")
        transcribe_btn.clicked.connect(self._transcribe_screen_rec)
        gif_btn = QPushButton(t("Export GIF"))
        gif_btn.clicked.connect(self._export_screen_rec_gif)
        compress_btn = QPushButton(t("Compress MP4"))
        compress_btn.clicked.connect(self._compress_screen_rec_mp4)
        folder_btn = QPushButton(t("Open the folder"))
        folder_btn.clicked.connect(self._open_screen_rec_folder)
        del_btn = QPushButton(t("Delete selected"))
        del_btn.setObjectName("dangerButton")
        del_btn.clicked.connect(self._delete_screen_rec)
        rel_btn = QPushButton(t("Reload"))
        rel_btn.clicked.connect(self._load_screen_recordings)

        recent = self._card("Recordings", [
            self.screen_rec_list,
            self._button_grid(
                open_btn, transcribe_btn, gif_btn, compress_btn,
                folder_btn, del_btn, rel_btn, single_below=330,
            ),
        ])
        recent.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self._refresh_screen_targets("screen")
        self._select_screen_mode("screen", refresh=False)
        self._load_screen_recordings()
        return Workspace(self._column([mode_card, control_card]), self._column([recent]))

    def _screen_record_settings_cards(self):
        self.screen_record_format = FitsOnScreenCombo()
        for fmt in screen_recorder.VIDEO_FORMATS:
            self.screen_record_format.addItem(fmt.upper(), fmt)
        self.screen_record_cursor = QCheckBox(t("Show mouse cursor"))
        self.screen_record_countdown = QCheckBox(t("3-second countdown before recording"))
        self.screen_rec_dir = QLineEdit()
        browse = QPushButton(t("Choose folder…"))
        browse.clicked.connect(self._choose_screen_rec_directory)
        self.screen_record_shortcut = self._shortcut_box()
        card = self._card("Screen recording settings", [
            ("Format", self.screen_record_format),
            self.screen_record_cursor,
            self.screen_record_countdown,
            ("Save folder", self._row(self.screen_rec_dir, browse)),
            ("Shortcut", self.screen_record_shortcut),
        ])
        return [card]

    def _choose_screen_rec_directory(self):
        current = self.screen_rec_dir.text().strip() or str(screen_recorder.default_video_dir(self.conf))
        folder = QFileDialog.getExistingDirectory(self, t("Choose video folder"), current)
        if folder:
            self.screen_rec_dir.setText(folder)

    def show_screen_record_target_picker(self, mode):
        """Open the screen-recording controls for choosing a live target."""
        self.navigate_to("screen_record")
        self._select_screen_mode(mode)

    def _select_screen_mode(self, mode_id, refresh=True):
        if mode_id not in self._screen_rec_mode_index:
            mode_id = "screen"
        self._screen_rec_mode = mode_id
        for key, btn in self.screen_rec_mode_buttons.items():
            btn.setChecked(key == mode_id)
        self.screen_rec_target_stack.setCurrentIndex(self._screen_rec_mode_index[mode_id])
        if refresh and mode_id != "region":
            self._refresh_screen_targets(mode_id)

    def _refresh_screen_targets(self, mode_id=None):
        mode_id = mode_id or getattr(self, "_screen_rec_mode", "screen")
        if mode_id in ("screen", "dual_screen"):
            monitors = window_targets.list_monitors()
            prev = self.screen_rec_monitor.currentData()
            self.screen_rec_monitor.clear()
            for m in monitors:
                primary = f" · {t('Primary')}" if m.is_primary else ""
                self.screen_rec_monitor.addItem(f"{m.index + 1}. {m.name} ({m.width}×{m.height}){primary}", m.index)
            if prev is not None and self.screen_rec_monitor.findData(prev) >= 0:
                self._select_data(self.screen_rec_monitor, prev)
            if len(monitors) >= 2:
                self.screen_rec_dual_info.setText(
                    t("Detected {count} screens: {first} + {second}",
                      count=len(monitors), first=monitors[0].name, second=monitors[1].name)
                )
            else:
                self.screen_rec_dual_info.setText(
                    t("Only one screen is connected; dual mode will fall back to single screen.")
                )
        elif mode_id == "window":
            prev = self.screen_rec_window.currentData()
            self.screen_rec_window.clear()
            for w in window_targets.list_windows():
                proc = f" ({w.process_name})" if w.process_name else ""
                self.screen_rec_window.addItem(f"{w.title[:60]}{proc}", w.hwnd)
            if self.screen_rec_window.count() == 0:
                self.screen_rec_window.addItem(t("No open windows found"), 0)
            elif prev and self.screen_rec_window.findData(prev) >= 0:
                self._select_data(self.screen_rec_window, prev)
        elif mode_id == "tab":
            prev = self.screen_rec_tab.currentData()
            self.screen_rec_tab.clear()
            for tab in window_targets.list_browser_tabs():
                label = f"[{tab.browser_name}] {tab.tab_title[:65]}"
                self.screen_rec_tab.addItem(label, (tab.hwnd, tab.tab_title, tab.viewport_rect))
            if self.screen_rec_tab.count() == 0:
                self.screen_rec_tab.addItem(t("No browser tabs found"), None)
            elif prev is not None and self.screen_rec_tab.findData(prev) >= 0:
                self._select_data(self.screen_rec_tab, prev)

    def set_screen_record_region(self, rect):
        self._screen_rec_region = rect
        if rect is not None:
            self.screen_rec_region_label.setText(
                f"{rect.width()} × {rect.height()} @ ({rect.x()}, {rect.y()})"
            )
            self._select_screen_mode("region", refresh=False)

    def _request_screen_record(self):
        state = getattr(self, "_screen_rec_state", "idle")
        if state in ("recording", "paused"):
            self.screen_record_stop_requested.emit()
            return
        if state == "saving":
            return
        if not self._save(quiet=True):
            return
        mode = self._screen_rec_mode
        if mode == "region" and self._screen_rec_region is None:
            self.screen_record_region_pick_requested.emit()
            return
        tab_data = self.screen_rec_tab.currentData() if mode == "tab" else None
        hwnd = 0
        tab_title = ""
        region_rect = self._screen_rec_region if mode == "region" else None
        if mode == "window":
            hwnd = int(self.screen_rec_window.currentData() or 0)
        elif mode == "tab" and isinstance(tab_data, tuple):
            hwnd, tab_title, viewport_rect = tab_data
            if self.screen_record_crop_tab.isChecked() and viewport_rect is not None:
                region_rect = viewport_rect
        self.screen_record_requested.emit({
            "mode": mode,
            "monitor_index": int(self.screen_rec_monitor.currentData() or 0),
            "dual_layout": self.screen_rec_dual_layout.currentData() or "side_by_side",
            "hwnd": hwnd,
            "tab_title": tab_title,
            "crop_tab": self.screen_record_crop_tab.isChecked(),
            "region_rect": region_rect,
            "fps": int(self.screen_record_fps.currentData() or 30),
            "output_format": self.screen_record_format.currentData() or "mp4",
            "draw_cursor": self.screen_record_cursor.isChecked(),
            "countdown": self.screen_record_countdown.isChecked(),
            "include_mic": self.screen_record_include_mic.isChecked(),
            "include_system": self.screen_record_include_system.isChecked(),
            "mic_target": self.conf.get("mic_target", ""),
            "system_target": self.conf.get("meeting_system_target", ""),
            "output_dir": self.screen_rec_dir.text().strip(),
        })

    def set_screen_recording_state(self, state, message="", paused=False):
        self._screen_rec_state = state
        active = state in ("recording", "paused")
        saving = state == "saving"
        self.screen_rec_start_btn.setEnabled(not saving)
        self.screen_rec_start_btn.setText(
            t("Saving…") if saving else t("Stop recording") if active else t("Start recording")
        )
        self.screen_rec_pause_btn.setVisible(active)
        self.screen_rec_pause_btn.setText(t("Resume") if paused else t("Pause"))
        self.screen_rec_cancel_btn.setVisible(active)
        self.screen_rec_status.setText(
            message or (t("Saving…") if saving else t("Paused") if paused else t("Recording…") if active else t("Ready"))
        )
        if state == "idle":
            self._load_screen_recordings()

    def _load_screen_recordings(self):
        if not hasattr(self, "screen_rec_list"):
            return
        self.screen_rec_list.clear()
        custom = self.screen_rec_dir.text().strip() if hasattr(self, "screen_rec_dir") else self.conf.get("screen_record_directory", "")
        for row in screen_recorder.list_recordings(custom or None):
            mb = max(0.1, row["size"] / (1024 * 1024))
            item = QListWidgetItem(f"{row['name']} · {mb:.1f} MB")
            item.setData(Qt.ItemDataRole.UserRole, row["path"])
            self.screen_rec_list.addItem(item)

    def _selected_screen_rec_path(self):
        item = self.screen_rec_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else ""

    def _open_screen_rec(self, *_):
        path = self._selected_screen_rec_path()
        if path and os.path.isfile(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _transcribe_screen_rec(self):
        path = self._selected_screen_rec_path()
        if not path or not os.path.isfile(path):
            return
        self.navigate_to("audio_file")
        self._select_file(path)

    def _export_screen_rec_gif(self):
        path = self._selected_screen_rec_path()
        if path and os.path.isfile(path):
            self.video_export_requested.emit(path, "gif")

    def _compress_screen_rec_mp4(self):
        path = self._selected_screen_rec_path()
        if path and os.path.isfile(path):
            self.video_export_requested.emit(path, "mp4")

    def _open_screen_rec_folder(self):
        custom = self.screen_rec_dir.text().strip() if hasattr(self, "screen_rec_dir") else ""
        folder = custom or str(screen_recorder.default_video_dir(self.conf))
        os.makedirs(folder, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _delete_screen_rec(self):
        path = self._selected_screen_rec_path()
        if not path:
            return
        try:
            media_tools.trash_file(path)
        except OSError as exc:
            warn_box(self, t("Error"), str(exc))
        self._load_screen_recordings()

    def _screenshot_tab(self):
        """Compact screenshot & target capture workspace."""
        region = QPushButton(t("Select area…"))
        region.setObjectName("primaryButton")
        region.clicked.connect(
            lambda _checked=False: self.screenshot_requested.emit("region"))
        record_area = QPushButton(t("Record area as video"))
        record_area.clicked.connect(self.screen_record_region_pick_requested.emit)
        speak_capture = QPushButton(t("Convert to audio and read"))
        speak_capture.clicked.connect(
            lambda _checked=False: self.screenshot_speak_requested.emit("region"))
        full = QPushButton(t("Capture this screen"))
        full.clicked.connect(
            lambda _checked=False: self.screenshot_requested.emit("screen"))
        window = QPushButton(t("Capture active window"))
        window.clicked.connect(
            lambda _checked=False: self.screenshot_requested.emit("window"))
        actions = self._button_grid(region, record_area, speak_capture, full, window)

        self.screenshot_shortcut = self._shortcut_box()
        self.all_screens_shortcut = self._shortcut_box()
        self.all_screens_shortcut.setToolTip(t(
            "Saves every monitor at once into the screenshot folder and "
            "copies it to the clipboard."))
        self.screenshot_status = QLabel("")
        self.screenshot_status.setObjectName("muted")
        self.screenshot_status.setWordWrap(True)
        self.screenshot_status.hide()
        self.screenshot_failed.connect(self._show_screenshot_error)

        capture = self._card("Capture", [
            actions,
            ("Capture shortcut", self.screenshot_shortcut),
            ("Save all screens shortcut", self.all_screens_shortcut),
            self.screenshot_status,
        ])

        self.screenshot_target_type = FitsOnScreenCombo()
        self.screenshot_target_type.addItem(t("Open window"), "window")
        self.screenshot_target_type.addItem(t("Screen"), "monitor")
        self.screenshot_target_type.currentIndexChanged.connect(self._refresh_screenshot_targets)

        self.screenshot_target_combo = FitsOnScreenCombo()
        self.screenshot_target_combo.setProperty("searchable", True)
        refresh_targets = QPushButton(t("Reload"))
        refresh_targets.clicked.connect(self._refresh_screenshot_targets)
        capture_target_btn = QPushButton(t("Capture selected"))
        capture_target_btn.setObjectName("accentButton")
        capture_target_btn.clicked.connect(self._request_screenshot_target)

        picker = self._card("Specific screen or window", [
            ("Target type", self.screenshot_target_type),
            ("Target", self._row(self.screenshot_target_combo, refresh_targets)),
            capture_target_btn,
        ])
        self._refresh_screenshot_targets()

        self.screenshot_list = EmptyListWidget(t("No screenshots yet."))
        self.screenshot_list.setMinimumHeight(180)
        self.screenshot_list.itemDoubleClicked.connect(self._open_screenshot)
        shot_open = QPushButton(t("Open"))
        shot_open.clicked.connect(self._open_screenshot)
        shot_copy = QPushButton(t("Copy"))
        shot_copy.clicked.connect(self._copy_screenshot)
        shot_ocr = QPushButton(t("Read text (OCR)"))
        shot_ocr.clicked.connect(self._ocr_screenshot)
        shot_translate = QPushButton(t("Translate"))
        shot_translate.clicked.connect(self._translate_screenshot)
        shot_folder = QPushButton(t("Open the folder"))
        shot_folder.clicked.connect(self._open_screenshot_folder)
        shot_del = QPushButton(t("Delete selected"))
        shot_del.setObjectName("dangerButton")
        shot_del.clicked.connect(self._delete_screenshot)
        shot_rel = QPushButton(t("Reload"))
        shot_rel.clicked.connect(self._load_screenshots)

        recent_shots = self._card("Screenshots", [
            self.screenshot_list,
            self._button_grid(
                shot_open, shot_copy, shot_ocr, shot_translate,
                shot_folder, shot_del, shot_rel, single_below=330,
            ),
        ])
        recent_shots.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self._load_screenshots()
        return Workspace(self._column([capture, picker]), self._column([recent_shots]))

    def _load_screenshots(self):
        if not hasattr(self, "screenshot_list"):
            return
        self.screenshot_list.clear()
        custom = self.screenshot_directory.text().strip() if hasattr(self, "screenshot_directory") else self.conf.get("screenshot_directory", "")
        for row in media_tools.list_screenshots(custom or None):
            item = QListWidgetItem(f"{row['name']} · {media_tools.format_size(row['size'])}")
            item.setData(Qt.ItemDataRole.UserRole, row["path"])
            self.screenshot_list.addItem(item)

    def _selected_screenshot_path(self):
        item = self.screenshot_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else ""

    def _open_screenshot(self, *_):
        path = self._selected_screenshot_path()
        if path and os.path.isfile(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _copy_screenshot(self):
        path = self._selected_screenshot_path()
        if not path or not os.path.isfile(path):
            return
        image = media_tools.load_image_file(path)
        if image.isNull():
            warn_box(self, t("Error"), t("Could not open the image file."))
            return
        screenshot_capture.copy_image_to_clipboard(image)

    def _ocr_screenshot(self):
        path = self._selected_screenshot_path()
        if path and os.path.isfile(path):
            self.screenshot_ocr_file_requested.emit(path)

    def _translate_screenshot(self):
        path = self._selected_screenshot_path()
        if path and os.path.isfile(path):
            self.screenshot_translate_file_requested.emit(path)

    def _open_screenshot_folder(self):
        custom = self.screenshot_directory.text().strip() if hasattr(self, "screenshot_directory") else ""
        folder = custom or str(default_save_folder())
        os.makedirs(folder, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _delete_screenshot(self):
        path = self._selected_screenshot_path()
        if not path:
            return
        try:
            media_tools.trash_file(path)
        except OSError as exc:
            warn_box(self, t("Error"), str(exc))
        self._load_screenshots()

    def _refresh_screenshot_targets(self, *_):
        if not hasattr(self, "screenshot_target_combo"):
            return
        kind = self.screenshot_target_type.currentData() or "window"
        self.screenshot_target_combo.clear()
        if kind == "monitor":
            for m in window_targets.list_monitors():
                primary = f" · {t('Primary')}" if m.is_primary else ""
                self.screenshot_target_combo.addItem(
                    f"{m.index + 1}. {m.name} ({m.width}×{m.height}){primary}", m.index
                )
        else:
            for w in window_targets.list_windows():
                proc = f" ({w.process_name})" if w.process_name else ""
                self.screenshot_target_combo.addItem(f"{w.title[:60]}{proc}", w.hwnd)
            if self.screenshot_target_combo.count() == 0:
                self.screenshot_target_combo.addItem(t("No open windows found"), 0)

    def _request_screenshot_target(self):
        kind = self.screenshot_target_type.currentData() or "window"
        val = self.screenshot_target_combo.currentData()
        if val is None or (kind == "window" and not val):
            return
        self.screenshot_target_requested.emit(kind, int(val))

    def _screenshot_section_cards(self):
        """Rarely-touched screenshot cards: folder and format.

        Built here, placed in the Screenshot settings section; the tool page
        keeps only capturing and its status.
        """
        options, body = self._section_card(
            "Screenshot options", "Choose where new screenshots are saved by default.")
        self.screenshot_directory = QLineEdit()
        browse = QPushButton(t("Choose folder…"))
        browse.clicked.connect(self._choose_screenshot_directory)
        body.addWidget(self._label_row(
            "Save folder", self._row(self.screenshot_directory, browse)))
        default_folder = QLabel(t("Leave empty to use the Pictures/WordArc folder."))
        default_folder.setObjectName("muted")
        default_folder.setWordWrap(True)
        body.addWidget(default_folder)
        self.screenshot_format = FitsOnScreenCombo()
        self.screenshot_format.addItem("PNG", "PNG")
        self.screenshot_format.addItem("JPEG", "JPEG")
        self.screenshot_format.addItem("JPEG XL (.jxl)", "JXL")
        body.addWidget(self._label_row("Image format", self.screenshot_format))
        return [options]

    def _choose_screenshot_directory(self):
        current = self.screenshot_directory.text().strip()
        if not current:
            current = str(default_save_folder())
        folder = QFileDialog.getExistingDirectory(
            self, t("Choose screenshot folder"), current)
        if folder:
            self.screenshot_directory.setText(folder)

    def _show_screenshot_error(self, message):
        self.screenshot_status.setText(t("Screenshot failed: {error}", error=message))
        self.screenshot_status.show()

    def _history_box(self):
        box = QGroupBox(t("History"))
        layout = QVBoxLayout(box)
        self.history_enabled = QCheckBox(
            t("Store dictation history on this computer")
        )
        layout.addWidget(self.history_enabled)
        self.history = EmptyListWidget(t("No dictation history yet."))
        self.history.setWordWrap(True)
        self.history.setMinimumHeight(220)
        self.history.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.history.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.history.customContextMenuRequested.connect(self._history_menu)
        delete_key = QShortcut(QKeySequence.StandardKey.Delete, self.history)
        delete_key.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete_key.activated.connect(self._delete_history)
        layout.addWidget(self.history)

        self.history_limit = QSpinBox()
        self.history_limit.setRange(0, 10000)
        self.history_limit.setSpecialValueText(t("no limit"))
        self.history_limit.setSuffix(t(" entries"))
        self.history_limit.setToolTip(t(
            "Once the history passes this many entries, the oldest one is dropped "
            "every time a new one arrives. Set it to 0 to keep everything."
        ))
        self.history_enabled.toggled.connect(self.history_limit.setEnabled)
        limit_row = QHBoxLayout()
        limit_row.setContentsMargins(0, 0, 0, 0)
        limit_row.setSpacing(8)
        limit_row.addWidget(QLabel(t("Keep at most")))
        limit_row.addWidget(self.history_limit)
        limit_row.addStretch(1)
        layout.addLayout(limit_row)

        copy = QPushButton(t("Copy"))
        copy.clicked.connect(self._copy_history)
        delete = QPushButton(t("Delete selected"))
        delete.setObjectName("dangerButton")
        delete.clicked.connect(self._delete_history)
        clear = QPushButton(t("Clear history"))
        clear.setObjectName("dangerButton")
        clear.clicked.connect(self._clear_history)
        reload_ = QPushButton(t("Reload"))
        reload_.clicked.connect(self._load_history)
        row = self._button_grid(copy, delete, clear, reload_)
        layout.addWidget(row)
        return box

    def _shortcut_box(self, placeholder=""):
        """The field a global shortcut is pressed in."""
        edit = HotkeyEdit(placeholder)
        edit.capture_started.connect(
            lambda: self.shortcut_capture.emit(True))
        edit.capture_finished.connect(
            lambda: self.shortcut_capture.emit(False))
        return edit

    @staticmethod
    def _stacked_model_row(combo, button):
        """Model picker on full row width, fetch button right-aligned below."""
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(combo)
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.addStretch(1)
        actions.addWidget(button)
        layout.addLayout(actions)
        return holder

    @staticmethod
    def _row(*widgets):
        """Widgets on one form row while they fit, stacked when they don't.

        The first one takes the free width; the rest keep their own width
        beside it, and wrap below it right-aligned once the row is narrower
        than their minimums — never squeezed into each other.
        """
        return _FormRow(widgets)

    @staticmethod
    def _button_grid(*buttons, columns=2, single_below=400):
        """Action buttons in a reflowing grid.

        Neighbours that do not fit side by side share the row width instead
        of squeezing each other; below ``single_below`` pixels the grid
        drops to one column so even the longest label keeps its width.
        """
        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        state = {"columns": 0}

        def reflow():
            width = holder.width() or holder.sizeHint().width()
            want = 1 if width < single_below else columns
            if want == state["columns"]:
                return
            state["columns"] = want
            while grid.count():
                grid.takeAt(0)
            for index, button in enumerate(buttons):
                grid.addWidget(button, index // want, index % want)
            for column in range(want):
                grid.setColumnStretch(column, 1)

        holder.resizeEvent = lambda event: (reflow(), QWidget.resizeEvent(holder, event))[1]
        reflow()
        return holder

    @staticmethod
    def _label_row(label, widget):
        """A labelled row: muted label on top, control below it."""
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        caption = QLabel(t(label))
        caption.setObjectName("muted")
        caption.setWordWrap(True)
        layout.addWidget(caption)
        layout.addWidget(widget)
        return holder

    @staticmethod
    def _section_card(title, description):
        """A roomy card: bold title, one muted description line, content."""
        box = QGroupBox(t(title))
        box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        outer = QVBoxLayout(box)
        # The stylesheet's padding already spaces the content from the frame
        # and keeps it on the title's left edge; a layout margin on top of it
        # indented the controls 11 px further and wasted the card's width.
        outer.setContentsMargins(0, 0, 0, 0)
        # The description is the tooltip: the line itself was built here, never
        # added to a layout and thrown away on the next turn of the loop.
        box.setToolTip(t(description))
        inner = QVBoxLayout()
        inner.setSpacing(6)
        inner.setAlignment(Qt.AlignmentFlag.AlignTop)
        outer.addLayout(inner)
        return box, inner

    # ---- load / save ----------------------------------------------------

    def _load(self):
        conf = self.conf
        self._refresh_header_theme()
        self._refresh_header_lang()
        try:
            starts_with_windows = startup.is_enabled()
        except startup.StartupError:
            starts_with_windows = bool(conf["start_with_windows"])
        self._loaded_startup = starts_with_windows
        self.start_with_windows.setChecked(starts_with_windows)
        self.close_to_tray.setChecked(bool(conf["close_to_tray"]))
        self._select_data(self.ui_language, conf["ui_language"])
        self._refresh_header_lang()
        self._select_data(self.mic, conf["mic_target"], keep_missing=True)
        self._select_data(self.language, conf["language"])
        self.duck_background.setChecked(
            bool(conf.get("duck_background_audio", True)))
        try:
            reduction = int(conf.get("duck_reduction_percent", 80))
        except (TypeError, ValueError):
            reduction = 80
        self.duck_reduction.setValue(min(95, max(5, reduction)))
        self.duck_reduction.setEnabled(self.duck_background.isChecked())
        self.auto_paste.setChecked(conf["auto_paste"])
        self.paste_shortcut.setCurrentText(conf["paste_shortcut"])
        self.restore_clipboard.setChecked(conf["restore_clipboard"])
        self._select_data(self.corner, conf["overlay_corner"])
        self.screenshot_shortcut.setCurrentText(
            conf.get("screenshot_shortcut", "Ctrl+Alt+S") or "")
        self.all_screens_shortcut.setCurrentText(
            conf.get("all_screens_shortcut", "Alt+Pause") or "")
        self.screenshot_directory.setText(
            conf.get("screenshot_directory", "") or "")
        self._select_data(self.screenshot_format,
                          conf.get("screenshot_format", "PNG") or "PNG")
        self._select_data(self.tts_format, conf.get("tts_format", "opus"))
        try:
            speed_index = ("0.9", "1.0", "1.5", "2.0").index(
                str(float(conf.get("tts_speed", 0.9))))
        except (TypeError, ValueError):
            speed_index = 0
        self.tts_speed.setCurrentIndex(speed_index)
        self.tts_autoplay.setChecked(bool(conf.get("tts_autoplay", False)))
        self.tts_shortcut.setCurrentText(
            conf.get("tts_shortcut", "Ctrl+Shift+O") or "")
        self.tts_stop_shortcut.setCurrentText(
            conf.get("tts_stop_shortcut", "Ctrl+Shift+X") or "")
        try:
            if tts_ema.models_ready():
                self.tts_status.setText(t("Voice model ready."))
            else:
                self.tts_status.setText(t("Downloads on first read (~34 MB)."))
        except OSError:
            self.tts_status.setText("")
        self._select_data(self.meter_style,
                          conf.get("overlay_meter") or "spectrum")
        # The combo only fires on a *change*: a saved "Bars" would leave every
        # preview unframed, so the selection is painted once here too.
        self._highlight_meter_preview()
        self.max_seconds.setValue(conf["max_seconds"])
        self.skip_silent.setChecked(conf["skip_silent"])
        self.silence_db.setValue(int(conf["silence_db"]))
        self.filter_hallucinations.setChecked(conf["filter_hallucinations"])
        self.keep_audio.setChecked(conf["keep_audio"])

        # List and trust come from ONE verified vault read: pairing a
        # list from a failed read with a flag from a later successful
        # one would mark an empty list trusted and let _save() erase
        # keys it never saw.
        self._gemini_keys, self._gemini_keys_trusted = (
            conf.stored_gemini_keys_verified())
        self._gemini_labels = conf.key_labels(len(self._gemini_keys))
        self._refresh_gemini_keys()
        self.transcribe_model.setCurrentText(conf["gemini_transcribe_model"])
        self._select_data(self.transcribe_engine, conf["transcribe_engine"])
        self._select_data(
            self.live_stt_model,
            livespeech.normalize_model(conf.get("live_stt_model")).removeprefix("models/"),
        )
        self._select_data(self.live_transcription_mode,
                          conf.get("live_transcription_mode") or "smart")
        self._select_data(self.local_stt_model,
                          conf.get("local_stt_model") or localspeech.default_model())
        self._select_data(self.local_stt_device,
                          conf.get("local_stt_device") or "auto")
        self._refresh_local_controls()
        self.cleanup_enabled.setChecked(conf["cleanup_enabled"])
        self.translate_enabled.setChecked(conf.get("translate_enabled", False))
        mode = conf.get("translate_mode", "academic")
        self.translate_mode.setCurrentIndex(1 if mode == "game" else 0)
        self.cleanup_model.setCurrentText(conf["cleanup_model"])
        self._select_data(self.cleanup_reasoning, conf["cleanup_reasoning"])
        self.cleanup_prompt.setPlainText(conf["cleanup_prompt"] or cfg.default_cleanup_prompt())
        self.file_cleanup_prompt.setPlainText(
            conf["file_cleanup_prompt"] or cfg.default_file_cleanup_prompt()
        )
        self.transcribe_prompt.setPlainText(conf["transcribe_prompt"])

        self._select_data(self.meeting_mic, conf["meeting_mic_target"], keep_missing=True)
        self._select_data(self.meeting_system, conf["meeting_system_target"], keep_missing=True)
        self.meeting_self_name.setText(conf["meeting_self_name"])
        self.meeting_other_name.setText(conf["meeting_other_name"])
        self.meeting_participants.setPlainText(conf["meeting_participants"])
        self.meeting_model.setCurrentText(conf["meeting_model"])
        self._select_data(self.meeting_stt_engine,
                          conf.get("meeting_stt_engine", "") or "")
        self._select_data(self.meeting_reasoning, conf["meeting_reasoning"])
        self._select_data(self.meeting_language, conf["meeting_language"])
        self.meeting_cleanup.setChecked(conf["meeting_cleanup"])
        self.meeting_max_minutes.setValue(max(5, int(conf["meeting_max_seconds"]) // 60))
        self.meeting_keep_audio.setChecked(conf["meeting_keep_audio"])
        self.meeting_shortcut.setCurrentText(conf["meeting_shortcut"])
        self.meeting_prompt.setPlainText(
            conf["meeting_prompt"] or cfg.default_meeting_prompt()
        )

        self.note_shortcut.setCurrentText(conf.get("note_shortcut", "") or "")
        self._select_data(self.note_stt_engine, conf.get("note_stt_engine", "") or "")
        self._select_data(self.note_language, conf.get("note_language", "") or "")
        self.note_max_seconds.setValue(max(10, int(conf.get("note_max_seconds", 600) or 600)))
        self.note_keep_audio.setChecked(bool(conf.get("note_keep_audio", False)))
        self.note_cleanup_enabled.setChecked(bool(conf.get("note_cleanup_enabled", True)))
        self.note_model.setCurrentText(conf.get("note_model") or "gemini-3.5-flash-lite")
        self._select_data(self.note_reasoning, conf.get("note_reasoning", "") or "")
        self.note_prompt.setPlainText(
            (conf.get("note_prompt", "") or "").strip() or cfg.default_note_prompt()
        )

        self.file_timestamps.setChecked(conf["file_timestamps"])
        self.file_cleanup.setChecked(conf["file_cleanup"])
        self._refresh_cleanup_all()
        self.file_path = ""

        self.shortcut.setCurrentText(conf["shortcut"])

        self.history_enabled.setChecked(bool(conf["history_enabled"]))
        self.history_limit.setEnabled(self.history_enabled.isChecked())
        self.history_limit.setValue(max(0, int(conf["history_limit"])))

        self.selection_bar_enabled.setChecked(
            bool(conf.get("selection_bar_enabled", False)))

        self._select_data(self.audio_rec_source, conf.get("audio_record_source") or "mic")
        self._select_data(self.audio_rec_format, conf.get("audio_record_format") or "wav")
        self._select_data(self.audio_rec_mic, conf["audio_record_mic_target"], keep_missing=True)
        self._select_data(self.audio_rec_system, conf["audio_record_system_target"], keep_missing=True)
        self.audio_rec_dir.setText(conf.get("audio_record_directory", "") or "")
        self.audio_record_shortcut.setCurrentText(conf.get("audio_record_shortcut", "") or "")

        self._select_screen_mode(conf.get("screen_record_mode") or "screen", refresh=False)
        self._select_data(self.screen_rec_dual_layout, conf.get("screen_record_dual_layout") or "side_by_side")
        self._select_data(self.screen_record_fps, int(conf.get("screen_record_fps", 30) or 30))
        self._select_data(self.screen_record_format, conf.get("screen_record_format") or "mp4")
        self.screen_record_include_mic.setChecked(bool(conf.get("screen_record_include_mic", True)))
        self.screen_record_include_system.setChecked(bool(conf.get("screen_record_include_system", True)))
        self.screen_record_cursor.setChecked(bool(conf.get("screen_record_cursor", True)))
        self.screen_record_countdown.setChecked(bool(conf.get("screen_record_countdown", False)))
        self.screen_record_crop_tab.setChecked(bool(conf.get("screen_record_crop_tab", True)))
        self.screen_rec_dir.setText(conf.get("screen_record_directory", "") or "")
        self.screen_record_shortcut.setCurrentText(conf.get("screen_record_shortcut", "") or "")

        self._apply_sidebar_state(bool(conf.get("sidebar_collapsed", False)))
        self._refresh_shortcut_status()
        self._refresh_note_shortcut_status()
        self._refresh_meeting_shortcut_status()
        self._refresh_record_shortcut_statuses()
        self._shortcuts_refresh()
        self._load_history()
        self.refresh_notes()
        self._load_minutes()
        self._load_audio_recordings()
        self._load_screen_recordings()
        self._load_screenshots()

    def _save(self, quiet=False):
        """Write the window to disk; True when the caller may proceed.

        Only the Save button confirms ("Ayarlar kaydedildi" + chime). The
        "start recording" path saves quietly so the take uses what is on
        screen — a failure still blocks it, loudly, through warn_box.
        """
        if getattr(self.conf, "settings_write_blocked", False) is True:
            warn_box(self, t("Error"), t(
                "WordArc could not recover the settings safely. Existing files were kept."))
            return False
        # Check before mutating settings: aliases such as Ctrl/Control and
        # Print/PrintScreen resolve to the same Windows binding.
        seen = {}
        for label, field, fallback in (
                ("Dictation", self.shortcut, "Ctrl+Space"),
                ("Quick note", self.note_shortcut, ""),
                ("Meeting", self.meeting_shortcut, ""),
                ("Screenshot", self.screenshot_shortcut, ""),
                ("Save all screens instantly", self.all_screens_shortcut, ""),
                ("Audio recording", self.audio_record_shortcut, ""),
                ("Screen recording", self.screen_record_shortcut, ""),
                ("Reading aloud", self.tts_shortcut, ""),
                ("Stop reading", self.tts_stop_shortcut, "")):
            shortcut = field.currentText().strip() or fallback
            if not shortcut:
                continue
            binding = hotkey.parse_shortcut(shortcut)
            if binding == (0, 0):
                warn_box(self, t("Error"), t(
                    "Could not parse the shortcut: {shortcut}", shortcut=shortcut))
                return False
            if binding in seen:
                warn_box(self, t("Shortcut conflict"), t(
                    "{shortcut} is assigned to both {first} and {second}.",
                    shortcut=shortcut, first=t(seen[binding]), second=t(label)))
                return False
            seen[binding] = label
        conf = self.conf
        previous_keys, save_keys_trusted = conf.stored_gemini_keys_verified()
        if not (self._gemini_keys_trusted and save_keys_trusted):
            # Both the editable list and the rollback snapshot must come
            # from complete vault reads. The legacy first slot alone can
            # look valid even while the remaining slots are unreadable.
            warn_box(self, t("Error"), t(
                "Could not read the saved API keys, so nothing was saved. "
                "Reopen Settings and try again."))
            return False
        if hasattr(conf, "data") and isinstance(conf.data, dict):
            conf_snapshot = copy.deepcopy(conf.data)
            def _restore_conf():
                conf.data.clear()
                conf.data.update(conf_snapshot)
        else:
            conf_snapshot = copy.deepcopy(dict(conf))
            def _restore_conf():
                conf.clear()
                conf.update(conf_snapshot)
        language_before = i18n.language()
        # Theme and header language apply on click and persist at once;
        # Save keeps them, it does not read them back from the buttons.
        conf["start_with_windows"] = self.start_with_windows.isChecked()
        conf["close_to_tray"] = self.close_to_tray.isChecked()
        new_ui_language = self.ui_language.currentData() or "auto"
        if new_ui_language != conf.get("ui_language"):
            conf["ui_language_explicit"] = True
        conf["ui_language"] = new_ui_language
        conf["mic_target"] = self.mic.currentData() or ""
        conf["language"] = self.language.currentData() or "auto"
        conf["duck_background_audio"] = self.duck_background.isChecked()
        conf["duck_reduction_percent"] = self.duck_reduction.value()
        conf["auto_paste"] = self.auto_paste.isChecked()
        conf["paste_shortcut"] = (self.paste_shortcut.currentText().strip()
                                      or "ctrl+v")
        conf["restore_clipboard"] = self.restore_clipboard.isChecked()
        conf["overlay_corner"] = self.corner.currentData() or "bottom-left"
        conf["screenshot_shortcut"] = self.screenshot_shortcut.currentText().strip()
        conf["all_screens_shortcut"] = self.all_screens_shortcut.currentText().strip()
        conf["tts_format"] = self.tts_format.currentData() or "opus"
        try:
            conf["tts_speed"] = float(self.tts_speed.currentData() or 0.9)
        except (TypeError, ValueError):
            conf["tts_speed"] = 0.9
        conf["tts_autoplay"] = self.tts_autoplay.isChecked()
        conf["tts_shortcut"] = self.tts_shortcut.currentText().strip()
        conf["tts_stop_shortcut"] = self.tts_stop_shortcut.currentText().strip()
        conf["screenshot_directory"] = self.screenshot_directory.text().strip()
        conf["screenshot_format"] = self.screenshot_format.currentData() or "PNG"
        conf["overlay_meter"] = self.meter_style.currentData() or "spectrum"
        conf["max_seconds"] = self.max_seconds.value()
        conf["skip_silent"] = self.skip_silent.isChecked()
        conf["silence_db"] = float(self.silence_db.value())
        conf["filter_hallucinations"] = self.filter_hallucinations.isChecked()
        conf["keep_audio"] = self.keep_audio.isChecked()

        conf["gemini_api_key"] = ""
        engine_before = (conf.get("transcribe_engine"), conf.get("local_stt_model"),
                         conf.get("local_stt_device"))
        conf["transcribe_engine"] = self.transcribe_engine.currentData() or "cloud"
        conf["live_stt_model"] = (
            self.live_stt_model.currentData()
            or livespeech.MODEL.removeprefix("models/"))
        conf["live_transcription_mode"] = (
            self.live_transcription_mode.currentData() or "smart")
        conf["local_stt_model"] = (self.local_stt_model.currentData()
                                   or localspeech.default_model())
        conf["local_stt_device"] = (self.local_stt_device.currentData()
                                    or "auto")
        if (conf.get("transcribe_engine"), conf.get("local_stt_model"),
                conf.get("local_stt_device")) != engine_before:
            # A new engine selection voids old failure verdicts.
            localspeech.reset_cuda_state(conf)
        conf["gemini_transcribe_model"] = (self.transcribe_model.currentText().strip()
                                           or cfg.DEFAULTS["gemini_transcribe_model"])

        conf["cleanup_enabled"] = self.cleanup_enabled.isChecked()
        conf["translate_enabled"] = self.translate_enabled.isChecked()
        conf["translate_mode"] = self.translate_mode.currentData() or "academic"
        conf["cleanup_model"] = self.cleanup_model.currentText().strip()
        conf["cleanup_reasoning"] = self.cleanup_reasoning.currentData() or ""

        # Store an empty prompt when it matches the default, so switching the
        # interface language also switches the prompt language.
        prompt = self.cleanup_prompt.toPlainText().strip()
        conf["cleanup_prompt"] = "" if prompt == cfg.default_cleanup_prompt() else prompt
        file_prompt = self.file_cleanup_prompt.toPlainText().strip()
        conf["file_cleanup_prompt"] = ("" if file_prompt == cfg.default_file_cleanup_prompt()
                                       else file_prompt)
        conf["transcribe_prompt"] = self.transcribe_prompt.toPlainText().strip()

        conf["meeting_mic_target"] = self.meeting_mic.currentData() or ""
        conf["meeting_system_target"] = self.meeting_system.currentData() or ""
        conf["meeting_self_name"] = self.meeting_self_name.text().strip()
        conf["meeting_other_name"] = self.meeting_other_name.text().strip()
        conf["meeting_participants"] = self.meeting_participants.toPlainText().strip()
        conf["meeting_model"] = (self.meeting_model.currentText().strip()
                                 or cfg.DEFAULTS["meeting_model"])
        conf["meeting_stt_engine"] = (self.meeting_stt_engine.currentData()
                                      or "")
        conf["meeting_reasoning"] = self.meeting_reasoning.currentData() or ""
        conf["meeting_language"] = self.meeting_language.currentData() or ""
        conf["meeting_cleanup"] = self.meeting_cleanup.isChecked()
        conf["meeting_max_seconds"] = self.meeting_max_minutes.value() * 60
        conf["meeting_keep_audio"] = self.meeting_keep_audio.isChecked()
        conf["meeting_shortcut"] = self.meeting_shortcut.currentText().strip()
        meeting_prompt = self.meeting_prompt.toPlainText().strip()
        conf["meeting_prompt"] = ("" if meeting_prompt == cfg.default_meeting_prompt()
                                  else meeting_prompt)

        conf["note_shortcut"] = self.note_shortcut.currentText().strip()
        conf["note_stt_engine"] = self.note_stt_engine.currentData() or ""
        conf["note_language"] = self.note_language.currentData() or ""
        conf["note_max_seconds"] = self.note_max_seconds.value()
        conf["note_keep_audio"] = self.note_keep_audio.isChecked()
        conf["note_cleanup_enabled"] = self.note_cleanup_enabled.isChecked()
        conf["note_model"] = self.note_model.currentText().strip() or "gemini-3.5-flash-lite"
        conf["note_reasoning"] = self.note_reasoning.currentData() or ""
        note_prompt = self.note_prompt.toPlainText().strip()
        conf["note_prompt"] = ("" if note_prompt == cfg.default_note_prompt()
                               else note_prompt)

        conf["file_timestamps"] = self.file_timestamps.isChecked()
        conf["file_cleanup"] = self.file_cleanup.isChecked()

        conf["shortcut"] = self.shortcut.currentText().strip() or "Ctrl+Space"
        conf["history_enabled"] = self.history_enabled.isChecked()
        conf["history_limit"] = self.history_limit.value()
        conf["selection_bar_enabled"] = self.selection_bar_enabled.isChecked()

        conf["audio_record_source"] = self.audio_rec_source.currentData() or "mic"
        conf["audio_record_mic_target"] = self.audio_rec_mic.currentData() or ""
        conf["audio_record_system_target"] = self.audio_rec_system.currentData() or ""
        conf["audio_record_format"] = self.audio_rec_format.currentData() or "wav"
        conf["audio_record_directory"] = self.audio_rec_dir.text().strip()
        conf["audio_record_shortcut"] = self.audio_record_shortcut.currentText().strip()

        conf["screen_record_mode"] = self._screen_rec_mode
        conf["screen_record_dual_layout"] = self.screen_rec_dual_layout.currentData() or "side_by_side"
        conf["screen_record_fps"] = int(self.screen_record_fps.currentData() or 30)
        conf["screen_record_format"] = self.screen_record_format.currentData() or "mp4"
        conf["screen_record_include_mic"] = self.screen_record_include_mic.isChecked()
        conf["screen_record_include_system"] = self.screen_record_include_system.isChecked()
        conf["screen_record_cursor"] = self.screen_record_cursor.isChecked()
        conf["screen_record_countdown"] = self.screen_record_countdown.isChecked()
        conf["screen_record_crop_tab"] = self.screen_record_crop_tab.isChecked()
        conf["screen_record_directory"] = self.screen_rec_dir.text().strip()
        conf["screen_record_shortcut"] = self.screen_record_shortcut.currentText().strip()
        startup_changed = conf["start_with_windows"] != self._loaded_startup
        if startup_changed:
            try:
                startup.set_enabled(conf["start_with_windows"])
            except startup.StartupError as exc:
                _restore_conf()
                warn_box(self, t("Error"), str(exc))
                return False

        def _restore_startup():
            if startup_changed:
                try:
                    startup.set_enabled(self._loaded_startup)
                except startup.StartupError as exc:
                    logging.getLogger(__name__).warning("Could not restore startup: %s", exc)

        try:
            cfg.credential_store.write_all(self._gemini_keys)
        except cfg.credential_store.CredentialError as exc:
            _restore_conf()
            _restore_startup()
            warn_box(self, t("Error"), str(exc))
            return
        # If the key ring changed the stamps are trimmed/extended per slot.
        conf["gemini_last_used"] = conf.rotation_stamps(len(self._gemini_keys))
        conf["gemini_labels"] = list(self._gemini_labels)
        try:
            conf.save()
        except OSError as exc:
            _restore_conf()
            _restore_startup()
            try:
                cfg.credential_store.write_all(previous_keys)
            except cfg.credential_store.CredentialError:
                pass
            warn_box(self, t("Error"), str(exc))
            return
        self._loaded_startup = conf["start_with_windows"]
        # A lowered limit should bite now, not on the next dictation.
        # The trim and the repaint run only when rows were actually
        # dropped, so an unchanged save touches neither disk nor list.
        history_limit = conf["history_limit"]
        if conf["history_enabled"] and history_limit:
            try:
                dropped = cfg.trim_history(history_limit)
            except OSError as exc:
                print(f"wordarc: could not trim the history ({exc})")
            else:
                if dropped:
                    self._load_history()
        self.shortcut.setCurrentText(conf["shortcut"])
        self.applied.emit()
        self._apply_sidebar_state(bool(conf.get("sidebar_collapsed", False)))
        self._refresh_shortcut_status()
        self._refresh_note_shortcut_status()
        self._refresh_meeting_shortcut_status()
        self._refresh_record_shortcut_statuses()
        self._shortcuts_refresh()
        if i18n.language() != language_before:
            # The box on the Settings tab changes the language the same way the
            # header button does: the window is rebuilt in it, so the window is
            # never left standing in one language while the tray menu and the
            # dialogs speak the other. A turn later, because a save can be only
            # the first half of a click — "start recording" saves first — and
            # this window is replaced by the rebuild.
            QTimer.singleShot(0, self.language_changed.emit)
            return True
        if not quiet:
            self._confirm_saved()
        return True

    def _confirm_saved(self):
        """Say the settings are in without taking the window over."""
        self.save_banner.show_saved(t("Settings saved"))
        sounds.play(sounds.SAVED)

    def resizeEvent(self, event):
        if hasattr(self, "brand_name_label"):
            narrow = self.width() < 800
            self.brand_name_label.setText(BRAND.name if narrow else f"{BRAND.name} v{BRAND.version}")
            self.header_lang.setMinimumWidth(70 if narrow else 96)
            self.header_theme.setMinimumWidth(70 if narrow else 96)
        super().resizeEvent(event)
        # The banner is not in the layout, so it has to be told where the
        # window's new edges are. The window is resized once before the banner
        # exists.
        banner = getattr(self, "save_banner", None)
        if banner is not None and banner.isVisible():
            banner.place()
        self._reflow_navigation()
        # Fonts, stylesheets and polish settle after the resize is handled;
        # one deferred pass re-measures with everything settled. Guarded:
        # the deferred run must not queue another.
        if not getattr(self, "_reflow_queued", False):
            self._reflow_queued = True
            QTimer.singleShot(0, self._finish_reflow)

    def _finish_reflow(self):
        self._reflow_queued = False
        if self.isVisible():
            self._reflow_navigation()

    @staticmethod
    def _rail_width(rail):
        """Widest row text plus icon and frame: rows must never elide.

        Measured from the live font after polish, not from the column
        hint, which sizes for the icon alone and starves translated
        titles. Runs at build (per language) and on every resize.
        """
        rail.ensurePolished()
        metrics = rail.fontMetrics()
        width = max((metrics.horizontalAdvance(rail.item(row).text())
                     for row in range(rail.count())), default=0)
        group_width = max((metrics.horizontalAdvance(str(rail.item(row).data(_NavGroupDelegate.GROUP_ROLE) or "").upper())
                           for row in range(rail.count())), default=0)
        icon = rail.item(0).icon() if rail.count() else None
        if icon is not None and not icon.isNull():
            width += max(rail.iconSize().width(), 16)
        return max(width + 52, group_width + 32)

    def _reflow_navigation(self):
        """Slim rails on narrow windows, full rails otherwise.

        The arrangement never changes — only the fixed dimension does — so
        keyboard focus and tab order survive. The tool rail always shows
        every entry with no scrolling; the longer section rail scrolls.
        Only widths are touched: moving widgets between layouts on every
        resize is churn the window does not need.
        """
        if not hasattr(self, "_nav_layout"):
            return
        narrow = self.width() < 720
        rail, layout, target = (getattr(self, "nav", None),
                                self._nav_layout, self.pages)
        if rail is not None and layout is not None and target is not None:
            if getattr(self, "_sidebar_collapsed", False):
                w = 56
                rail.setMinimumWidth(w)
                rail.setMaximumWidth(w)
                rail.setIconSize(QSize(18, 18))
                rail.setMinimumHeight(0)
                rail.setMaximumHeight(16777215)
                rail.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
                if hasattr(self, "sidebar_container"):
                    self.sidebar_container.setMinimumWidth(w)
                    self.sidebar_container.setMaximumWidth(w)
            elif narrow:
                rail.setSizeAdjustPolicy(
                    QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
                rail.setIconSize(QSize(16, 16))
                # Row rectangles fill the viewport, so using their width
                # here would grow the rail each time it is reflowed.
                margins = rail.contentsMargins()
                viewport_margins = rail.viewportMargins()
                chrome_w = (margins.left() + margins.right()
                            + viewport_margins.left() + viewport_margins.right())
                content_w = max(self._rail_width(rail),
                                rail.sizeHintForColumn(0) + chrome_w + 2)
                content_h = rail.content_height()
                rail.setMinimumWidth(content_w)
                rail.setMaximumWidth(content_w)
                rail.setMinimumHeight(content_h)
                rail.setMaximumHeight(content_h)
                if hasattr(self, "sidebar_container"):
                    self.sidebar_container.setMinimumWidth(content_w)
                    self.sidebar_container.setMaximumWidth(content_w)
                # A stale scroll position from before the list stopped
                # scrolling would strand rows out of view with no way
                # back; the only valid position is the top.
                rail.verticalScrollBar().setValue(0)
                rail.setVerticalScrollBarPolicy(
                    Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            else:
                width = self._rail_width(rail)
                rail.setMaximumWidth(max(190, width))
                rail.setMinimumWidth(width)
                rail.setIconSize(getattr(self, "_nav_icon_size",
                                         QSize(16, 16)))
                rail.setMinimumHeight(0)
                rail.setMaximumHeight(16777215)
                rail.setSizeAdjustPolicy(
                    QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
                rail.setVerticalScrollBarPolicy(
                    Qt.ScrollBarPolicy.ScrollBarAsNeeded)
                if hasattr(self, "sidebar_container"):
                    self.sidebar_container.setMinimumWidth(width)
                    self.sidebar_container.setMaximumWidth(max(190, width))
        self._reflow_settings(self.width() < 900)

    def _reflow_settings(self, narrow):
        """Narrow settings trade the section rail for a compact picker."""
        combo = getattr(self, "settings_section_combo", None)
        section_list = getattr(self, "settings_section_list", None)
        if combo is None or section_list is None:
            return
        combo.setVisible(narrow)
        section_list.setVisible(not narrow)

    @staticmethod
    def _select_data(combo, value, *, keep_missing=False):
        index = combo.findData(value)
        # Migrate the old plain-name setting to the new host-aware target.
        if index < 0 and value and not str(value).startswith(audio.DEVICE_TARGET_PREFIX):
            suffix = f":{value}".casefold()
            for candidate in range(combo.count()):
                data = str(combo.itemData(candidate) or "")
                if data.casefold().endswith(suffix):
                    index = candidate
                    break
        # A saved target can name a copy the list no longer shows: the
        # microphone box keeps one row per device, so the MME/DirectSound
        # copies were merged into the best one.
        if index < 0 and str(value).startswith(audio.DEVICE_TARGET_PREFIX):
            wanted = str(value)[len(audio.DEVICE_TARGET_PREFIX):].split(":", 1)[-1]
            for candidate in range(combo.count()):
                data = str(combo.itemData(candidate) or "")
                if not data.startswith(audio.DEVICE_TARGET_PREFIX):
                    continue
                listed = data[len(audio.DEVICE_TARGET_PREFIX):].split(":", 1)[-1]
                if audio.same_device_name(wanted, listed):
                    index = candidate
                    break
        if index < 0 and keep_missing and value:
            name = str(value)
            if name.startswith(audio.DEVICE_TARGET_PREFIX):
                name = name[len(audio.DEVICE_TARGET_PREFIX):].split(":", 1)[-1]
            index = combo.count()
            combo.addItem(f"{t('Unavailable')}: {' '.join(name.split())}", value)
        combo.setCurrentIndex(index if index >= 0 else 0)

    # What the drop-down needs beside the text itself: the item padding, the
    # list's own padding, its frame and the scroll bar.
    DEVICE_POPUP_PADDING = 46

    @staticmethod
    def _device_label(label):
        """One readable line: driver-supplied names can carry line breaks."""
        return " ".join(str(label).split())

    @classmethod
    def _widen_device_popup(cls, combo):
        """Let the drop-down show device names whole instead of clipped.

        The list opens as wide as its longest entry, so no name needs the
        ellipsis a fixed-width list ends them all with. It stays capped to the
        screen: a Bluetooth hands-free entry can run twice the window wide,
        and a list that runs off the screen helps nobody.
        """
        metrics = QFontMetrics(combo.font())
        widest = max((metrics.horizontalAdvance(combo.itemText(index))
                      for index in range(combo.count())), default=0)
        if not widest:
            return
        screen = combo.screen() or QGuiApplication.primaryScreen()
        limit = 900
        if screen is not None:
            limit = max(320, screen.availableGeometry().width() - 80)
        combo.view().setMinimumWidth(
            min(widest + cls.DEVICE_POPUP_PADDING, limit))

    @classmethod
    def _fill_device_combo(cls, combo, items, default_label, selected):
        """Refill a device box with the names as they are, not cut short.

        Items are (target, label) or (target, label, connection). The third
        field, when there is one, is what the card row draws under the name —
        without it a device list says the same thing twice and takes twice the
        room.
        """
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(default_label, "")
        subs = [(0, "")]
        for item in items:
            target, label = item[0], item[1]
            connection = item[2] if len(item) > 2 else ""
            display = cls._device_label(label)
            combo.addItem(display, target)
            combo.setItemData(combo.count() - 1, display,
                              Qt.ItemDataRole.ToolTipRole)
            subs.append((combo.count() - 1,
                         t(CONNECTION_LABELS[connection]) if connection
                         else ""))
        combo._cards_if_long(subs)
        cls._select_data(combo, selected, keep_missing=True)
        cls._widen_device_popup(combo)
        combo.blockSignals(False)

    def _refresh_audio_devices(self, *_):
        """Rescan hot-plugged devices while preserving current selections."""
        # PortAudio only reports what it saw when it started; restarting the
        # library is what makes a device connected later show up here. The
        # rescan can also fail — a device pulled mid-query, a library left in
        # a bad state — and this runs while the window is being built, so a
        # failure leaves the boxes exactly as they are instead of taking the
        # window down with it.
        try:
            audio.refresh_devices()
            sources = audio.describe_sources()
            monitors = audio.describe_monitors()
        except Exception as exc:
            logging.getLogger("wordarc.ui").warning(
                "audio device rescan failed: %s", exc)
            sources = monitors = None
        for combo, default_label, rows in (
                (getattr(self, "mic", None), t("Default microphone"), sources),
                (getattr(self, "meeting_mic", None), t("Same as dictation"), sources),
                (getattr(self, "meeting_system", None), t("Current output"), monitors),
                (getattr(self, "audio_rec_mic", None), t("Default microphone"), sources),
                (getattr(self, "audio_rec_system", None), t("Current output"), monitors)):
            if combo is None:
                continue
            if rows is None:
                # Nothing could be read this time: a box that has not been
                # filled yet still says what it means rather than standing
                # empty, and a filled one keeps the selection it has.
                if not combo.count():
                    combo.addItem(default_label, "")
                continue
            selected = combo.currentData() if combo.count() else ""
            self._fill_device_combo(combo, rows, default_label, selected)

    # ---- api helpers -----------------------------------------------------

    @staticmethod
    def _masked_key(key):
        suffix = key[-4:] if len(key) >= 4 else "••••"
        return f"••••••••{suffix}"

    def showEvent(self, event):
        super().showEvent(event)
        # Jobs run independently of the window; the list re-reads the saved
        # stamps on every open and is refreshed by the tick while it stays open.
        if getattr(self, "_gemini_keys", None) is not None:
            self._refresh_gemini_keys()
        self._usage_timer.start(5000)

    def hideEvent(self, event):
        super().hideEvent(event)
        self._usage_timer.stop()

    def _on_usage_tick(self):
        if getattr(self, "_gemini_keys", None) is not None \
                and self._gemini_testing is None:
            self._refresh_gemini_keys(usage_only=True)

    @staticmethod
    def _format_last_used(stamp):
        try:
            when = datetime.fromisoformat(stamp)
        except (TypeError, ValueError):
            return stamp
        return when.strftime("%d.%m.%Y %H:%M:%S")

    def _gemini_key_card(self, index, key, label, stamp, today, total):
        """One framed card for a key: status, masked value, use, actions."""
        card = QGroupBox()
        card.setObjectName("keyCard")
        body = QVBoxLayout(card)
        body.setSpacing(4)
        body.setContentsMargins(12, 8, 12, 8)
        header = QHBoxLayout()
        header.setSpacing(8)
        dot = QLabel("●")
        colors = theme.palette()
        dot.setStyleSheet(
            f"color: {colors.success};" if stamp else f"color: {colors.muted};")
        title = QLabel(label or f"API {index + 1}")
        title.setObjectName("keyChip")
        masked = QLabel(self._masked_key(key))
        masked.setFont(QFont("Consolas"))
        header.addWidget(dot)
        header.addWidget(title)
        header.addWidget(masked)
        header.addStretch(1)
        buttons = {}
        test_button = QPushButton(t("Test"))
        test_button.clicked.connect(
            lambda _checked=False, row=index: self._test_gemini(row))
        edit_button = QPushButton(t("Edit"))
        edit_button.clicked.connect(
            lambda _checked=False, row=index: self._edit_gemini_key(row))
        remove_button = QPushButton(t("Remove"))
        remove_button.setObjectName("dangerButton")
        remove_button.clicked.connect(
            lambda _checked=False, row=index: self._remove_gemini_key(row))
        up_button = QPushButton("↑")
        up_button.setToolTip(t("Move up"))
        up_button.clicked.connect(
            lambda _checked=False, row=index: self._move_gemini_key(row, -1))
        down_button = QPushButton("↓")
        down_button.setToolTip(t("Move down"))
        down_button.clicked.connect(
            lambda _checked=False, row=index: self._move_gemini_key(row, +1))
        for button in (test_button, edit_button, remove_button,
                       up_button, down_button):
            header.addWidget(button)
        buttons["test"] = test_button
        buttons["up"] = up_button
        buttons["down"] = down_button
        self._gemini_card_buttons[index] = buttons
        body.addLayout(header)
        if stamp:
            usage = t("last used: {when}",
                      when=self._format_last_used(stamp))
        else:
            usage = t("not used yet")
        sub = QLabel(
            f"{usage}  •  {t('Today: {count}', count=today)}"
            f"  •  {t('Total: {count}', count=total)}")
        sub.setObjectName("muted")
        sub.setWordWrap(True)
        body.addWidget(sub)
        tested = self._gemini_test_results.get(index)
        if tested is not None:
            ok, message = tested
            verdict = QLabel(("✓ " if ok else "✗ ") + message)
            verdict.setObjectName("muted")
            verdict.setWordWrap(True)
            body.addWidget(verdict)
        return card

    def _refresh_gemini_keys(self, selected=None, *, usage_only=False):
        count = len(self._gemini_keys)
        daily, totals = self.conf.usage_counts(count)
        stamps = self.conf.rotation_stamps(count)
        usage = (tuple(daily), tuple(totals), tuple(stamps))
        if usage_only and getattr(self, "_displayed_usage", None) == usage:
            return
        self._displayed_usage = usage
        if selected is None:
            selected = getattr(self, "_gemini_selected", 0)
        self._gemini_selected = selected
        while self.gemini_cards_layout.count():
            item = self.gemini_cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None and widget is not self.gemini_empty_label:
                widget.deleteLater()
        self._gemini_card_buttons = {}
        self.gemini_today_value.setText(str(sum(daily)))
        self.gemini_total_value.setText(str(sum(totals)))
        self.gemini_empty_label.setVisible(not self._gemini_keys)
        labels = (list(getattr(self, "_gemini_labels", []) or [])
                  + [""] * len(self._gemini_keys))[:len(self._gemini_keys)]
        self._gemini_labels = labels
        for index, key in enumerate(self._gemini_keys):
            self.gemini_cards_layout.addWidget(self._gemini_key_card(
                index, key, labels[index], stamps[index],
                daily[index], totals[index]))
        self._refresh_gemini_key_buttons()

    def _refresh_gemini_key_buttons(self, *_):
        if hasattr(self, "gemini_add_button"):
            can_add = (
                len(self._gemini_keys) < cfg.credential_store.MAX_GEMINI_KEYS
                if hasattr(cfg.credential_store, "MAX_GEMINI_KEYS") else
                len(self._gemini_keys) < 5
            )
            self.gemini_add_button.setEnabled(can_add)
        last = len(self._gemini_keys) - 1
        for index, buttons in self._gemini_card_buttons.items():
            buttons["test"].setEnabled(self._gemini_testing is None)
            buttons["up"].setEnabled(index > 0)
            buttons["down"].setEnabled(index < last)

    def _toggle_gemini_key_echo(self, visible):
        self.gemini_key_input.setEchoMode(
            QLineEdit.EchoMode.Normal if visible
            else QLineEdit.EchoMode.Password
        )
        self.gemini_key_toggle.setText(t("Hide") if visible else t("Show"))

    def _clear_gemini_editor_error(self, *_):
        if hasattr(self, "gemini_editor_error"):
            self.gemini_editor_error.hide()
            self.gemini_editor_error.clear()

    def _open_gemini_editor(self, row=None):
        """Open the inline key form for adding (row=None) or editing (row=int)."""
        self._gemini_editor_index = row
        editing = row is not None and 0 <= row < len(self._gemini_keys)
        slot_num = (row + 1) if editing else (len(self._gemini_keys) + 1)
        self.gemini_editor_title.setText(
            t("Edit API") if editing else t("New API key"))
        self.gemini_editor_submit.setText(t("OK") if editing else t("Add"))
        self.gemini_label_hint.setText(
            t("Leave empty to show as API {number}.", number=slot_num))
        self.gemini_key_toggle.setChecked(False)
        self._clear_gemini_editor_error()
        if editing:
            self.gemini_key_input.setText(self._gemini_keys[row])
            self.gemini_label_input.setText(self._gemini_labels[row])
        else:
            self.gemini_key_input.clear()
            self.gemini_label_input.clear()
        self.gemini_editor_panel.show()
        if hasattr(self, "_gemini_add_row"):
            self._gemini_add_row.hide()
        self.gemini_key_input.setFocus()
        self.gemini_key_input.selectAll()
        self._refresh_settings_scroll_extent()

    def _close_gemini_editor(self):
        self._gemini_editor_index = None
        if hasattr(self, "gemini_key_toggle"):
            self.gemini_key_toggle.setChecked(False)
        if hasattr(self, "gemini_key_input"):
            self.gemini_key_input.clear()
        if hasattr(self, "gemini_label_input"):
            self.gemini_label_input.clear()
        self._clear_gemini_editor_error()
        if hasattr(self, "gemini_editor_panel"):
            self.gemini_editor_panel.hide()
        if hasattr(self, "_gemini_add_row"):
            self._gemini_add_row.show()
        self._refresh_settings_scroll_extent()

    def _refresh_settings_scroll_extent(self):
        scroller = getattr(self, "_settings_scroller", None)
        if scroller is not None:
            content = scroller.widget()
            if content is not None and content.layout() is not None:
                content.layout().invalidate()
                content.layout().activate()
                content.setMinimumHeight(content.layout().minimumSize().height())
            QCoreApplication.postEvent(scroller, QEvent(QEvent.Type.LayoutRequest))

    def _commit_gemini_editor(self):
        key = self.gemini_key_input.text().strip()
        label = self.gemini_label_input.text().strip()
        row = self._gemini_editor_index
        if not key:
            self.gemini_editor_error.setText(t("Enter a Gemini API key."))
            self.gemini_editor_error.show()
            self.gemini_key_input.setFocus()
            return
        if row is None:
            if len(self._gemini_keys) >= 5:
                self._close_gemini_editor()
                return
            if key in self._gemini_keys:
                self.gemini_editor_error.setText(t("This API key is already listed."))
                self.gemini_editor_error.show()
                self.gemini_key_input.setFocus()
                return
            self._gemini_keys.append(key)
            self._gemini_labels.append(label)
            self._gemini_test_results = {}
            self._close_gemini_editor()
            self._refresh_gemini_keys(len(self._gemini_keys) - 1)
            return
        if not 0 <= row < len(self._gemini_keys):
            self._close_gemini_editor()
            return
        if key in self._gemini_keys and key != self._gemini_keys[row]:
            self.gemini_editor_error.setText(t("This API key is already listed."))
            self.gemini_editor_error.show()
            self.gemini_key_input.setFocus()
            return
        self._gemini_keys[row] = key
        self._gemini_labels[row] = label
        self._gemini_test_results.pop(row, None)
        self._close_gemini_editor()
        self._refresh_gemini_keys(row)

    def _key_dialog(self, title, value="", label=""):
        """Styled key + optional label dialog (kept for programmatic callers/tests)."""
        from PyQt6.QtWidgets import QDialogButtonBox
        dialog = QDialog(self)
        dialog.setWindowTitle(t(title))
        dialog.setMinimumWidth(480)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        layout.addWidget(QLabel(t("Gemini API key")))
        key_row = QHBoxLayout()
        key_row.setSpacing(6)
        dialog.key_edit = QLineEdit(value)
        dialog.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        dialog.key_edit.setPlaceholderText("AIza...")
        toggle = QPushButton(t("Show"))
        toggle.setCheckable(True)
        toggle.toggled.connect(lambda on: (
            dialog.key_edit.setEchoMode(
                QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password),
            toggle.setText(t("Hide") if on else t("Show")),
        ))
        key_row.addWidget(dialog.key_edit, 1)
        key_row.addWidget(toggle)
        layout.addLayout(key_row)
        layout.addWidget(QLabel(t("API label (optional)")))
        dialog.label_edit = QLineEdit(label)
        dialog.label_edit.setPlaceholderText(t("e.g. Office, Backup 1"))
        layout.addWidget(dialog.label_edit)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel)
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok_btn.setText(t("OK"))
        ok_btn.setObjectName("primaryButton")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t("Cancel"))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        return dialog

    def _prompt_gemini_key(self, title, value="", label=""):
        dialog = self._key_dialog(title, value, label)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return "", ""
        return dialog.key_edit.text().strip(), dialog.label_edit.text().strip()

    def _add_gemini_key(self):
        if len(self._gemini_keys) >= 5:
            return
        # Honour patched _prompt_gemini_key in tests while using the inline
        # form panel interactively.
        if type(self)._prompt_gemini_key is not SettingsWindow._prompt_gemini_key \
                or "_prompt_gemini_key" in self.__dict__:
            key, label = self._prompt_gemini_key("Add API")
            if not key:
                return
            if key in self._gemini_keys:
                warn_box(self, t("Error"), t("This API key is already listed."))
                return
            self._gemini_keys.append(key)
            self._gemini_labels.append(label)
            self._gemini_test_results = {}
            self._refresh_gemini_keys(len(self._gemini_keys) - 1)
            return
        self._open_gemini_editor(None)

    def _edit_gemini_key(self, index=None):
        row = self._gemini_selected if index is None else index
        if not 0 <= row < len(self._gemini_keys):
            return
        if type(self)._prompt_gemini_key is not SettingsWindow._prompt_gemini_key \
                or "_prompt_gemini_key" in self.__dict__:
            key, label = self._prompt_gemini_key(
                "Edit API", self._gemini_keys[row], self._gemini_labels[row])
            if not key:
                return
            if key in self._gemini_keys and key != self._gemini_keys[row]:
                warn_box(self, t("Error"), t("This API key is already listed."))
                return
            self._gemini_keys[row] = key
            self._gemini_labels[row] = label
            self._gemini_test_results.pop(row, None)
            self._refresh_gemini_keys(row)
            return
        self._open_gemini_editor(row)

    def _remove_gemini_key(self, index=None):
        row = self._gemini_selected if index is None else index
        if 0 <= row < len(self._gemini_keys):
            if getattr(self, "_gemini_editor_index", None) is not None:
                self._close_gemini_editor()
            self._gemini_keys.pop(row)
            self._gemini_labels.pop(row)
            self._gemini_test_results = {}
            self._refresh_gemini_keys(min(row, len(self._gemini_keys) - 1))

    def _move_gemini_key(self, index_or_offset, offset=None):
        if offset is None:
            row = self._gemini_selected
            step = index_or_offset
        else:
            row, step = index_or_offset, offset
        target = row + step
        if not (0 <= row < len(self._gemini_keys)
                and 0 <= target < len(self._gemini_keys)):
            return
        if getattr(self, "_gemini_editor_index", None) is not None:
            self._close_gemini_editor()
        self._gemini_keys[row], self._gemini_keys[target] = (
            self._gemini_keys[target], self._gemini_keys[row]
        )
        self._gemini_labels[row], self._gemini_labels[target] = (
            self._gemini_labels[target], self._gemini_labels[row]
        )
        self._gemini_test_results = {}
        self._refresh_gemini_keys(target)

    def _gemini_runtime_keys(self):
        return list(self._gemini_keys) or self.conf.gemini_keys()

    def _deliver(self, name, *args):
        """Hand a worker thread's result back to this window, if it is still here.

        A language change frees the old window a turn later, and a thread it
        started may still be fetching or downloading: reaching for the signal on
        a deleted window raises, the thread dies with a traceback nobody reads,
        and the download it was running is cut off with it.
        """
        try:
            getattr(self, name).emit(*args)
        except RuntimeError:
            pass

    def _load_transcribe_models(self):
        self.refresh_transcribe_models.setEnabled(False)
        self.transcribe_status.setText(t("Fetching model list…"))
        keys = self._gemini_runtime_keys()

        def work():
            try:
                models = api.GeminiClient(keys).list_models()
                self._deliver("_transcribe_models_loaded", models, "")
            except api.ApiError as exc:
                self._deliver("_transcribe_models_loaded", [], str(exc))

        threading.Thread(target=work, daemon=True).start()

    def _on_transcribe_models_loaded(self, models, error):
        self.refresh_transcribe_models.setEnabled(True)
        if error:
            self.transcribe_status.setText(t("Could not fetch the list: {error}", error=error))
            return
        current = self.transcribe_model.currentText()
        self.transcribe_model.clear()
        self.transcribe_model.addItems(models)
        self.transcribe_model.setCurrentText(current)
        self.transcribe_status.setText(t("{count} models loaded.", count=len(models)))

    def _load_models(self):
        self.refresh_models.setEnabled(False)
        self.models_label.setText(t("Fetching model list…"))
        keys = self._gemini_runtime_keys()

        def work():
            try:
                self._deliver("_models_loaded", api.GeminiClient(keys).list_models(), "")
            except api.ApiError as exc:
                self._deliver("_models_loaded", [], str(exc))

        threading.Thread(target=work, daemon=True).start()

    def _on_models_loaded(self, models, error):
        self.refresh_models.setEnabled(True)
        if error:
            self.models_label.setText(t("Could not fetch the list: {error}", error=error))
            return
        for combo in (self.cleanup_model, self.meeting_model):
            current = combo.currentText()
            combo.clear()
            combo.addItems(models)
            combo.setCurrentText(current)
        self.models_label.setText(t("{count} models loaded.", count=len(models)))

    def _test_gemini(self, index=None):
        row = self._gemini_selected if index is None else index
        if 0 <= row < len(self._gemini_keys):
            key = self._gemini_keys[row]
        else:
            runtime = self.conf.gemini_keys()
            key = runtime[0] if runtime else ""
        if not key:
            return
        self._gemini_testing = row
        self._refresh_gemini_key_buttons()
        self.gemini_test_label.setText(t("Trying…"))

        def work():
            try:
                models = api.gemini_models(key)
                self._deliver(
                    "_test_done", row, True,
                    t("Connection works. {count} models visible.", count=len(models)))
            except api.ApiError as exc:
                self._deliver("_test_done", row, False, str(exc))

        threading.Thread(target=work, daemon=True).start()

    def _on_test_done(self, row, ok, message):
        self._gemini_testing = None
        self._gemini_test_results[row] = (ok, message)
        self._refresh_gemini_keys()
        self.gemini_test_label.setText(("✓ " if ok else "✗ ") + message)

    # ---- audio file ------------------------------------------------------

    def _choose_file(self):
        try:
            cfg.RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
            start = str(cfg.RECORDINGS_DIR)
        except OSError:
            start = os.path.expanduser("~")
        path, _ = QFileDialog.getOpenFileName(
            self, t("Select an audio file"), start,
            f"{t('Audio and video files')} ({AUDIO_FILTER});;{t('All files')} (*)",
        )
        if path:
            self._select_file(path)

    def _select_file(self, path):
        if self.transcriber.busy:
            self.file_status.setText(t("A file is already being transcribed. Please wait."))
            self.file_workspace.selector.setCurrentIndex(1)
            return False
        if not os.path.isfile(path):
            self.file_status.setText(t("The selected file no longer exists."))
            self.file_workspace.selector.setCurrentIndex(1)
            return False
        self.file_path = str(path)
        self.file_label.setText(os.path.basename(path))
        self.file_label.setToolTip(str(path))
        self.conf["file_last_dir"] = os.path.dirname(path)
        self.file_status.clear()
        self.file_workspace.selector.setCurrentIndex(1)
        return True

    def transcribe_recovered(self, path):
        if not self.navigate_to("audio_file") or not self._select_file(path):
            return False
        return self._run_file()

    def _run_file(self):
        if not getattr(self, "file_path", "") or self.transcriber.busy:
            return False
        if not os.path.isfile(self.file_path):
            self.file_status.setText(
                t("Failed: {error}", error=t("The selected file no longer exists.")))
            return False
        self.file_output.clear()
        self.file_segments = []
        self.file_save_srt.setEnabled(False)
        self.file_run.setEnabled(False)
        self.file_stop.setEnabled(True)
        self.transcriber.start(
            self.file_path,
            self.file_timestamps.isChecked(),
            self.file_cleanup.isChecked(),
        )
        return True

    def _on_file_progress(self, message):
        self.file_status.setText(message)
        if message == t("Stopped."):
            self._file_idle()

    def _on_file_finished(self, text, segments):
        self.file_output.setPlainText(text)
        self.file_segments = segments
        self.file_save_srt.setEnabled(self._has_timestamped_lines(text))
        self.file_status.setText(t("Done: {chars} characters.", chars=len(text)))
        self._file_idle()

    def _on_file_failed(self, error):
        self.file_status.setText(t("Failed: {error}", error=error))
        self._file_idle()

    def _file_idle(self):
        self.file_run.setEnabled(True)
        self.file_stop.setEnabled(False)

    @staticmethod
    def _has_timestamped_lines(text):
        return any(
            filetranscribe.STAMP_RE.match(line.strip())
            for line in (text or "").splitlines()
        )

    def closeEvent(self, event):
        self._flush_note_edit()
        if hasattr(self, "_note_dialog") and self._note_dialog.isVisible():
            self._note_dialog.hide()
        self._download_stop.set()
        self._close_all_tool_drawers()
        if self._engine_scan_dialog is not None:
            self._engine_scan_dialog.close()
        # Remember the size for the next opening (clamped there): a size
        # the user set survives restarts and monitor switches.
        try:
            if not self.isMaximized() and not self.isFullScreen():
                size = self.size()
                if size.width() > 0 and size.height() > 0:
                    self.conf["settings_size"] = [size.width(), size.height()]
                    self.conf.save()
        except (OSError, RuntimeError, AttributeError):
            pass
        # Closing mid-transcription used to kill the whole app: the worker
        # thread kept emitting on the deleted transcriber child. Ask it to
        # stop; the daemon thread dies on its own, the window closes now.
        try:
            if getattr(self, "transcriber", None) is not None and self.transcriber.busy:
                self.transcriber.stop()
        except (RuntimeError, AttributeError):
            pass
        for signal, slot in (
            (getattr(getattr(self, "transcriber", None), "detailed_progress", None),
             self.activity_bar.update_job),
            (getattr(getattr(self, "cuda_recovery", None), "changed", None),
             self._cuda_changed),
            (getattr(getattr(self, "meetings", None), "progress", None),
             self._on_minutes_progress),
            (getattr(getattr(self, "meetings", None), "detailed_progress", None),
             self._on_minutes_detail),
            (getattr(getattr(self, "meetings", None), "finished", None),
             self._on_minutes_finished),
            (getattr(getattr(self, "meetings", None), "failed", None),
             self._on_minutes_failed),
        ):
            if signal is not None:
                try:
                    signal.disconnect(slot)
                except (TypeError, RuntimeError):
                    pass
        tts = getattr(self, "tts", None)
        if tts is not None:
            for signal, slot in (
                (tts.progress, self.speak_status.setText),
                (getattr(tts, "detailed_progress", None), self.activity_bar.update_job),
                (tts.finished, self._on_speak_done),
                (tts.failed, self._on_speak_failed),
            ):
                try:
                    signal.disconnect(slot)
                except (TypeError, RuntimeError):
                    pass
            if getattr(self, "_owns_tts", False):
                try:
                    if tts.busy:
                        tts.stop()
                except (RuntimeError, AttributeError):
                    pass
        super().closeEvent(event)

    def _save_transcript(self):
        self._write_transcript(self.file_output.toPlainText(), ".txt",
                               f"{t('Text files')} (*.txt)")

    def _save_subtitles(self):
        srt = filetranscribe.to_srt(self.file_output.toPlainText(),
                                    getattr(self, "file_segments", []))
        if not srt:
            self.file_status.setText(t("No timestamped lines to turn into subtitles."))
            return
        self._write_transcript(srt, ".srt", f"{t('Subtitle files')} (*.srt)")

    def _write_transcript(self, text, suffix, file_filter):
        if not text:
            return
        base = os.path.splitext(os.path.basename(getattr(self, "file_path", "")))[0]
        start = os.path.join(self.conf["file_last_dir"] or os.path.expanduser("~"),
                             f"{base or 'transcript'}{suffix}")
        path, _ = QFileDialog.getSaveFileName(
            self, t("Save transcript"), start, file_filter
        )
        if not path:
            return
        if not path.lower().endswith(suffix):
            path += suffix
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
            self.file_status.setText(t("Saved: {path}", path=path))
        except OSError as exc:
            self.file_status.setText(t("Failed: {error}", error=exc))

    # ---- shortcut --------------------------------------------------------

    def _refresh_shortcut_status(self):
        self.shortcut_status.setText(
            t("Active shortcut: {shortcut}", shortcut=self.conf["shortcut"])
            if self.conf["shortcut"] else t("No shortcut set.")
        )

    def _refresh_meeting_shortcut_status(self):
        self.meeting_shortcut_status.setText(
            t("Active shortcut: {shortcut}", shortcut=self.conf["meeting_shortcut"])
            if self.conf["meeting_shortcut"] else
            t("No shortcut set. The tray menu starts a meeting too.")
        )

    def _refresh_note_shortcut_status(self):
        sc = self.conf.get("note_shortcut", "")
        self.note_shortcut_status.setText(
            t("Active shortcut: {shortcut}", shortcut=sc)
            if sc else
            t("No shortcut set. The tray menu and Notes page can start a note too.")
        )

    def _refresh_record_shortcut_statuses(self):
        if hasattr(self, "audio_rec_shortcut_status"):
            sc = self.conf.get("audio_record_shortcut", "")
            self.audio_rec_shortcut_status.setText(
                t("Active shortcut: {shortcut}", shortcut=sc) if sc else t("No shortcut set.")
            )
        if hasattr(self, "screen_rec_shortcut_status"):
            sc = self.conf.get("screen_record_shortcut", "")
            self.screen_rec_shortcut_status.setText(
                t("Active shortcut: {shortcut}", shortcut=sc) if sc else t("No shortcut set.")
            )

    def _shortcuts_refresh(self):
        """Copy each tool's shortcut box into its Shortcuts-page mirror."""
        for mirror, partner in getattr(self, "_shortcut_mirrors", ()):
            mirror.setCurrentText(partner.currentText())

    def _open_diagnostics(self):
        cfg.LOG_DIR.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(cfg.LOG_DIR)))

    # ---- updates ---------------------------------------------------------

    def show_update_current(self):
        """Idle line: what version is installed, when it was last checked."""
        import update as update_mod
        if self._update_info is not None:
            return  # an offer is already on screen; do not bury it
        stamp = str(self.conf.get("update_last_check", "") or "")
        if stamp and not update_mod.last_check_is_old(stamp):
            when = stamp.replace("T", " ")
            self.update_status.setText(t("Up to date — version {version}. Last check: {time}.").format(
                version=BRAND.version, time=when))
        else:
            self.update_status.setText(t("Running version {version}.").format(
                version=BRAND.version))
        self.update_check_button.setVisible(True)
        self.update_check_button.setEnabled(True)
        self.update_install_button.setVisible(False)
        self.update_cancel_button.setVisible(False)
        self.update_progress.setVisible(False)
        if hasattr(self, "activity_bar"):
            self.activity_bar.clear_job("update")

    def show_update_checking(self):
        self._update_info = None
        self.update_status.setText(t("Checking…"))
        self.update_check_button.setVisible(True)
        self.update_check_button.setEnabled(False)
        self.update_install_button.setVisible(False)
        self.update_cancel_button.setVisible(False)
        self.update_progress.setVisible(False)

    def show_update_available(self, info):
        self._update_info = info
        size_mb = max(1, round(info.size / (1024 * 1024)))
        self.update_status.setText(t(
            "New version {version} is ready to download ({size} MB).").format(
                version=info.version, size=size_mb))
        self.update_check_button.setVisible(False)
        self.update_install_button.setEnabled(True)
        self.update_install_button.setVisible(True)
        self.update_cancel_button.setEnabled(True)
        self.update_cancel_button.setVisible(True)
        self.update_progress.setVisible(False)
        if hasattr(self, "activity_bar"):
            self.activity_bar.clear_job("update")

    def show_update_latest(self):
        self._update_info = None
        self.show_update_current()
        self.update_status.setText(t(
            "You are on the newest version ({version}).").format(
                version=BRAND.version))
        self.update_check_button.setEnabled(True)

    def show_update_error(self, message):
        self._update_info = None
        self.update_status.setText(message)
        self.update_check_button.setVisible(True)
        self.update_check_button.setEnabled(True)
        self.update_install_button.setVisible(False)
        self.update_cancel_button.setVisible(False)
        self.update_progress.setVisible(False)
        if hasattr(self, "activity_bar"):
            self.activity_bar.update_job(job_progress.JobProgress(
                job_id="update",
                title=t("Update"),
                stage=message,
                cancellable=False,
                active=False,
                failed=True,
            ))

    def show_update_progress(self, done, total):
        self._update_info = None
        self.update_check_button.setVisible(False)
        self.update_install_button.setVisible(False)
        self.update_cancel_button.setEnabled(True)
        self.update_cancel_button.setVisible(True)
        self.update_progress.setVisible(True)
        self.update_progress.setEnabled(True)
        self.update_progress.setRange(0, 100)
        pct = None
        if total:
            pct = min(100.0, done * 100.0 / total)
            self.update_progress.setValue(round(pct))
        msg = t("Downloading update… {done} / {total} MB").format(
            done=round(done / (1024 * 1024)), total=round(total / (1024 * 1024)))
        if total and done == total:
            msg = t("Verifying the download…")
        self.update_status.setText(msg)
        if hasattr(self, "activity_bar"):
            self.activity_bar.update_job(job_progress.JobProgress(
                job_id="update",
                title=t("Update"),
                stage=msg,
                percent=pct,
                cancellable=True,
                active=True,
            ))

    def show_update_handoff(self):
        msg = t("Preparing installation. Approve the Windows permission request; this window stays open until setup is ready.")
        self.update_status.setText(msg)
        self.update_install_button.setEnabled(False)
        self.update_cancel_button.setEnabled(False)
        self.update_check_button.setEnabled(False)
        if hasattr(self, "activity_bar"):
            self.activity_bar.update_job(job_progress.JobProgress(
                job_id="update",
                title=t("Update"),
                stage=msg,
                percent=100.0,
                cancellable=False,
                active=False,
            ))

    def _stop_activity(self, job_id):
        if job_id == "audio_file":
            self.transcriber.stop()
        elif job_id == "meeting" and self.meetings is not None:
            self.meetings.stop()
        elif job_id == "speak" and getattr(self, "tts", None) is not None:
            self.tts.stop()
        elif job_id == "model_download":
            self._download_stop.set()
        elif job_id == "update":
            self.update_cancel_requested.emit()

    def _on_minutes_detail(self, _base, info):
        if hasattr(self, "activity_bar"):
            self.activity_bar.update_job(info)

    # ---- minutes ---------------------------------------------------------

    def _load_minutes(self):
        self.minutes_list.clear()
        for row in reversed(cfg.read_meetings()):
            title = row.get("title") or t("Meeting")
            head = f"{row.get('ts', '')}  ·  {meeting.length_label(row.get('duration', 0))}"
            state = MEETING_STATUS.get(row.get("status", ""), "")
            if state:
                head += "  ·  " + t(state)
            item = QListWidgetItem(f"{head}\n{title}")
            item.setData(Qt.ItemDataRole.UserRole, row)
            self.minutes_list.addItem(item)
        if not self.minutes_list.count():
            self.minutes_view.clear()
            self.minutes_retry.setEnabled(False)

    def _selected_meeting(self):
        item = self.minutes_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def _show_minutes(self, *_):
        row = self._selected_meeting()
        if not row:
            self.minutes_view.clear()
            self.minutes_retry.setEnabled(False)
            return
        doc_path, _wav = cfg.meeting_paths(row["base"])
        try:
            self.minutes_view.setPlainText(doc_path.read_text(encoding="utf-8"))
        except OSError:
            self.minutes_view.setPlainText(
                row.get("error") or t("Nothing has been written yet.")
            )
        busy = self.meetings is not None and self.meetings.busy
        self.minutes_retry.setEnabled(
            self.meetings is not None and not busy and row.get("status") != "done"
        )

    def _retry_minutes(self):
        row = self._selected_meeting()
        if not row or self.meetings is None or self.meetings.busy:
            return
        # A row that already has its transcript resumes from there; only a run
        # that never got that far goes back to the audio.
        self.meetings.run(row)
        self.minutes_retry.setEnabled(False)
        self.minutes_status.setText(t("Working…"))

    def _open_meeting_doc(self, *_):
        row = self._selected_meeting()
        if not row:
            return
        doc_path, _wav = cfg.meeting_paths(row["base"])
        if doc_path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(doc_path)))
        else:
            self.minutes_status.setText(
                row.get("error") or t("Nothing has been written yet."))

    def _open_meeting_recording(self):
        row = self._selected_meeting()
        if not row:
            return
        _doc, wav_path = cfg.meeting_paths(row["base"])
        if wav_path.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(wav_path)))
        else:
            self.minutes_status.setText(
                t("The recording is gone: {path}", path=wav_path))

    def _delete_minutes(self):
        row = self._selected_meeting()
        if not row:
            return
        if self.meetings is not None and self.meetings.running_base == row["base"]:
            info_box(self, t("Minutes"),
                                    t("This one is being written up right now."))
            return
        if not self._confirm(
            t("Delete this meeting, its minutes and its recording?"), t("Minutes")
        ):
            return
        try:
            cfg.delete_meetings([row["base"]])
        except OSError as exc:
            warn_box(self, t("Minutes"), t("Failed: {error}", error=exc))
        self._load_minutes()

    def _on_minutes_progress(self, _base, message):
        self.minutes_status.setText(message)

    def _on_minutes_finished(self, _base, title):
        self.minutes_status.setText(t("Done: {title}", title=title))
        self._load_minutes()

    def _on_minutes_failed(self, _base, error):
        self.minutes_status.setText(t("Failed: {error}", error=error))
        self._load_minutes()

    # ---- history ---------------------------------------------------------

    def _load_history(self):
        self.history.clear()
        for row in reversed(cfg.read_history(self.conf["history_limit"])):
            text = (row.get("text") or "").replace("\n", " ")
            preview = text[:110] + ("…" if len(text) > 110 else "")
            header = t("{ts}  ({duration} s)",
                       ts=row.get("ts", ""), duration=row.get("duration", 0))
            if row.get("mode") == "ask":
                # The text of an answer says nothing about what was asked, and
                # out of that context half of them read like non sequiturs.
                asked = (row.get("question") or row.get("raw") or "").replace("\n", " ")
                header += t("  ·  legacy Agent record: {question}",
                            question=asked[:60] + ("…" if len(asked) > 60 else ""))
            item = QListWidgetItem(f"{header}\n{preview}")
            item.setData(Qt.ItemDataRole.UserRole, row)
            self.history.addItem(item)

    def _selected_rows(self):
        """Selected entries, newest first, the order they are listed in."""
        items = sorted(self.history.selectedItems(), key=self.history.row)
        return [item.data(Qt.ItemDataRole.UserRole) for item in items]

    def _copy_history(self):
        rows = self._selected_rows()
        if rows:
            QGuiApplication.clipboard().setText(
                "\n\n".join(row.get("text", "") for row in rows)
            )

    def _delete_history(self):
        rows = self._selected_rows()
        if not rows:
            return
        # One entry goes without asking; a multi-selection is easy to make by
        # accident, and there is no undo.
        if len(rows) > 1 and not self._confirm(
            t("Delete the {count} selected entries?", count=len(rows))
        ):
            return
        self._rewrite_history(lambda: cfg.delete_history(rows))

    def _clear_history(self):
        if not self.history.count():
            return
        if not self._confirm(t("Delete the whole history? This cannot be undone.")):
            return
        self._rewrite_history(cfg.clear_history)

    def _confirm(self, question, title=None):
        # Use custom confirm box to ensure Turkish button texts.
        return confirm_box(self, title or t("History"), question)

    def _rewrite_history(self, action):
        try:
            action()
        except OSError as exc:
            warn_box(self, t("History"), t("Failed: {error}", error=exc))
        self._load_history()

    def _history_menu(self, pos):
        item = self.history.itemAt(pos)
        if item is not None and not item.isSelected():
            self.history.setCurrentItem(item)
        menu = QMenu(self)
        copy = menu.addAction(t("Copy selected to clipboard"))
        delete = menu.addAction(t("Delete selected"))
        menu.addSeparator()
        clear = menu.addAction(t("Clear history"))
        has_selection = bool(self.history.selectedItems())
        copy.setEnabled(has_selection)
        delete.setEnabled(has_selection)
        clear.setEnabled(self.history.count() > 0)
        chosen = menu.exec(self.history.viewport().mapToGlobal(pos))
        if chosen is copy:
            self._copy_history()
        elif chosen is delete:
            self._delete_history()
        elif chosen is clear:
            self._clear_history()
