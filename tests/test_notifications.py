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


@pytest.mark.parametrize("source", ["image", "selection"])
def test_translation_reuses_corner_and_only_copies_on_click(controller, source):
    c = controller
    with mock.patch.object(QApplication, "clipboard") as clipboard:
        if source == "image":
            c._on_screenshot_translate_started()
        else:
            c._on_selection_busy("translate")
        card, = c.tray.cards
        corner = card.geometry().bottomRight()
        assert card.body.toPlainText() == t("Translating…")
        value = "<b>merhaba</b>\n" + "metin " * 800
        if source == "image":
            c._on_screenshot_translate(value)
        else:
            c._on_selection_result("translate", value)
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


def test_active_owner_and_background_use_different_bounds(controller):
    owner = QWidget()
    owner.setGeometry(30, 30, 500, 360)
    with mock.patch.object(owner, "isActiveWindow", return_value=True):
        card = controller.tray.notify("Updates", "OK", owner=owner)
        assert owner.geometry().contains(card.geometry())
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
