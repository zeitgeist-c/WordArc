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
        assert card.timeout == 12000 and card.timer.isActive()
        assert card.dismiss_button.width() == card.dismiss_button.height() == 24
        assert card.countdown_bar.isVisible()
        copy = button(card, "Copy")
        close = button(card, "Close")
        assert copy.objectName() == "primaryAction"
        assert close.x() < copy.x()
        assert close.height() == copy.height() == 34
        copy_top = copy.mapTo(card, copy.rect().topLeft()).y()
        body_bottom = card.body.mapTo(card, card.body.rect().bottomLeft()).y()
        assert copy_top >= body_bottom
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
    assert button(first, "Delete").objectName() == "dangerButton"
    assert [b.text() for b in first.findChildren(QPushButton) if b.objectName() != "dismiss"] == [
        t("Open the folder"), t("Open content"), t("Delete"),
    ]
    with mock.patch("PyQt6.QtGui.QDesktopServices.openUrl", return_value=True) as op:
        button(first, "Open content").click()
        button(second, "Open the folder").click()
        assert [Path(call.args[0].toLocalFile()) for call in op.call_args_list] == [paths[0], tmp_path]
    controller._on_screen_rec_stopped([paths[0]], 12)
    card, = controller.tray.cards
    button(card, "Delete").click()
    assert not paths[0].exists()
    assert paths[1].exists()


def _assert_standard_saved_card(card):
    action_buttons = [b for b in card.findChildren(QPushButton) if b.objectName() != "dismiss"]
    assert [b.text() for b in action_buttons] == [
        t("Open the folder"), t("Open content"), t("Delete"),
    ]
    assert action_buttons[2].objectName() == "dangerButton"
    return action_buttons


def test_audio_rec_stopped_uses_standard_saved_card(controller, tmp_path):
    controller.audio_hud = mock.Mock()
    window = mock.Mock()
    controller.settings_window = window
    audio_file = tmp_path / "ses.wav"
    audio_file.write_bytes(b"RIFF")
    controller._on_audio_rec_stopped(str(audio_file), 5.0)
    card, = controller.tray.cards
    _assert_standard_saved_card(card)
    with mock.patch("PyQt6.QtGui.QDesktopServices.openUrl", return_value=True) as op:
        button(card, "Open content").click()
        assert Path(op.call_args.args[0].toLocalFile()) == audio_file
    controller._on_audio_rec_stopped(str(audio_file), 5.0)
    button(controller.tray.cards[0], "Delete").click()
    assert not audio_file.exists()
    window._load_audio_recordings.assert_called_once()


def test_screenshot_and_speak_saved_cards_are_standardized(controller, tmp_path):
    shot_all = tmp_path / "all.png"
    shot_one = tmp_path / "one.png"
    spoken = tmp_path / "read.wav"
    for f in (shot_all, shot_one, spoken):
        f.write_bytes(b"data")

    controller._on_all_screens_saved(str(shot_all))
    card, = controller.tray.cards
    _assert_standard_saved_card(card)
    with mock.patch("PyQt6.QtGui.QDesktopServices.openUrl", return_value=True) as op:
        button(card, "Open the folder").click()
        assert Path(op.call_args.args[0].toLocalFile()) == tmp_path

    controller._on_screenshot_saved(str(shot_one))
    card, = controller.tray.cards
    _assert_standard_saved_card(card)
    button(card, "Delete").click()
    assert not shot_one.exists()

    controller._on_speak_finished("", 1.0)
    assert not controller.tray.cards
    controller._on_speak_finished(str(spoken), 2.5)
    card, = controller.tray.cards
    _assert_standard_saved_card(card)
    with mock.patch("PyQt6.QtGui.QDesktopServices.openUrl", return_value=True) as op:
        button(card, "Open content").click()
        assert Path(op.call_args.args[0].toLocalFile()) == spoken


def test_meeting_finished_uses_standard_saved_card(controller, tmp_path):
    import operation
    doc = tmp_path / "meeting.md"
    doc.write_text("# Meeting", encoding="utf-8")
    wav = tmp_path / "meeting.wav"
    wav.write_bytes(b"RIFF")
    controller.meeting_operation = operation.OperationController()
    controller.meeting_base = "m1"
    controller._set_meeting_state = mock.Mock()
    controller.overlay = mock.Mock()
    window = mock.Mock()
    controller.settings_window = window
    with mock.patch("wordarc.cfg.meeting_paths", return_value=(str(doc), str(wav))), \
         mock.patch("wordarc.cfg.delete_meetings") as delete_meetings:
        controller._on_meeting_finished("m1", "Weekly Sync")
        card, = controller.tray.cards
        _assert_standard_saved_card(card)
        with mock.patch("PyQt6.QtGui.QDesktopServices.openUrl", return_value=True) as op:
            button(card, "Open content").click()
            assert Path(op.call_args.args[0].toLocalFile()) == doc
        controller._on_meeting_finished("m1", "Weekly Sync")
        button(controller.tray.cards[0], "Delete").click()
        delete_meetings.assert_called_once_with(["m1"])
        window._load_meetings.assert_called_once()


def test_meeting_failed_has_clean_title_and_recovery_actions(controller, tmp_path):
    import operation
    doc = tmp_path / "meeting.md"
    wav = tmp_path / "meeting.wav"
    wav.write_bytes(b"RIFF")
    controller.meeting_operation = operation.OperationController()
    controller.meeting_base = "m2"
    controller._set_meeting_state = mock.Mock()
    controller.overlay = mock.Mock()
    controller.settings_window = None
    with mock.patch("wordarc.cfg.meeting_paths", return_value=(str(doc), str(wav))), \
         mock.patch("PyQt6.QtGui.QDesktopServices.openUrl", return_value=True) as op:
        controller._on_meeting_failed("m2", "API timeout")
        card, = controller.tray.cards
        assert card.title.text().count("WordArc") == 1
        assert t("Meeting") in card.title.text()
        assert card._warning is True
        action_buttons = [b for b in card.findChildren(QPushButton) if b.objectName() != "dismiss"]
        assert [b.text() for b in action_buttons] == [t("Open the folder"), t("Open content")]
        button(card, "Open content").click()
        assert Path(op.call_args.args[0].toLocalFile()) == wav
        controller._on_meeting_failed("m2", "API timeout")
        button(controller.tray.cards[0], "Open the folder").click()
        assert Path(op.call_args.args[0].toLocalFile()) == tmp_path


def test_tray_restyle_updates_open_notice_card(controller):
    import theme
    app = QApplication.instance()
    prev_mode = theme.ThemeManager.selected_mode
    try:
        theme.ThemeManager.apply(theme.ThemeMode.DARK, app)
        card = controller.tray.notify(t("Audio recording"), "saved")
        dark_sheet = card.styleSheet()
        assert theme.DARK.surface in dark_sheet
        theme.ThemeManager.apply(theme.ThemeMode.LIGHT, app)
        controller.tray.restyle()
        light_sheet = card.styleSheet()
        assert theme.LIGHT.surface in light_sheet
        assert dark_sheet != light_sheet
    finally:
        theme.ThemeManager.apply(prev_mode, app)


def test_saved_notifications_include_metadata_and_export_card(controller, tmp_path):
    controller.audio_hud = mock.Mock()
    controller.screen_hud = mock.Mock()
    audio_file = tmp_path / "voice.wav"
    audio_file.write_bytes(b"a" * 4096)
    controller._on_audio_rec_stopped(str(audio_file), 84.0)
    card, = controller.tray.cards
    assert "01:24" in card.body.toPlainText()
    assert "4 KB" in card.body.toPlainText()
    card.close()

    gif_file = tmp_path / "clip.gif"
    gif_file.write_bytes(b"GIF89a" * 512)
    controller._on_video_export_finished(str(gif_file), "gif")
    card, = controller.tray.cards
    _assert_standard_saved_card(card)
    assert "clip.gif" in card.body.toPlainText()
    assert "3 KB" in card.body.toPlainText()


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


def test_overflow_pill_caps_visible_cards_at_two(controller):
    c = controller
    c1 = c.tray.notify("One", "first")
    c2 = c.tray.notify("Two", "second")
    c3 = c.tray.notify("Three", "third")
    c4 = c.tray.notify("Four", "fourth")
    QApplication.processEvents()
    visible = [card for card in c.tray.cards if card.isVisible()]
    assert visible == [c3, c4]
    assert not c1.isVisible() and not c2.isVisible()
    assert not c3.geometry().intersects(c4.geometry())
    assert c.tray._pill is not None and c.tray._pill.isVisible()
    assert "2" in c.tray._pill.label.text()
    c4.close()
    QApplication.processEvents()
    visible = [card for card in c.tray.cards if card.isVisible()]
    assert visible == [c2, c3]
    assert "1" in c.tray._pill.label.text()
    c.tray._pill.close_all.click()
    QApplication.processEvents()
    assert not c.tray.cards
    assert not c.tray._pill.isVisible()


def test_dismiss_button_is_borderless_circular_and_hover_pauses_countdown(controller):
    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import QEnterEvent
    from PyQt6.QtCore import QEvent
    c = controller
    card = c.tray.notify("Translation", "400 Metre Kazdım!", timeout=12000)
    QApplication.processEvents()
    assert card.dismiss_button.objectName() == "dismiss"
    assert card.dismiss_button.width() == card.dismiss_button.height() == 24
    assert "border: none;" in card.styleSheet()
    assert "border-radius: 12px;" in card.styleSheet()
    assert card.timer.isActive()
    assert card.countdown_bar.isVisible()
    card.enterEvent(QEnterEvent(QPointF(10, 10), QPointF(10, 10), QPointF(10, 10)))
    assert not card.timer.isActive()
    card.leaveEvent(QEvent(QEvent.Type.Leave))
    assert card.timer.isActive()


def test_notice_bars_stay_inside_card_with_wordarc_theme(controller):
    from PyQt6.QtCore import QRect
    from theme import palette, stylesheet

    card = controller.tray.notify("WordArc", "One line", timeout=12000, progress=50)
    # Apply the application and notice styles to this widget only.
    card.setStyleSheet(stylesheet(palette()) + card.styleSheet())
    QApplication.processEvents()
    for bar, height in [(card.progress, 6), (card.countdown_bar, 3)]:
        assert bar.isVisible()
        assert bar.height() == height
        bounds = QRect(bar.mapTo(card.frame, bar.rect().topLeft()), bar.size())
        assert card.frame.contentsRect().contains(bounds)


def test_refresh_body_refits_multiline_update_card(controller):
    c = controller
    card = offer(c)
    initial_h = card.height()
    card.refresh_body("line 1\nline 2\nline 3\nline 4\nline 5")
    QApplication.processEvents()
    assert card.height() > initial_h
    assert card.body.verticalScrollBar().maximum() == 0


def test_audio_recorder_cancel_accepts_wait_and_pause_epoch(tmp_path):
    from audio_recorder import AudioRecorder
    rec = AudioRecorder()
    rec._paused = False
    rec._pause_epoch = 0
    rec._mic_stream = object()
    rec.pause()
    assert rec._paused is True and rec._pause_epoch == 1
    rec._enqueue("m", b"\x00\x00", 0.1)
    assert rec._q.qsize() == 1
    rec.cancel(wait=True)
    assert rec.wait_for_stop(timeout=1.0)


def test_update_protocol_handles_installer_poll_oserror(tmp_path):
    import update_protocol as proto

    class BoomHost:
        def launch_setup(self, job, folder):
            (folder / "installer.ready").write_text("ok", encoding="utf-8")
            return self

        def poll(self):
            if self._called:
                raise OSError("access denied")
            self._called = True
            return None

        def old_running(self, job):
            return False

        def wait(self, timeout):
            raise RuntimeError("boom")

        def recover(self, job, folder):
            return False

        def report_failure(self, msg, folder, recovered):
            pass

        def close(self):
            pass

    host = BoomHost()
    host._called = False
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    setup = downloads / "WordArc-1.0.0.exe"
    setup.write_bytes(b"bin")
    folder = tmp_path / "sessions" / ("a" * 32)
    folder.mkdir(parents=True)
    job = dict(
        schema=1, id=folder.name, version="1.0.0",
        setup=str(setup), sha256=proto.digest(setup),
        old_pid=1234, old_exe=str(tmp_path / "WordArc.exe"),
        new_exe=str(proto.install_directory() / "WordArc.exe"),
    )
    assert proto.run_transaction(job, folder, host, sleep=lambda _: None) is False
    state = proto.read_state(folder)
    assert state["stage"] == "failed"


def test_countdown_in_header_and_no_button_clipping_all_languages(controller):
    import i18n
    from PyQt6.QtCore import QRect
    area = QRect(0, 0, 1366, 768)
    pairs = [
        ("Dictation", ("Open the folder", "Transcribe recording")),
        ("Screen recording", ("Open video", "Open the folder")),
        ("Update available", ("Download and install", "Close")),
        ("Notes", ("Open", "Copy")),
    ]
    prev_lang = i18n.language()
    try:
        for code, _name in i18n.LANGUAGES:
            i18n.set_language(code)
            for title_key, btn_keys in pairs:
                card = controller.tray.notify(
                    i18n.t(title_key),
                    "Sample notification message.",
                    actions=[(i18n.t(k), lambda: None) for k in btn_keys],
                    timeout=15000,
                    warning=(title_key == "Dictation"),
                )
                card.fit(area)
                card.show()
                QApplication.processEvents()
                # Countdown sits in the header row, to the left of the close button.
                assert card.countdown_label.isVisible()
                assert card.countdown_label.y() < card.body.y()
                assert card.countdown_label.x() + card.countdown_label.width() <= card.dismiss_button.x() + 2
                # Every action button fits its own text width cleanly.
                for btn in card.findChildren(QPushButton):
                    if btn.objectName() == "dismiss":
                        continue
                    need = btn.fontMetrics().horizontalAdvance(btn.text()) + 20
                    assert btn.width() >= need, f"{code}/{title_key}: {btn.text()} {btn.width()}<{need}"
                card.close()
                QApplication.processEvents()
    finally:
        i18n.set_language(prev_lang)
