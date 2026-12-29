from unittest import mock

import os
import uuid
import pytest

import wordarc


def test_singleton_mutex_allows_one_owner_and_can_be_handed_over():
    if os.name != "nt":
        return  # the mutex is a Windows singleton guard
    name = f"Local\\wordarc-test-{os.getpid()}-{uuid.uuid4().hex}"
    assert wordarc._acquire_instance_mutex(name)
    assert not wordarc._acquire_instance_mutex(name), "a second owner must not get it"
    wordarc._release_instance_mutex()
    assert wordarc._acquire_instance_mutex(name), "a released lock must be reacquirable"
    wordarc._release_instance_mutex()


def test_manual_launch_opens_settings_and_background_stays_hidden():
    assert wordarc._should_open_settings("", True, True)
    assert wordarc._should_open_settings("settings", True, True)
    assert not wordarc._should_open_settings("background", True, True)
    assert wordarc._should_open_settings("background", False, True)
    assert wordarc._should_open_settings("background", True, False)


def _controller(close_to_tray):
    controller = wordarc.WordArc.__new__(wordarc.WordArc)
    controller.settings_window = object()
    controller._quitting = False
    controller.conf = {"close_to_tray": close_to_tray}
    controller.app = mock.Mock()
    return controller


def test_tray_left_click_opens_window_instead_of_recording():
    from PyQt6.QtWidgets import QSystemTrayIcon

    controller = _controller(True)
    controller._toggle = mock.Mock()
    controller.open_settings = mock.Mock()

    controller._tray_clicked(QSystemTrayIcon.ActivationReason.Trigger)

    controller.open_settings.assert_called_once_with()
    controller._toggle.assert_not_called()


def test_other_tray_reasons_stay_inert():
    from PyQt6.QtWidgets import QSystemTrayIcon

    controller = _controller(True)
    controller._toggle = mock.Mock()
    controller.open_settings = mock.Mock()

    controller._tray_clicked(QSystemTrayIcon.ActivationReason.MiddleClick)

    controller.open_settings.assert_not_called()
    controller._toggle.assert_not_called()


@pytest.mark.parametrize("mode", ["window", "tab"])
def test_tray_screen_record_opens_picker_for_modes_without_a_saved_target(mode):
    controller = _controller(True)
    controller.open_settings = mock.Mock()
    controller.settings_window = mock.Mock()
    controller._start_screen_record = mock.Mock()
    controller._tray_start_screen_mode(mode)
    controller.open_settings.assert_called_once_with()
    controller.settings_window.show_screen_record_target_picker.assert_called_once_with(mode)
    controller._start_screen_record.assert_not_called()


def test_audio_capture_failure_stops_to_preserve_captured_data():
    controller = _controller(True)
    controller.settings_window = mock.Mock()
    controller.tray = mock.Mock()
    controller.audio_recorder = mock.Mock(active=True)
    controller._refresh_tray = mock.Mock()
    controller._on_audio_rec_failed("device disconnected")
    controller.audio_recorder.stop.assert_called_once_with()


def test_hotkey_failure_names_the_action():
    controller = _controller(True)
    controller.conf = {"shortcut": "ScrollLock", "meeting_shortcut": "",
                       "screenshot_shortcut": "Ctrl+Alt+S",
                       "tts_shortcut": "", "tts_stop_shortcut": ""}
    messages = []
    controller.tray = mock.Mock()
    controller.tray.isVisible.return_value = True
    controller.tray.showMessage.side_effect = \
        lambda *_a, **_k: messages.append(_a[1])
    controller._on_hotkey_failed("...kullanıyor olabilir: Ctrl+Alt+S")
    assert len(messages) == 1
    assert messages[0].endswith("(Screenshot)")


def test_hotkey_failure_without_match_passes_through():
    controller = _controller(True)
    controller.conf = {"shortcut": "ScrollLock", "meeting_shortcut": "",
                       "screenshot_shortcut": "Ctrl+Alt+S",
                       "tts_shortcut": "", "tts_stop_shortcut": ""}
    messages = []
    controller.tray = mock.Mock()
    controller.tray.isVisible.return_value = True
    controller.tray.showMessage.side_effect = \
        lambda *_a, **_k: messages.append(_a[1])
    controller._on_hotkey_failed("...kullanıyor olabilir: Ctrl+F9")
    assert messages == ["...kullanıyor olabilir: Ctrl+F9"]


def test_tray_stop_action_follows_speaking_state():
    app = wordarc.QApplication.instance() or wordarc.QApplication([])
    controller = _controller(True)
    controller.tts = mock.Mock()
    controller.tts.busy = False
    controller.tray = mock.Mock()
    controller._build_tray()
    assert controller.speak_stop_action.isEnabled() is False
    controller.tts.busy = True
    controller._refresh_stop_action()
    assert controller.speak_stop_action.isEnabled() is True


def test_ocr_result_lands_in_the_clipboard_or_the_warning_tray():

    controller = _controller(True)
    messages = []
    controller.tray = mock.Mock()
    controller.tray.isVisible.return_value = True
    controller.tray.showMessage.side_effect = \
        lambda *_a, **_k: messages.append(_a[1])
    clipboard = mock.Mock()
    with mock.patch.object(wordarc.QApplication, "clipboard",
                           return_value=clipboard):
        controller._on_screenshot_ocr("ayıklanan metin")
    clipboard.setText.assert_called_once_with("ayıklanan metin")
    assert len(messages) == 1

    clipboard.reset_mock()
    messages.clear()
    with mock.patch.object(wordarc.QApplication, "clipboard",
                           return_value=clipboard):
        controller._on_screenshot_ocr("")
    clipboard.setText.assert_not_called()
    assert len(messages) == 1, "an empty result must be reported as a warning"


def _speak_controller(**overrides):
    controller = _controller(True)
    messages = []
    controller.tray = mock.Mock()
    controller.tray.isVisible.return_value = True
    controller.tray.showMessage.side_effect = \
        lambda *_a, **_k: messages.append(_a[1])
    controller.conf = {"tts_speed": 0.9}
    controller.conf.update(overrides)
    controller.tts = mock.Mock()
    controller.tts.busy = False
    clipboard = mock.Mock()
    return controller, messages, clipboard


def test_selection_reads_at_saved_speed_without_copying():
    controller, messages, clipboard = _speak_controller(tts_speed=1.15)
    with mock.patch.object(wordarc.QApplication, "clipboard", return_value=clipboard):
        controller._read_text("Seçim")
    controller.tts.speak.assert_called_once_with("Seçim", 1.15)
    clipboard.setText.assert_not_called()
    assert not messages


def test_audio_shortcut_uses_saved_recording_devices():
    controller = _controller(True)
    controller.conf = {"mic_target": "Dictation", "audio_record_mic_target": "Desk",
                       "audio_record_system_target": "Output"}
    controller.audio_recorder = mock.Mock(active=False)
    controller._start_audio_record = mock.Mock()
    controller._toggle_audio_record()
    options = controller._start_audio_record.call_args.args[0]
    assert options["mic_target"] == "Desk"
    assert options["system_target"] == "Output"


def test_audio_controls_work_without_settings_window():
    controller = _controller(True)
    controller.settings_window = None
    controller.audio_hud = mock.Mock()
    controller.audio_recorder = mock.Mock()
    controller._refresh_tray = mock.Mock()
    controller.audio_recorder.start.return_value = False
    controller._start_audio_record({})
    controller.audio_hud.show_recording.assert_not_called()
    controller.audio_recorder.start.return_value = True
    controller._start_audio_record({})
    controller.audio_hud.show_recording.assert_called_once()
    controller._on_audio_rec_elapsed(42)
    controller.audio_hud.set_seconds.assert_called_once_with(42)
    controller._on_audio_rec_paused(True)
    controller.audio_hud.set_paused.assert_called_once_with(True)
    controller._stop_audio_record()
    controller.audio_hud.hide.assert_called_once()
    controller.audio_recorder.stop.assert_called_once()


def test_speak_empty_result_warns_without_calling_tts():

    controller, messages, clipboard = _speak_controller()
    with mock.patch.object(wordarc.QApplication, "clipboard",
                           return_value=clipboard):
        controller._on_screenshot_speak("")
    clipboard.setText.assert_not_called()
    controller.tts.speak.assert_not_called()
    assert len(messages) == 1


def test_speak_result_reads_when_tts_is_free():

    controller, messages, clipboard = _speak_controller()
    with mock.patch.object(wordarc.QApplication, "clipboard",
                           return_value=clipboard):
        controller._on_screenshot_speak("okunacak metin")
    clipboard.setText.assert_called_once_with("okunacak metin")
    controller.tts.speak.assert_called_once_with("okunacak metin", 0.9)
    assert len(messages) == 1


def test_speak_result_waits_when_tts_is_busy():

    controller, messages, clipboard = _speak_controller()
    controller.tts.busy = True
    with mock.patch.object(wordarc.QApplication, "clipboard",
                           return_value=clipboard):
        controller._on_screenshot_speak("okunacak metin")
    clipboard.setText.assert_called_once_with("okunacak metin")
    controller.tts.speak.assert_not_called()
    assert len(messages) == 1


def test_startup_registration_runs_once_and_respects_the_switch():
    with mock.patch.object(wordarc.startup, "is_enabled", return_value=False), \
         mock.patch.object(wordarc.startup, "set_enabled") as set_enabled:
        assert wordarc.ensure_startup_registration({"start_with_windows": True})
    set_enabled.assert_called_once_with(True)

    with mock.patch.object(wordarc.startup, "is_enabled", return_value=True), \
         mock.patch.object(wordarc.startup, "set_enabled") as set_enabled:
        assert not wordarc.ensure_startup_registration({"start_with_windows": True})
    set_enabled.assert_not_called()

    with mock.patch.object(wordarc.startup, "is_enabled") as is_enabled, \
         mock.patch.object(wordarc.startup, "set_enabled") as set_enabled:
        assert not wordarc.ensure_startup_registration({"start_with_windows": False})
    is_enabled.assert_not_called()
    set_enabled.assert_not_called()


def test_startup_registration_failure_never_blocks_boot():
    with mock.patch.object(wordarc.startup, "is_enabled",
                           side_effect=wordarc.startup.StartupError("locked")), \
         mock.patch.object(wordarc.startup, "set_enabled"):
        assert not wordarc.ensure_startup_registration({"start_with_windows": True})


def test_window_close_respects_close_to_tray_setting():
    with mock.patch.object(wordarc.QTimer, "singleShot",
                           side_effect=lambda _delay, callback: callback()), \
         mock.patch.object(wordarc.QSystemTrayIcon, "isSystemTrayAvailable",
                           return_value=True):
        tray_controller = _controller(True)
        tray_controller._settings_closed()
        tray_controller.app.quit.assert_not_called()

        quit_controller = _controller(False)
        quit_controller._settings_closed()
        quit_controller.app.quit.assert_called_once_with()


def test_window_close_quits_if_system_tray_is_unavailable():
    controller = _controller(True)
    with mock.patch.object(wordarc.QTimer, "singleShot",
                           side_effect=lambda _delay, callback: callback()), \
         mock.patch.object(wordarc.QSystemTrayIcon, "isSystemTrayAvailable",
                           return_value=False):
        controller._settings_closed()
    controller.app.quit.assert_called_once_with()


def test_shutdown_stops_meeting_pipeline_without_missing_cancel_method():
    controller = wordarc.WordArc.__new__(wordarc.WordArc)
    controller.screenshot_controller = mock.Mock()
    controller.evdev = mock.Mock()
    controller.cancel_hotkey = mock.Mock()
    controller.pipeline = mock.Mock()
    controller.meetings = mock.Mock(spec=["stop"])
    controller.audio_recorder = mock.Mock(spec=["stop"])
    controller.screen_recorder = mock.Mock(spec=["stop"])
    controller.state = wordarc.IDLE
    controller.meeting_state = wordarc.M_IDLE
    controller.overlay = mock.Mock()
    controller.tray = mock.Mock()

    controller.shutdown()

    controller.screenshot_controller.shutdown.assert_called_once_with()
    controller.meetings.stop.assert_called_once_with()
    controller.audio_recorder.stop.assert_called_once_with(wait=True)
    controller.screen_recorder.stop.assert_called_once_with(wait=True)
    controller.cancel_hotkey.stop.assert_called_once_with()


def test_shortcut_capture_parks_and_returns_the_global_hotkeys():
    controller = wordarc.WordArc.__new__(wordarc.WordArc)
    controller.evdev = mock.Mock()
    controller.cancel_hotkey = mock.Mock()
    controller._refresh_cancel_hotkey = mock.Mock()
    controller.conf = {"shortcut": "Ctrl+Space", "meeting_shortcut": "",
                       "screenshot_shortcut": "Ctrl+Alt+S",
                       "tts_shortcut": "Ctrl+Shift+O",
                       "tts_stop_shortcut": "Ctrl+Shift+X"}

    controller._on_shortcut_capture(True)
    controller.evdev.stop.assert_called_once_with()
    controller.cancel_hotkey.stop.assert_called_once_with()

    controller._on_shortcut_capture(False)
    controller.evdev.start.assert_called_once_with({
        "toggle": "Ctrl+Space", "meeting": "",
        "screenshot": "Ctrl+Alt+S",
        "speak": "Ctrl+Shift+O", "speak_stop": "Ctrl+Shift+X"})
    controller._refresh_cancel_hotkey.assert_called_once_with()


def test_escape_is_global_only_while_recording():
    controller = wordarc.WordArc.__new__(wordarc.WordArc)
    controller.cancel_hotkey = mock.Mock()
    controller._refresh_tray = mock.Mock()
    controller.meeting_state = wordarc.M_IDLE

    controller._set_state(wordarc.RECORDING)
    controller.cancel_hotkey.start.assert_called_once_with({"cancel": "Escape"})

    controller._set_state(wordarc.BUSY)
    controller.cancel_hotkey.stop.assert_called_once_with()


def test_escape_arms_for_meeting_and_cancels_it():
    controller = wordarc.WordArc.__new__(wordarc.WordArc)
    controller.cancel_hotkey = mock.Mock()
    controller._refresh_tray = mock.Mock()
    controller.state = wordarc.IDLE
    controller.meeting_state = wordarc.M_IDLE
    controller.meeting_message = ""

    controller._set_meeting_state(wordarc.M_RECORDING)
    controller.cancel_hotkey.start.assert_called_once_with({"cancel": "Escape"})

    controller.cancel = mock.Mock()
    controller.cancel_meeting = mock.Mock()
    controller._on_cancel_key("cancel")
    controller.cancel.assert_not_called()
    controller.cancel_meeting.assert_called_once_with()

    controller._set_meeting_state(wordarc.M_IDLE)
    controller.cancel_hotkey.stop.assert_called_once_with()


def test_escape_prefers_dictation_over_meeting():
    controller = wordarc.WordArc.__new__(wordarc.WordArc)
    controller.state = wordarc.RECORDING
    controller.meeting_state = wordarc.M_RECORDING
    controller.cancel = mock.Mock()
    controller.cancel_meeting = mock.Mock()
    controller._on_cancel_key("cancel")
    controller.cancel.assert_called_once_with()
    controller.cancel_meeting.assert_not_called()


def test_language_change_keeps_the_window_when_the_rebuild_fails():
    """The rebuild closes the old window only after the new one is up.

    Closing first left the user with nothing on screen when the build threw
    (a device rescan in a bad PortAudio state is enough), which is what a
    language change looked like: the window gone.
    """
    controller = wordarc.WordArc.__new__(wordarc.WordArc)
    old = mock.Mock()
    controller.app = mock.Mock()
    controller.settings_window = old
    controller._settings_view = None
    controller._sync_workspace = mock.Mock()
    controller._build_tray = mock.Mock()
    controller._refresh_tray = mock.Mock()

    with mock.patch.object(wordarc, "install_qt_translator"), \
         mock.patch.object(wordarc.WordArc, "open_settings",
                           side_effect=RuntimeError("no window")):
        controller._reopen_settings()

    assert controller.settings_window is old
    old.close.assert_not_called()
    old.show.assert_called_once_with()
    old.activateWindow.assert_called_once_with()
    # The tray menu speaks the new language either way.
    controller._build_tray.assert_called_once_with()


def test_language_change_swaps_the_window_and_frees_the_old_one():
    controller = wordarc.WordArc.__new__(wordarc.WordArc)
    old = mock.Mock()
    fresh = mock.Mock()
    controller.app = mock.Mock()
    controller.settings_window = old
    controller._settings_view = None
    controller._build_tray = mock.Mock()
    controller._refresh_tray = mock.Mock()

    def rebuild():
        controller.settings_window = fresh

    with mock.patch.object(wordarc, "install_qt_translator"), \
         mock.patch.object(wordarc.WordArc, "open_settings",
                           side_effect=rebuild), \
         mock.patch.object(wordarc.QTimer, "singleShot") as later:
        controller._reopen_settings()

    assert controller.settings_window is fresh
    old.blockSignals.assert_called_once_with(True)
    old.close.assert_called_once_with()
    # Deleted on the next turn of the loop, not inside the window's own signal.
    later.assert_called_once()
    assert later.call_args[0][1] == old.deleteLater


def test_language_change_hands_the_window_state_to_the_rebuild():
    controller = wordarc.WordArc.__new__(wordarc.WordArc)
    old = mock.Mock()
    controller.app = mock.Mock()
    controller.settings_window = old
    controller._settings_view = None
    controller._build_tray = mock.Mock()
    controller._refresh_tray = mock.Mock()
    view = mock.Mock()
    fresh = mock.Mock()
    handed = []

    def rebuild():
        handed.append(controller._settings_view)
        controller.settings_window = fresh

    with mock.patch.object(wordarc, "install_qt_translator"), \
         mock.patch.object(wordarc, "WindowView", return_value=view), \
         mock.patch.object(wordarc.WordArc, "open_settings",
                           side_effect=rebuild), \
         mock.patch.object(wordarc.QTimer, "singleShot"):
        controller._reopen_settings()

    assert handed == [view]


def test_a_window_opened_before_the_close_lands_is_not_dropped():
    """The 0 ms timer drops the window it was queued for, not whatever is on
    screen when it fires: a window opened in between used to be lost (and the
    quit below took the app with it)."""
    controller = wordarc.WordArc.__new__(wordarc.WordArc)
    closed = mock.Mock()
    fresh = mock.Mock()
    controller.app = mock.Mock()
    controller.settings_window = closed
    controller._quitting = False
    controller.conf = {"close_to_tray": True}
    timers = []

    with mock.patch.object(wordarc.QTimer, "singleShot",
                           side_effect=lambda _ms, fn: timers.append(fn)):
        controller._settings_closed()
    controller.settings_window = fresh
    for fn in timers:
        fn()

    assert controller.settings_window is fresh
    controller.app.quit.assert_not_called()


def test_a_late_language_change_does_not_reopen_a_closed_window():
    """A language saved from the Settings tab rebuilds the window a turn later.

    By then the window may already be closed, and opening one here would put
    back on screen a window the user has just dismissed.
    """
    controller = wordarc.WordArc.__new__(wordarc.WordArc)
    controller.app = mock.Mock()
    controller.settings_window = None
    controller._settings_view = None
    controller._build_tray = mock.Mock()
    controller._refresh_tray = mock.Mock()

    with mock.patch.object(wordarc, "install_qt_translator"), \
         mock.patch.object(wordarc.WordArc, "open_settings") as open_settings:
        controller._reopen_settings()

    open_settings.assert_not_called()
    assert controller.settings_window is None
    # The tray menu speaks the new language either way.
    controller._build_tray.assert_called_once_with()


def test_open_settings_puts_the_window_back_where_it_was_before_showing():
    """The rebuild's state is applied by open_settings, before show(), so the
    window never appears at its opening size first."""
    controller = wordarc.WordArc.__new__(wordarc.WordArc)
    controller.conf = mock.Mock()
    controller.meetings = None
    controller._last_dictation = ""
    controller.settings_window = None
    controller.screenshot_controller = mock.Mock()
    controller._sync_workspace = mock.Mock()
    controller._window_record = mock.Mock()
    controller._window_cancel = mock.Mock()
    controller._apply_settings = mock.Mock()
    controller._reopen_settings = mock.Mock()
    controller._settings_closed = mock.Mock()
    window = mock.Mock()
    view = mock.Mock()
    controller._settings_view = view

    with mock.patch.object(wordarc, "SettingsWindow", return_value=window):
        controller.open_settings()

    view.apply.assert_called_once_with(window)
    assert controller._settings_view is None, "the state outlived the open"
    window.show.assert_called_once_with()


@pytest.mark.parametrize("window_state", ["open", "closed", "destroyed", "replaced"])
def test_update_scroll_only_runs_in_the_live_settings_window(window_state):
    from PyQt6 import sip
    from PyQt6.QtCore import QEvent
    from PyQt6.QtWidgets import QApplication, QLabel, QScrollArea, QVBoxLayout, QWidget

    app = QApplication.instance() or QApplication([])
    calls = []

    class UpdateScrollArea(QScrollArea):
        def ensureWidgetVisible(self, child, xmargin, ymargin):
            calls.append(child)
            if not sip.isdeleted(self):
                super().ensureWidgetVisible(child, xmargin, ymargin)

    controller = _controller(True)
    window = QWidget()
    window.navigate_to = mock.Mock()
    layout = QVBoxLayout(window)
    scroll = UpdateScrollArea(window)
    layout.addWidget(scroll)
    content = QWidget()
    content.resize(280, 900)
    scroll.setWidget(content)
    window.update_status = QLabel("Running version", content)
    window.update_status.move(10, 820)
    window.resize(340, 240)
    controller.settings_window = window
    controller._updates_possible = lambda: True
    controller.open_settings = window.show

    try:
        controller._open_updates()
        window.navigate_to.assert_called_once_with("application")
        assert scroll.verticalScrollBar().value() == 0
        if window_state == "closed":
            window.close()
        elif window_state == "destroyed":
            window.deleteLater()
            app.sendPostedEvents(window, QEvent.Type.DeferredDelete)
            assert sip.isdeleted(window)
        elif window_state == "replaced":
            controller.settings_window = object()
        app.processEvents()

        if window_state == "open":
            assert calls == [window.update_status]
            assert scroll.verticalScrollBar().value() > 0
        else:
            assert not calls
    finally:
        if not sip.isdeleted(window):
            window.close()
            window.deleteLater()
            app.sendPostedEvents(window, QEvent.Type.DeferredDelete)


def test_restart_args_drop_one_shot_commands_and_mark_the_child():
    assert wordarc._restart_args(["wordarc.py", "toggle"]) == ["--restarted"]
    assert wordarc._restart_args(["wordarc.py", "restart"]) == ["--restarted"]
    assert wordarc._restart_args(["wordarc.py"]) == ["--restarted"]
    assert wordarc._restart_args(["wordarc.py", "--local-stt-check", "x"]) == [
        "--local-stt-check", "--restarted"]
    # An old flag never piles up over several restarts.
    assert wordarc._restart_args(["wordarc.py", "--restarted"]) == [
        "--restarted"]


def _restart_controller():
    controller = wordarc.WordArc.__new__(wordarc.WordArc)
    controller.settings_window = None
    controller.shutdown = mock.Mock()
    controller.app = mock.Mock()
    return controller


def test_restart_boots_the_child_without_a_launch_command():
    """Replaying the parent's command made the child talk to the dying
    instance and exit, so a restart closed the app instead of reloading it."""
    controller = _restart_controller()
    with mock.patch.object(wordarc, "_release_instance_mutex"), \
         mock.patch.object(wordarc, "QLocalServer"), \
         mock.patch.object(wordarc.subprocess, "Popen") as popen, \
         mock.patch.object(wordarc.sys, "argv", ["wordarc.py", "toggle"]):
        controller.restart()
    popen.assert_called_once()
    cmd = popen.call_args[0][0]
    assert cmd[0] == wordarc.sys.executable
    assert "toggle" not in cmd
    assert cmd[-1] == wordarc.RESTART_FLAG
    controller.app.quit.assert_called_once_with()


def test_restart_uses_the_exe_itself_when_frozen():
    controller = _restart_controller()
    with mock.patch.object(wordarc, "_release_instance_mutex"), \
         mock.patch.object(wordarc, "QLocalServer"), \
         mock.patch.object(wordarc.subprocess, "Popen") as popen, \
         mock.patch.object(wordarc.sys, "argv", ["WordArc.exe"]), \
         mock.patch.object(wordarc.sys, "frozen", True, create=True):
        controller.restart()
    popen.assert_called_once()
    cmd = popen.call_args[0][0]
    assert cmd[0] == wordarc.sys.executable
    assert len(cmd) == 2 and cmd[1] == wordarc.RESTART_FLAG


def test_startup_splash_renders_vector_card():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = wordarc.QApplication.instance() or wordarc.QApplication([])
    splash = wordarc._startup_splash(app)
    assert splash is not None
    pixmap = splash.pixmap()
    assert not pixmap.isNull()
    assert (pixmap.width(), pixmap.height()) == (
        wordarc.SPLASH_WIDTH, wordarc.SPLASH_HEIGHT)
    image = pixmap.toImage()
    assert image.pixelColor(4, 4).alpha() < 50  # rounded corner stays clear
    card = image.pixelColor(300, 210)
    assert card.alpha() > 200 and card.lightness() < 120  # dark card body
    splash.close()


@pytest.mark.parametrize("dpr", [1.0, 1.25, 1.5, 2.0])
def test_splash_keeps_all_four_corners_clear_at_display_scale(dpr):
    app = wordarc.QApplication.instance() or wordarc.QApplication([])
    pixmap = wordarc._splash_pixmap(dpr)
    assert pixmap.deviceIndependentSize().width() == wordarc.SPLASH_WIDTH
    image = pixmap.toImage()
    width, height = image.width(), image.height()
    for x, y in [(2, 2), (width - 3, 2), (2, height - 3),
                 (width - 3, height - 3)]:
        assert image.pixelColor(x, y).alpha() == 0
    # The right and bottom edges must exist inside the canvas, not be cropped
    # away by a second application of the display scale.
    assert image.pixelColor(width - round(4 * dpr), height // 2).alpha() > 200
    assert image.pixelColor(width // 2, height - round(4 * dpr)).alpha() > 200


def test_setup_language_arg_accepts_only_known_codes():
    assert wordarc._setup_language_arg(
        ["WordArc.exe", "--setup-language", "tr"]) == "tr"
    assert wordarc._setup_language_arg(
        ["WordArc.exe", "--setup-language", "pt-BR"]) == "pt-BR"
    assert wordarc._setup_language_arg(
        ["WordArc.exe", "--setup-language", "ptBR"]) == "pt-BR"
    assert wordarc._setup_language_arg(
        ["WordArc.exe", "--setup-language", "zhCN"]) == "zh-CN"
    assert wordarc._setup_language_arg(["WordArc.exe"]) == ""
    assert wordarc._setup_language_arg(
        ["WordArc.exe", "--setup-language", "xx"]) == ""
    assert wordarc._setup_language_arg(
        ["WordArc.exe", "--setup-language"]) == ""


def test_first_run_applies_setup_language_once():
    import i18n
    conf = mock.MagicMock()
    conf.fresh = True
    conf.get.return_value = False
    try:
        wordarc._apply_first_run_language(conf, "de")
    finally:
        i18n.set_language("en")
    assert mock.call("ui_language", "de") in conf.__setitem__.call_args_list
    assert mock.call("ui_language_explicit", True) in conf.__setitem__.call_args_list


def test_reinstall_keeps_stored_language_even_without_an_explicit_flag():
    conf = mock.MagicMock()
    conf.fresh = False
    conf.get.return_value = False
    wordarc._apply_first_run_language(conf, "tr")
    conf.__setitem__.assert_not_called()
    conf.save.assert_not_called()


def test_first_run_leaves_existing_install_alone():
    conf = mock.MagicMock()
    conf.fresh = False
    with mock.patch.object(wordarc, "_ask_first_run_language") as ask:
        wordarc._apply_first_run_language(conf, "tr")
        ask.assert_not_called()
    conf.__setitem__.assert_not_called()


def test_session_end_quits_instead_of_hiding_to_tray():
    controller = wordarc.WordArc.__new__(wordarc.WordArc)
    controller.settings_window = mock.Mock()
    controller.shutdown = mock.Mock()
    controller.app = mock.Mock()
    with mock.patch.object(wordarc.QLocalServer, "removeServer"), \
         mock.patch.object(wordarc, "_release_instance_mutex"):
        wordarc.WordArc._session_end(controller, mock.Mock())
    controller.settings_window.close.assert_called_once_with()
    controller.shutdown.assert_called_once_with()
    controller.app.quit.assert_called_once_with()


def test_setup_language_pair_is_not_a_launch_command():
    assert wordarc._launch_command(["--setup-language", "turkish"]) == ""
    assert wordarc._launch_command(["settings", "--setup-language", "turkish"]) == "settings"
    assert wordarc._launch_command(["toggle"]) == "toggle"
    assert wordarc._launch_command([]) == ""


def test_setup_language_names_map_to_codes():
    assert wordarc._setup_language_arg(["--setup-language", "turkish"]) == "tr"
    assert wordarc._setup_language_arg(["--setup-language", "english"]) == "en"
    assert wordarc._setup_language_arg(["--setup-language", "gibberish"]) == ""


def _dictation_controller(live=False):
    """A WordArc with mocked edges, real state machine and stop-tail timer."""
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    controller = wordarc.WordArc.__new__(wordarc.WordArc)
    controller.app = app
    controller.conf = {"transcribe_engine": "live" if live else "cloud"}
    controller.state = wordarc.RECORDING
    controller.meeting_state = wordarc.M_IDLE
    controller.settings_window = mock.Mock()
    controller._ducker = None
    controller.ticker = mock.Mock()
    controller.live_timer = mock.Mock()
    controller.dictation_operation = mock.Mock()
    controller.overlay = mock.Mock()
    controller.recorder = mock.Mock()
    controller.live_streamer = mock.Mock()
    controller.live_streamer.stop.return_value = None
    controller.live_session = mock.Mock()
    controller.live_keys = []
    controller.live_start_slot = 0
    controller._live_generation = 0
    controller._live_opener = None
    controller._live_finisher = None
    controller._finishing_session = None
    controller._stop_tail = QTimer()
    controller._stop_tail.setSingleShot(True)
    controller._stop_tail.timeout.connect(controller._on_stop_tail)
    controller._stop_tail_job = None
    controller._sync_workspace = mock.Mock()
    controller._refresh_cancel_hotkey = mock.Mock()
    controller._refresh_tray = mock.Mock()
    return controller


def test_stop_tail_leaves_time_for_the_last_word():
    # 400 ms: a trailing syllable fits, a full second would feel laggy.
    assert wordarc.STOP_TAIL_MS == 400


def test_stop_keeps_the_microphone_open_until_the_tail_fires():
    controller = _dictation_controller()
    controller.stop()
    # Nothing is closed at the keypress: the take keeps capturing.
    controller.recorder.stop.assert_not_called()
    assert controller._stop_tail_job == "file"
    assert controller._stop_tail.isActive()
    controller._on_stop_tail()
    controller.recorder.stop.assert_called_once_with()


def test_cancel_during_the_tail_drops_the_take():
    controller = _dictation_controller()
    controller.stop()
    controller.cancel()
    controller.recorder.cancel.assert_called_once_with()
    assert controller._stop_tail_job is None
    assert controller.state == wordarc.IDLE
    controller._on_stop_tail()
    controller.recorder.stop.assert_not_called()


def test_stale_tail_after_an_error_closes_nothing():
    controller = _dictation_controller()
    controller.stop()
    controller.state = wordarc.IDLE
    controller._on_stop_tail()
    controller.recorder.stop.assert_not_called()
    assert controller._stop_tail_job is None


def test_live_stop_closes_the_streamer_after_the_tail():
    controller = _dictation_controller(live=True)
    controller.stop()
    controller.live_streamer.stop.assert_not_called()
    assert controller._stop_tail_job == "live"
    controller._on_stop_tail()
    controller.live_streamer.stop.assert_called_once_with()
