"""Compact, non-modal WordArc notifications. All widgets live on the GUI thread."""
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QTextDocument
from PyQt6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel,
                             QProgressBar, QPushButton, QSystemTrayIcon, QTextEdit, QVBoxLayout)

from brand import BRAND
from i18n import t
from theme import palette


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
        self.timeout = 0
        self._warning = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame()
        frame.setObjectName("notice")
        outer.addWidget(frame)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(16, 10, 16, 14)
        layout.setSpacing(9)
        header = QHBoxLayout()
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setMinimumWidth(0)
        header.addWidget(self.title, 1)
        close = QPushButton("×")
        close.setObjectName("dismiss")
        close.setAccessibleName(t("Close"))
        close.setFixedSize(26, 26)
        close.clicked.connect(self.close)
        header.addWidget(close)
        layout.addLayout(header)
        self.body = QTextEdit()
        self.body.setReadOnly(True)
        self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body.document().setDocumentMargin(0)
        layout.addWidget(self.body)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.buttons = QHBoxLayout()
        self.buttons.setSpacing(8)
        self.buttons.addStretch()
        layout.addLayout(self.buttons)

    def restyle(self):
        from theme import _mix
        p = palette()
        danger_border = _mix(p.border, p.danger, 0.40)
        font = '"Segoe UI Variable Text", "Segoe UI Variable", "Segoe UI"'
        self.setStyleSheet(f"""
            #notice {{background:{p.surface}; border:1px solid {p.border}; border-radius:14px;}}
            QLabel {{color:{p.warning if self._warning else p.violet}; background:transparent;
                    font:600 14px {font}; border:none;}}
            QTextEdit {{background:transparent; color:{p.text}; border:none;
                        padding:0; font:15px {font};}}
            QProgressBar {{background:{p.surface_alt}; border:none; border-radius:3px;}}
            QProgressBar::chunk {{background:{p.violet}; border-radius:3px;}}
            QPushButton {{background:{p.surface_alt}; color:{p.text}; font:600 14px {font};
                         padding:6px 15px; border:1px solid {p.border}; border-radius:8px; min-height:0; min-width:0;}}
            QPushButton#dismiss {{background:transparent; padding:0; margin:0; font-size:19px;
                                 border:1px solid transparent; border-radius:7px; min-height:0; min-width:0;}}
            QPushButton:hover, QPushButton#dismiss:hover {{background:{p.hover}; border:1px solid {p.violet};}}
            QPushButton:pressed, QPushButton#dismiss:pressed {{background:{p.selected}; border:1px solid {p.primary};}}
            QPushButton#dangerButton {{background:transparent; color:{p.danger}; border:1px solid {danger_border};}}
            QPushButton#dangerButton:hover, QPushButton#dangerButton:pressed {{
                background:{p.danger_fill}; border:1px solid {p.danger_fill}; color:#FFFFFF;}}
        """)

    def set_content(self, title, message, actions, timeout, warning, progress):
        self._warning = bool(warning)
        self.restyle()
        heading = BRAND.name if title == BRAND.name else f"{BRAND.name}   /   {title}"
        self.setWindowTitle(heading)
        self.title.setText(heading)
        self.body.setPlainText(message)
        self.progress.setVisible(progress is not None)
        if progress is not None:
            self.progress.setValue(progress)
        while self.buttons.count() > 1:
            button = self.buttons.takeAt(1).widget()
            button.hide()
            button.deleteLater()
        for action in actions:
            label, callback = action[0], action[1]
            role = action[2] if len(action) > 2 else None
            button = QPushButton(label)
            if role == "danger":
                button.setObjectName("dangerButton")
            button.clicked.connect(lambda _, fn=callback: self._act(fn))
            self.buttons.addWidget(button)
            button.setFixedHeight(34)
            button.show()
        self.ensurePolished()
        self.body.ensurePolished()
        self._measured_width = None
        self.timer.stop()
        self.timeout = timeout
        self.tray.arrange()

    def fit(self, area):
        width = min(max(360, self.buttons.minimumSize().width() + 38), area.width() - 24)
        self.setFixedWidth(width)
        # A hidden QTextEdit lays out at its default width until first show.
        # Measure once at the final viewport width before anchoring the card.
        if width != self._measured_width:
            doc = QTextDocument()
            doc.setDefaultFont(self.body.font())
            doc.setDocumentMargin(0)
            doc.setPlainText(self.body.toPlainText())
            doc.setTextWidth(width - 36)
            self._text_height = max(24, int(doc.size().height()) + 4)
            self._measured_width = width
        self.body.setFixedHeight(min(self._text_height, 300, area.height() // 3))
        row = 34 + 9 if self.buttons.count() > 1 else 0
        if not self.progress.isHidden():
            row += 15
        self.setFixedHeight(24 + 2 + 26 + 9 + self.body.height() + row)

    def _act(self, callback):
        # An action can replace this card in place (download, then install).
        if callback() is not False:
            self.close()

    def enterEvent(self, event):
        self.timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event):
        if self.timeout:
            self.timer.start(self.timeout)
        super().leaveEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        self.timer.stop()
        self.tray.remove(self)
        super().closeEvent(event)


class NotificationTray(QSystemTrayIcon):
    def __init__(self):
        super().__init__()
        self.cards = []
        self.pending = {}
        self.capturing = False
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

    def arrange(self):
        bottoms = {}
        screens = QApplication.screens()
        for card in self.cards:
            if self.capturing or not screens:
                card.hide()
                card.timer.stop()
                continue
            screen = self._target_screen(screens)
            area = screen.availableGeometry()
            card.fit(area)
            bottom = min(bottoms.get(screen, area.bottom() - 14), area.bottom() - 14)
            top = bottom - card.height() + 1
            if top < area.top() + 10:
                card.hide()
                card.timer.stop()
                continue
            card.move(area.right() - card.width() - 13, top)
            bottoms[screen] = top - 10
            card.show()
            if card.timeout and not card.timer.isActive() and not card.underMouse():
                card.timer.start(card.timeout)

    def restyle(self):
        for card in list(self.cards):
            card.restyle()

    def hide_for_capture(self):
        self.capturing = True
        self.arrange()

    def restore_after_capture(self, _state):
        self.capturing = False
        self.arrange()
