"""Compact, non-modal WordArc notifications. All widgets live on the GUI thread."""
from PyQt6.QtCore import QPointF, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QTextDocument
from PyQt6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel,
                             QProgressBar, QPushButton, QSizePolicy,
                             QSystemTrayIcon, QTextEdit, QVBoxLayout, QWidget)

from brand import BRAND
from i18n import t
from theme import palette

MAX_VISIBLE_CARDS = 2
RESULT_TIMEOUT_MS = 12000
_TICK_MS = 100
_PROGRESS_HEIGHT = 6
_COUNTDOWN_HEIGHT = 3
_FONT = '"Segoe UI Variable Text", "Segoe UI Variable", "Segoe UI"'


def _close_icon(color: str, size: int = 12) -> QIcon:
    """Crisp circular-button vector X icon (HiDPI-sharp)."""
    dpr = 2.0
    px = int(round(size * dpr))
    pixmap = QPixmap(px, px)
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 1.65)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    m = size * 0.23
    painter.drawLine(QPointF(m, m), QPointF(size - m, size - m))
    painter.drawLine(QPointF(size - m, m), QPointF(m, size - m))
    painter.end()
    return QIcon(pixmap)


class _DismissButton(QPushButton):
    """Borderless circular SVG-style close button with soft hover state."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("dismiss")
        self.setAccessibleName(t("Close"))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedSize(24, 24)
        self.setIconSize(QSize(11, 11))
        self._normal_color = "#8E95A8"
        self._hover_color = "#F2F4F8"
        self._hovered = False
        self._update_icon()

    def set_icon_colors(self, normal: str, hover: str) -> None:
        self._normal_color = normal
        self._hover_color = hover
        self._update_icon()

    def sizeHint(self) -> QSize:
        return QSize(24, 24)

    def minimumSizeHint(self) -> QSize:
        return QSize(24, 24)

    def _update_icon(self) -> None:
        self.setIcon(_close_icon(self._hover_color if self._hovered else self._normal_color))

    def enterEvent(self, event):
        self._hovered = True
        self._update_icon()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self._update_icon()
        super().leaveEvent(event)


class _OverflowPill(QFrame):
    """Compact summary pill shown above the visible deck when >2 cards queue."""

    def __init__(self, tray):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.tray = tray
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame()
        frame.setObjectName("overflowPill")
        outer.addWidget(frame)
        row = QHBoxLayout(frame)
        row.setContentsMargins(11, 4, 11, 4)
        row.setSpacing(6)
        self.label = QLabel()
        self.label.setObjectName("overflowText")
        row.addWidget(self.label)
        sep = QLabel("·")
        sep.setObjectName("overflowSep")
        row.addWidget(sep)
        self.close_all = QPushButton(t("Close all"))
        self.close_all.setObjectName("overflowCloseAll")
        self.close_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_all.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_all.clicked.connect(tray.close_all)
        row.addWidget(self.close_all)
        self.restyle()

    def restyle(self) -> None:
        from theme import _mix
        p = palette()
        bg = _mix(p.surface, p.primary, 0.16 if p.mode == "dark" else 0.10)
        border = _mix(p.border, p.violet, 0.45)
        self.setStyleSheet(f"""
            #overflowPill {{
                background: {bg};
                border: 1px solid {border};
                border-radius: 13px;
            }}
            QLabel#overflowText {{
                color: {p.violet};
                background: transparent;
                border: none;
                font: 600 12px {_FONT};
            }}
            QLabel#overflowSep {{
                color: {p.muted};
                background: transparent;
                border: none;
                font: 600 12px {_FONT};
            }}
            QPushButton#overflowCloseAll {{
                color: {p.text};
                background: transparent;
                border: none;
                padding: 1px 2px;
                font: 600 12px {_FONT};
            }}
            QPushButton#overflowCloseAll:hover {{
                color: {p.violet};
                text-decoration: underline;
            }}
        """)

    def set_count(self, hidden_count: int) -> None:
        self.label.setText(t("+{count} more", count=hidden_count))
        self.close_all.setText(t("Close all"))
        self.adjustSize()


class Notice(QFrame):
    def __init__(self, tray):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.tray = tray
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.close)
        self._tick = QTimer(self)
        self._tick.setInterval(_TICK_MS)
        self._tick.timeout.connect(self._update_countdown)
        self.timeout = 0
        self._remaining_ms = 0
        self._warning = False
        self._measured_width = None
        self._text_height = 24
        self._primary_index = -1

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.frame = QFrame()
        self.frame.setObjectName("notice")
        outer.addWidget(self.frame)

        shell = QVBoxLayout(self.frame)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(16, 12, 14, 12)
        layout.setSpacing(8)
        shell.addWidget(content)

        header = QHBoxLayout()
        header.setSpacing(8)
        self.title = QLabel()
        self.title.setObjectName("noticeTitle")
        self.title.setTextFormat(Qt.TextFormat.RichText)
        self.title.setMinimumWidth(0)
        header.addWidget(self.title, 1)
        self.countdown_label = QLabel()
        self.countdown_label.setObjectName("countdown")
        self.countdown_label.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.countdown_label.hide()
        header.addWidget(self.countdown_label, 0, Qt.AlignmentFlag.AlignVCenter)
        self.dismiss_button = _DismissButton()
        self.dismiss_button.setFixedSize(24, 24)
        self.dismiss_button.clicked.connect(self.close)
        header.addWidget(self.dismiss_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(header)

        self.body = QTextEdit()
        self.body.setReadOnly(True)
        self.body.setFrameShape(QFrame.Shape.NoFrame)
        self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body.document().setDocumentMargin(0)
        layout.addWidget(self.body)

        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(_PROGRESS_HEIGHT)
        self.progress.hide()
        layout.addWidget(self.progress)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(7)
        footer.addStretch(1)
        self.buttons = QHBoxLayout()
        self.buttons.setContentsMargins(0, 0, 0, 0)
        self.buttons.setSpacing(7)
        footer.addLayout(self.buttons)
        self._footer_widget = QWidget()
        self._footer_widget.setLayout(footer)
        self._footer_widget.setVisible(False)
        layout.addWidget(self._footer_widget)
        self._footer_widget.setFixedHeight(34)

        self.countdown_bar = QProgressBar()
        self.countdown_bar.setObjectName("countdownBar")
        self.countdown_bar.setTextVisible(False)
        self.countdown_bar.setFixedHeight(_COUNTDOWN_HEIGHT)
        self.countdown_bar.setRange(0, 1000)
        self.countdown_bar.setValue(1000)
        self.countdown_bar.hide()
        shell.addWidget(self.countdown_bar)

    def restyle(self):
        from theme import _mix
        p = palette()
        border = _mix(p.border, p.warning, 0.45) if self._warning else _mix(p.surface, p.border, 0.90)
        danger_border = _mix(p.border, p.danger, 0.40)
        hover_bg = _mix(p.surface, "#FFFFFF" if p.mode == "dark" else "#000000", 0.10 if p.mode == "dark" else 0.06)
        press_bg = _mix(p.surface, "#FFFFFF" if p.mode == "dark" else "#000000", 0.16 if p.mode == "dark" else 0.10)
        bar_bg = _mix(p.surface, "#FFFFFF" if p.mode == "dark" else "#000000", 0.07 if p.mode == "dark" else 0.06)
        accent = p.warning if self._warning else p.violet
        self.dismiss_button.set_icon_colors(p.muted, p.text)
        self.setStyleSheet(f"""
            #notice {{
                background: {p.surface};
                border: 1px solid {border};
                border-radius: 14px;
            }}
            QLabel#noticeTitle {{
                color: {accent};
                background: transparent;
                font: 600 13px {_FONT};
                border: none;
            }}
            QLabel#countdown {{
                color: {p.muted};
                background: transparent;
                font: 500 11.5px {_FONT};
                border: none;
            }}
            QTextEdit {{
                background: transparent;
                color: {p.text};
                border: none;
                padding: 0;
                font: 14.5px {_FONT};
            }}
            QProgressBar {{
                min-height: {_PROGRESS_HEIGHT}px;
                max-height: {_PROGRESS_HEIGHT}px;
                background: {p.surface_alt};
                border: none;
                border-radius: 3px;
            }}
            QProgressBar::chunk {{
                background: {accent};
                border-radius: 3px;
            }}
            QProgressBar#countdownBar {{
                min-height: {_COUNTDOWN_HEIGHT}px;
                max-height: {_COUNTDOWN_HEIGHT}px;
                background: {bar_bg};
                border: none;
                border-bottom-left-radius: 13px;
                border-bottom-right-radius: 13px;
            }}
            QProgressBar#countdownBar::chunk {{
                background: {accent};
                border-bottom-left-radius: 13px;
                border-bottom-right-radius: 13px;
            }}
            QPushButton {{
                background: transparent;
                color: {p.text};
                font: 600 12.5px {_FONT};
                padding: 5px 11px;
                border: 1px solid {p.border};
                border-radius: 8px;
                min-height: 0;
                min-width: 0;
            }}
            QPushButton:hover {{
                background: {p.hover};
                border: 1px solid {_mix(p.border, p.violet, 0.55)};
            }}
            QPushButton:pressed {{
                background: {p.selected};
                border: 1px solid {p.primary};
            }}
            QPushButton#primaryAction {{
                background: {p.primary};
                color: #FFFFFF;
                border: 1px solid {p.primary};
            }}
            QPushButton#primaryAction:hover {{
                background: {p.primary_hover};
                border: 1px solid {p.primary_hover};
            }}
            QPushButton#primaryAction:pressed {{
                background: {p.primary_pressed};
                border: 1px solid {p.primary_pressed};
            }}
            QPushButton#dismiss {{
                background: transparent;
                padding: 0;
                margin: 0;
                border: none;
                border-radius: 12px;
                min-width: 24px;
                max-width: 24px;
                min-height: 24px;
                max-height: 24px;
            }}
            QPushButton#dismiss:hover {{
                background: {hover_bg};
                border: none;
            }}
            QPushButton#dismiss:pressed {{
                background: {press_bg};
                border: none;
            }}
            QPushButton#dangerButton {{
                background: transparent;
                color: {p.danger};
                border: 1px solid {danger_border};
            }}
            QPushButton#dangerButton:hover, QPushButton#dangerButton:pressed {{
                background: {p.danger_fill};
                border: 1px solid {p.danger_fill};
                color: #FFFFFF;
            }}
        """)
        if getattr(self, "_raw_heading", None):
            self._apply_heading(*self._raw_heading)

    def _apply_heading(self, brand_name: str, sub: str) -> None:
        from html import escape
        p = palette()
        accent = p.warning if self._warning else p.violet
        if not sub:
            self.title.setText(f'<span style="color:{accent};">{escape(brand_name)}</span>')
        else:
            self.title.setText(
                f'<span style="color:{accent};">{escape(brand_name)}</span>'
                f'<span style="color:{p.muted};">  /  </span>'
                f'<span style="color:{p.text};">{escape(sub)}</span>'
            )

    def _sync_countdown_ui(self) -> None:
        if self.timeout and self._remaining_ms > 0:
            secs = max(1, (self._remaining_ms + 999) // 1000)
            self.countdown_label.setText(t("Closes in {seconds} s", seconds=secs))
            self.countdown_label.show()
            frac = max(0, min(1000, int(round(self._remaining_ms * 1000 / self.timeout))))
            self.countdown_bar.setValue(frac)
            self.countdown_bar.show()
        elif self.timeout:
            self.countdown_bar.setValue(0)
            self.countdown_bar.show()
            self.countdown_label.hide()
        else:
            self.countdown_label.hide()
            self.countdown_bar.hide()

    def _update_countdown(self) -> None:
        if not self.timeout:
            self._tick.stop()
            return
        if self.timer.isActive():
            self._remaining_ms = max(0, self.timer.remainingTime())
        self._sync_countdown_ui()

    def _start_timer(self, ms: int) -> None:
        if not self.timeout or ms <= 0:
            return
        self._remaining_ms = ms
        self.timer.start(ms)
        self._tick.start()
        self._sync_countdown_ui()

    def _stop_timer(self) -> None:
        if self.timer.isActive():
            rem = self.timer.remainingTime()
            if rem > 0:
                self._remaining_ms = rem
        self.timer.stop()
        self._tick.stop()

    def set_content(self, title, message, actions, timeout, warning, progress):
        self._warning = bool(warning)
        sub = "" if title == BRAND.name else str(title)
        self._raw_heading = (BRAND.name, sub)
        heading = BRAND.name if not sub else f"{BRAND.name}   /   {sub}"
        self.setWindowTitle(heading)
        self.restyle()
        self.body.setPlainText(message)
        self.progress.setVisible(progress is not None)
        if progress is not None:
            self.progress.setValue(progress)
        while self.buttons.count():
            item = self.buttons.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        action_list = list(actions)
        for index, action in enumerate(action_list):
            label, callback = action[0], action[1]
            role = action[2] if len(action) > 2 else None
            button = QPushButton(label)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            if role == "danger":
                button.setObjectName("dangerButton")
            elif role == "primary" or (
                role is None and len(action_list) == 2 and index == 1
                and action_list[0][0] == t("Close")
            ):
                button.setObjectName("primaryAction")
            button.clicked.connect(lambda _, fn=callback: self._act(fn))
            button.ensurePolished()
            min_w = button.fontMetrics().horizontalAdvance(label) + 26
            button.setMinimumWidth(min_w)
            button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            self.buttons.addWidget(button)
            button.setFixedHeight(34)
            button.show()
        self.ensurePolished()
        self.body.ensurePolished()
        self._measured_width = None
        self._stop_timer()
        self.timeout = int(timeout or 0)
        self._remaining_ms = self.timeout
        self._sync_countdown_ui()
        self._footer_widget.setVisible(self.buttons.count() > 0)
        self.tray.arrange()

    def refresh_body(self, text: str) -> None:
        """Update body text (e.g. download progress) and refit card height."""
        self.body.setPlainText(text)
        self._measured_width = None
        self.tray.arrange()

    def fit(self, area):
        btn_widths = []
        for idx in range(self.buttons.count()):
            widget = self.buttons.itemAt(idx).widget()
            if widget is not None:
                widget.ensurePolished()
                txt_w = widget.fontMetrics().horizontalAdvance(widget.text()) + 26
                btn_widths.append(max(widget.sizeHint().width(), widget.minimumWidth(), txt_w))
        gaps = max(0, len(btn_widths) - 1) * max(0, self.buttons.spacing())
        req_footer = (sum(btn_widths) + gaps + 32) if btn_widths else 0

        title_plain = " / ".join(p for p in getattr(self, "_raw_heading", ()) if p)
        title_w = self.title.fontMetrics().horizontalAdvance(title_plain) + 12
        cd_w = (self.countdown_label.fontMetrics().horizontalAdvance(
            t("Closes in {seconds} s", seconds=max(1, (self.timeout + 999) // 1000))) + 10) if self.timeout else 0
        req_header = title_w + cd_w + 24 + 48

        width = min(max(360, req_footer, req_header), max(300, area.width() - 24))
        self.setFixedWidth(width)
        # A hidden QTextEdit lays out at its default width until first show.
        # Measure once at the final viewport width before anchoring the card.
        if width != self._measured_width:
            doc = QTextDocument()
            doc.setDefaultFont(self.body.font())
            doc.setDocumentMargin(0)
            doc.setPlainText(self.body.toPlainText())
            doc.setTextWidth(max(120, width - 32))
            self._text_height = max(24, int(doc.size().height()) + 4)
            self._measured_width = width
        self.body.setFixedHeight(min(self._text_height, 300, max(60, area.height() // 3)))
        has_footer = self.buttons.count() > 0
        self._footer_widget.setVisible(has_footer)
        row = (34 + 8) if has_footer else 0
        if not self.progress.isHidden():
            row += _PROGRESS_HEIGHT + 8
        bar = _COUNTDOWN_HEIGHT if self.timeout else 0
        self.setFixedHeight(24 + 2 + 24 + 8 + self.body.height() + row + bar)

    def _act(self, callback):
        # An action can replace this card in place (download, then install).
        if callback() is not False:
            self.close()

    def enterEvent(self, event):
        self._stop_timer()
        super().enterEvent(event)

    def leaveEvent(self, event):
        if self.timeout and self.isVisible():
            self._start_timer(self._remaining_ms or self.timeout)
        super().leaveEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        self._stop_timer()
        self.tray.remove(self)
        super().closeEvent(event)


class NotificationTray(QSystemTrayIcon):
    def __init__(self):
        super().__init__()
        self.cards = []
        self.pending = {}
        self.capturing = False
        self._pill = None
        QApplication.instance().screenRemoved.connect(self.arrange)

    def showMessage(self, title, message, icon=QSystemTrayIcon.MessageIcon.Information,
                    msecs=10000):
        self.notify(title, message, timeout=msecs, warning=icon in (
            self.MessageIcon.Warning, self.MessageIcon.Critical))

    def notify(self, title, message, *, actions=(), timeout=0,
               warning=False, key=None, pending=False, progress=None):
        card = self.pending.pop(key, None)
        if card is None:
            card = Notice(self)
            self.cards.append(card)
        if pending:
            self.pending[key] = card
        card.set_content(title, message, actions, timeout, warning, progress)
        return card

    def cancel(self, key):
        card = self.pending.pop(key, None)
        if card is not None:
            card.close()

    def close_all(self):
        for card in list(self.cards):
            card.close()

    def remove(self, card):
        if card in self.cards:
            self.cards.remove(card)
            self.pending = {k: v for k, v in self.pending.items() if v is not card}
            self.arrange()

    def _target_screen(self, screens):
        geo = self.geometry()
        if not geo.isEmpty():
            screen = QApplication.screenAt(geo.center())
            if screen in screens:
                return screen
        primary = QApplication.primaryScreen()
        return primary if primary in screens else screens[0]

    def _ensure_pill(self) -> _OverflowPill:
        if self._pill is None:
            self._pill = _OverflowPill(self)
        return self._pill

    def _hide_pill(self) -> None:
        if self._pill is not None:
            self._pill.hide()

    def arrange(self):
        screens = QApplication.screens()
        if self.capturing or not screens:
            for card in self.cards:
                card.hide()
                card._stop_timer()
            self._hide_pill()
            return
        screen = self._target_screen(screens)
        area = screen.availableGeometry()
        bottom = area.bottom() - 14
        shown = []
        # Show the newest MAX_VISIBLE_CARDS that fit; older ones wait in queue
        # so cards never overlap and overflow is visible via the summary pill.
        for card in reversed(self.cards):
            if len(shown) >= MAX_VISIBLE_CARDS:
                card.hide()
                card._stop_timer()
                continue
            card.fit(area)
            top = bottom - card.height() + 1
            if top < area.top() + 10 and shown:
                card.hide()
                card._stop_timer()
                continue
            card.move(area.right() - card.width() - 13, top)
            bottom = top - 10
            card.show()
            shown.append(card)
            if card.timeout and not card.timer.isActive() and not card.underMouse():
                card._start_timer(card._remaining_ms or card.timeout)
        hidden = len(self.cards) - len(shown)
        if hidden > 0:
            pill = self._ensure_pill()
            pill.set_count(hidden)
            pill_top = bottom - pill.height() + 1
            if pill_top >= area.top() + 6:
                pill.move(area.right() - pill.width() - 13, pill_top)
                pill.show()
            else:
                pill.hide()
        else:
            self._hide_pill()

    def restyle(self):
        for card in list(self.cards):
            card.restyle()
        if self._pill is not None:
            self._pill.restyle()

    def hide_for_capture(self):
        self.capturing = True
        self.arrange()

    def restore_after_capture(self, _state):
        self.capturing = False
        self.arrange()
