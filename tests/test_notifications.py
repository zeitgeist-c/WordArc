import os
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from PyQt6.QtWidgets import QApplication, QPushButton, QWidget

from notifications import NotificationTray
from wordarc import WordArc
from i18n import t


@pytest.fixture
def controller():
    app = QApplication.instance() or QApplication([])
    c = WordArc.__new__(WordArc)
    c.tray = NotificationTray()
    c.settings_window = None
    c._refresh_tray = mock.Mock()
    yield c
    for card in list(c.tray.cards):
        card.close()
    c.tray.deleteLater()
    app.processEvents()


def button(card, label):
    return next(b for b in card.findChildren(QPushButton) if b.text() == t(label))


@pytest.mark.parametrize("source", ["image", "selection", "explain", "summarize"])
def test_translation_reuses_corner_and_only_copies_on_click(controller, source):
    c = controller
    with mock.patch.object(QApplication, "clipboard") as clipboard:
        if source == "image":
            c._on_screenshot_translate_started()
        elif source == "selection":
            c._on_selection_busy("translate")
        else:
            c._on_selection_busy(source)
        card, = c.tray.cards
        corner = card.geometry().bottomRight()
        if source in ("image", "selection"):
            assert card.body.toPlainText() == t("Translating…")
        elif source == "explain":
            assert card.body.toPlainText() == t("Explain") + "…"
        else:
            assert card.body.toPlainText() == t("Summarize") + "…"
        value = "<b>merhaba</b>\n" + "metin " * 800
        if source == "image":
            c._on_screenshot_translate(value)
        elif source == "selection":
            c._on_selection_result("translate", value)
        else:
            c._on_selection_result(source, value)
        QApplication.processEvents()
        assert c.tray.cards == [card]
        assert card.geometry().bottomRight() == corner
        assert card.body.toPlainText() == value
        assert card.body.verticalScrollBar().maximum() > 0
        assert not card.timer.isActive()
        copy = button(card, "Copy")
        close = button(card, "Close")
        assert close.x() < copy.x()
        assert close.height() == copy.height() == 34
        assert copy.geometry().top() >= card.body.geometry().bottom()
        clipboard.assert_not_called()
        copy.click()
        clipboard.return_value.setText.assert_called_once_with(value)
        assert not c.tray.cards


def test_empty_selection_action_shows_warning_in_corner(controller):
    c = controller
    for kind in ("translate", "explain", "summarize"):
        c._on_selection_busy(kind)
        card, = c.tray.cards
        c._on_selection_result(kind, "   ")
        QApplication.processEvents()
        assert c.tray.cards == [card]
        assert card.body.toPlainText() == t("Could not read the selection.")
        assert card.timer.isActive()
        card.close()
        QApplication.processEvents()


def test_parallel_notices_and_capture(controller):
    c = controller
    c._on_selection_busy("translate")
    c._on_screenshot_translate_started()
    c._on_screenshot_translate("image")
    first, second = c.tray.cards
    assert not first.geometry().intersects(second.geometry())
    assert first.body.toPlainText() == t("Translating…")
    assert second.body.toPlainText() == "image"
    state = c.tray.hide_for_capture()
    assert not any(w.isVisible() for w in c.tray.cards)
    c.tray.restore_after_capture(state)
    c._cancel_selection_notice()
    assert c.tray.cards == [second] and second.isVisible()
    button(second, "Close").click()
    assert not c.tray.cards


def test_dictation_retry_targets_its_own_recording(controller, tmp_path):
    path = tmp_path / "interrupted.wav"
    path.touch()
    window = mock.Mock()
    controller.open_settings = mock.Mock(side_effect=lambda: setattr(
        controller, "settings_window", window))
    controller._notify_dictation("device lost", path)
    card, = controller.tray.cards
    retry = button(card, "Transcribe recording")
    window.transcribe_recovered.return_value = False
    retry.click()
    controller.open_settings.assert_called_once()
    window.transcribe_recovered.assert_called_once_with(path)
    assert controller.tray.cards == [card]
    window.transcribe_recovered.return_value = True
    retry.click()
    assert not controller.tray.cards


def test_interrupted_dictation_opens_own_folder_or_dismisses(controller, tmp_path):
    folder = tmp_path / "Yarım kayıtlar"
    folder.mkdir()
    path = folder / "take.wav"
    path.touch()
    with mock.patch("PyQt6.QtGui.QDesktopServices.openUrl", return_value=True) as op:
        controller._notify_dictation(t("Cancelled."), path)
        card, = controller.tray.cards
        assert card.timeout == 30000 and card.timer.isActive()
        assert str(path) in card.body.toPlainText()
        card.findChild(QPushButton, "dismiss").click()
        assert not controller.tray.cards
        op.assert_not_called()
        controller._notify_dictation("device lost", path)
        button(controller.tray.cards[0], "Open the folder").click()
        op.assert_called_once()
        assert Path(op.call_args.args[0].toLocalFile()) == folder
        assert not controller.tray.cards


def test_recording_actions_keep_per_stream_path(controller, tmp_path):
    paths = [tmp_path / "bir video.mp4", tmp_path / "iki video.mkv"]
    for path in paths:
        path.touch()
    controller._on_screen_rec_stopped([], 0)
    assert not controller.tray.cards
    controller._on_screen_rec_stopped(paths, 12)
    first, second = controller.tray.cards
    with mock.patch("PyQt6.QtGui.QDesktopServices.openUrl", return_value=True) as op:
        button(first, "Open video").click()
        button(second, "Open the folder").click()
        assert [Path(call.args[0].toLocalFile()) for call in op.call_args_list] == [paths[0], tmp_path]


def test_notifications_stay_on_tray_screen_corner(controller):
    from PyQt6.QtCore import QRect
    from PyQt6.QtGui import QScreen
    screens = QApplication.screens()
    primary = QApplication.primaryScreen()
    other = mock.Mock(spec=QScreen)
    other.availableGeometry.return_value = QRect(-1920, 0, 1920, 1032)
    with mock.patch.object(controller.tray, "geometry", return_value=QRect()), \
         mock.patch.object(QApplication, "screens", return_value=screens + [other]), \
         mock.patch.object(QApplication, "screenAt", return_value=other):
        card = controller.tray.notify("Updates", "OK")
        assert card.geometry().right() == primary.availableGeometry().right() - 14
        card.close()
    tray_screen = mock.Mock(spec=QScreen)
    tray_screen.availableGeometry.return_value = QRect(100, 50, 900, 700)
    with mock.patch.object(controller.tray, "geometry", return_value=QRect(950, 740, 24, 24)), \
         mock.patch.object(QApplication, "screens", return_value=screens + [tray_screen]), \
         mock.patch.object(QApplication, "screenAt", return_value=tray_screen):
        card = controller.tray.notify("Updates", "OK")
        assert card.geometry().right() == tray_screen.availableGeometry().right() - 14
        assert card.geometry().bottom() == tray_screen.availableGeometry().bottom() - 14
        card.close()
    controller.tray.showMessage("WordArc", "Hello")
    card, = controller.tray.cards
    assert card.timer.isActive()
    assert card.geometry().right() == card.screen().availableGeometry().right() - 14


def test_multiline_notice_fits_on_first_show(controller):
    card = controller.tray.notify("WordArc", "one line\nanother line\nlast line")
    QApplication.processEvents()
    assert card.body.verticalScrollBar().maximum() == 0
    assert card.body.height() >= 3 * card.body.fontMetrics().height()


def offer(c):
    import update
    c._updates_possible = lambda: True
    c.conf = mock.MagicMock()
    info = update.UpdateInfo("9.9.9", "WordArc-9.9.9.exe", "https://example.test/test",
                             "a" * 64, 320 * 1048576, "")
    c._update_checked(info)
    return c.tray.cards[0]


def test_install_from_card_progress_cancel_and_queued_completion(controller, tmp_path):
    c = controller
    card = offer(c)
    with mock.patch("wordarc.threading.Thread.start") as start:
        button(card, "Download and install").click()
        c._update_install()
        start.assert_called_once()
        assert c.settings_window is None
        assert c.tray.cards == [card]
        c._update_worker.progress.emit(160 * 1048576, 320 * 1048576)
        assert card.progress.isVisible() and card.progress.value() == 50
        assert "50%" in card.body.toPlainText()
        button(card, "Cancel").click()
        assert c._update_worker._cancel.is_set()
        downloaded = tmp_path / "WordArc-9.9.9.exe"
        downloaded.write_bytes(b"verified installer")
        c._update_worker.installed.emit("9.9.9", str(downloaded))
        start.assert_called_once()
        assert not downloaded.exists()
        assert c._pending_install_info is None
        assert c.tray.cards[0].body.toPlainText() == t("Cancelled.")


def test_installer_failure_returns_to_same_card(controller):
    c = controller
    card = offer(c)
    with mock.patch("wordarc.threading.Thread.start"):
        button(card, "Download and install").click()
        c._update_worker.progress.emit(100, 100)
        assert card.body.toPlainText() == t("Verifying the download…")
        c._update_worker.installed.emit("9.9.9", "unused.exe")
        assert c._update_handoff_active
        assert c.tray.cards == [card]
        c._update_worker.failed.emit("Update failed")
        assert not c._update_handoff_active
        assert c._pending_install_info is None
        assert c.tray.cards == [card]
        assert card.body.toPlainText() == t("Update failed")


def test_source_card_has_no_installer(controller):
    controller.conf = mock.MagicMock()
    controller._updates_possible = lambda: False
    controller._update_checked(mock.Mock(version="9.9.9", size=10))
    card, = controller.tray.cards
    assert button(card, "Updates")
    assert t("Download and install") not in [b.text() for b in card.findChildren(QPushButton)]


def test_card_download_checks_file_before_setup(controller, tmp_path):
    import hashlib
    import io
    import update
    c = controller
    card = offer(c)
    data = b"x" * 1048576
    c._available_update.size = len(data)
    c._available_update.sha256 = hashlib.sha256(data).hexdigest()
    response = io.BytesIO(data)
    response.headers = {}
    dest = tmp_path / "dummy.exe"
    with mock.patch.object(update, "setup_temp_path", return_value=dest), \
         mock.patch.object(update.urllib.request, "urlopen", return_value=response), \
         mock.patch.object(update, "spawn_setup") as setup, \
         mock.patch.object(c, "_quit_for_update") as quit_app:
        button(card, "Download and install").click()
        c._update_thread.join(4)
        QApplication.processEvents()
        c._update_thread.join(4)
        QApplication.processEvents()
        assert dest.read_bytes() == data
        setup.assert_called_once_with(dest, version="9.9.9", sha256=hashlib.sha256(data).hexdigest())
        quit_app.assert_called_once()
