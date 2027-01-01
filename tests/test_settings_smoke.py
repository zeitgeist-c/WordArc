import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pathlib
import time
import threading
import tempfile
import unittest
from unittest import mock

from PyQt6.QtCore import QRect, QEvent, QTimer, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QImage
from PyQt6.QtWidgets import QApplication, QComboBox, QPushButton

import audio
import config as cfg
import i18n
import localspeech
import settings_ui
import screenshot_capture
from i18n import t


def _fully_on_screen(window, widget):
    """The widget's whole rectangle shows without scrolling, not just its
    visible flag: every ancestor scroller viewport must contain it."""
    if not widget.isVisibleTo(window):
        return False
    from PyQt6.QtCore import QPoint, QRect
    box = QRect(window.mapFrom(widget, QPoint(0, 0)), widget.size())
    node = widget.parentWidget()
    while node is not None and node is not window:
        if isinstance(node, settings_ui.QScrollArea):
            view = node.viewport()
            seen = QRect(window.mapFrom(view, QPoint(0, 0)), view.size())
            if not seen.contains(box):
                return False
        node = node.parentWidget()
    return True


def _gemini_card_texts(window):
    """Joined label texts of each key card, in order (empty hint skipped)."""
    texts = []
    layout = window.gemini_cards_layout
    for pos in range(layout.count()):
        widget = layout.itemAt(pos).widget()
        if widget is None or widget is window.gemini_empty_label:
            continue
        texts.append(" | ".join(
            label.text()
            for label in widget.findChildren(settings_ui.QLabel)))
    return texts


class TestSettingsSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        self.patchers = [
            mock.patch.object(cfg, "CONFIG_DIR", root / "cfg"),
            mock.patch.object(cfg, "CONFIG_FILE", root / "cfg" / "config.json"),
            mock.patch.object(cfg, "DATA_DIR", root / "data"),
            mock.patch.object(cfg, "HISTORY_FILE", root / "data" / "history.jsonl"),
            mock.patch.object(cfg, "MEETINGS_DIR", root / "data" / "meetings"),
            mock.patch.object(cfg, "MEETINGS_FILE", root / "data" / "meetings.jsonl"),
            mock.patch.object(cfg.credential_store, "read", return_value=""),
            mock.patch.object(cfg.credential_store, "read_all", return_value=[]),
            mock.patch.object(cfg.credential_store, "write_all"),
            mock.patch.object(settings_ui.audio, "list_sources", return_value=[]),
            mock.patch.object(settings_ui.audio, "refresh_devices"),
            mock.patch.object(settings_ui.audio, "list_monitors", return_value=[]),
            mock.patch.object(settings_ui.startup, "is_enabled", return_value=True),
            mock.patch.object(settings_ui.startup, "set_enabled"),
            mock.patch.object(localspeech.vulkan_speech, "available", return_value=False),
        ]
        for patcher in self.patchers:
            patcher.start()
        self.window = settings_ui.SettingsWindow(cfg.Config(), "wordarc toggle")

    def tearDown(self):
        self.wait_local_inspection()
        self.window.close()
        self.window.deleteLater()
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        for patcher in reversed(self.patchers):
            patcher.stop()
        self.tmp.cleanup()

    def wait_local_inspection(self):
        deadline = time.monotonic() + 5
        while self.window._local_pending and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertFalse(self.window._local_pending)

    def test_settings_construct_with_secure_defaults(self):
        window = self.window
        self.assertTrue(window.windowTitle().startswith("WordArc"))
        self.assertGreaterEqual(window.width(), 920)
        self.assertGreaterEqual(window.height(), 700)
        self.assertEqual([window.nav.item(index).data(Qt.ItemDataRole.UserRole)
                          for index in range(window.nav.count())],
                         ["notes", "dictation", "meeting", "audio_file", "speak",
                          "audio_record", "screen_record",
                          "screenshot", "settings"])
        self.assertEqual(window.current_page(), "notes")
        self.assertFalse(window.history_enabled.isChecked())
        self.assertTrue(window.start_with_windows.isChecked())
        flags = window.windowFlags()
        self.assertTrue(flags & Qt.WindowType.WindowMinimizeButtonHint)
        self.assertTrue(flags & Qt.WindowType.WindowMaximizeButtonHint)
        self.assertTrue(window.close_to_tray.isChecked())
        self.assertEqual(_gemini_card_texts(window), [])
        self.assertFalse(window.gemini_empty_label.isHidden())
        self.assertEqual(window.transcribe_model.currentText(),
                         "gemini-3.5-flash-lite")
        self.assertIs(window.general_theme, window.header_theme)
        window.header_theme.click()
        self.assertEqual(window.conf["theme_mode"], "light")
        self.assertEqual(self.app.property("wordarcTheme"), "light")


    def test_slow_driver_probe_keeps_window_and_event_loop_responsive(self):
        entered, release = threading.Event(), threading.Event()
        threads = []
        def slow_probe(_preference):
            threads.append(threading.get_ident())
            entered.set()
            release.wait(3)
            return "cpu", "int8"
        ticks = []
        with mock.patch.object(localspeech, "get_best_device", side_effect=slow_probe):
            try:
                self.window.transcribe_engine.setCurrentIndex(
                    self.window.transcribe_engine.findData("local"))
                self.assertTrue(entered.wait(1))
                QTimer.singleShot(0, lambda: ticks.append(True))
                self.app.processEvents()
                self.assertEqual(ticks, [True])
                self.assertNotEqual(threads[0], threading.get_ident())
                self.assertFalse(self.window.local_download_button.isEnabled())
                # Changing engine while the driver is pending stays usable.
                self.window.transcribe_engine.setCurrentIndex(
                    self.window.transcribe_engine.findData("cloud"))
                self.app.processEvents()
                self.assertFalse(self.window.local_row.isVisibleTo(self.window))
            finally:
                release.set()
                self.wait_local_inspection()

    def test_active_work_survives_navigation(self):
        """Recording state and results live in the window, not the visible
        page: walking every page and section mid-recording must lose nothing."""
        window = self.window
        window.set_recording_state("dictation", "recording")
        window.set_recording_state("meeting", "recording")
        window.set_dictation_result("partial take")
        for page_id, _title, _desc in settings_ui.SettingsWindow.TOOL_PAGES:
            self.assertTrue(window.navigate_to(page_id))
            self.app.processEvents()
        for section_id, _title in settings_ui.SettingsWindow.SETTINGS_SECTIONS:
            self.assertTrue(window.navigate_to("settings", section_id))
            self.app.processEvents()
        self.assertEqual(window.dictation_runtime_state, "recording")
        self.assertEqual(window.meeting_runtime_state, "recording")
        self.assertEqual(window.dictation_output.toPlainText(), "partial take")
        window.navigate_to("dictation")
        self.app.processEvents()
        self.assertTrue(window.dictation_cancel_button.isVisibleTo(window))
        self.assertEqual(window.dictation_record_button.text(),
                         t("Stop and transcribe"))

    def test_every_language_opens_every_page_with_known_keys(self):
        """All 13 UI languages walk all pages and sections; every key the
        walk touches must already sit in the translation table."""
        from tests.test_i18n import UNTRANSLATED
        used = {}  # language code -> set of keys the walk rendered in it
        real_t = settings_ui.t

        def spy(text, **kwargs):
            used.setdefault(i18n.language(), set()).add(text)
            return real_t(text, **kwargs)

        with mock.patch.object(settings_ui, "t", spy):
            for code, _code_label in i18n.LANGUAGES:
                # Fresh configs default to English and reset the global on
                # load, so the language must be set after the config exists.
                conf = cfg.Config()
                conf["ui_language"] = code
                i18n.set_language(code)
                window = settings_ui.SettingsWindow(conf, "wordarc toggle")
                try:
                    # The walk really runs in this language, not in a
                    # reset-to-English window.
                    self.assertEqual(i18n.language(), code)
                    self.assertEqual(window.nav.item(0).text(), t("Notes"))
                    for page_id, _t, _d in settings_ui.SettingsWindow.TOOL_PAGES:
                        self.assertTrue(window.navigate_to(page_id), (code, page_id))
                        self.app.processEvents()
                    for section_id, _t in settings_ui.SettingsWindow.SETTINGS_SECTIONS:
                        self.assertTrue(window.navigate_to("settings", section_id),
                                        (code, section_id))
                        self.app.processEvents()
                    # Both rails fit every title in this language.
                    for rail in (window.nav, window.settings_section_list):
                        metrics = rail.fontMetrics()
                        for row in range(rail.count()):
                            text = rail.item(row).text()
                            self.assertLessEqual(
                                metrics.horizontalAdvance(text),
                                rail.viewport().width(), (code, text))
                    window.model_setup.setCurrentIndex(1)
                    self.app.processEvents()
                    window.model_setup.setCurrentIndex(0)
                    self.app.processEvents()
                finally:
                    window.close()
                    window.deleteLater()
                    self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        i18n.set_language("en")
        self.assertEqual(set(used), {code for code, _ in i18n.LANGUAGES})
        # Language-picker rows wear each language's own name on purpose.
        own_names = {label for label, _code in settings_ui.UI_LANGUAGES}
        unknown = []
        for code, keys in used.items():
            if code == "en":
                continue  # English is the source; untranslated is correct.
            table = i18n.TABLES.get(code, {})
            for key in keys:
                if key in table or key in UNTRANSLATED or key in own_names:
                    continue
                # Every table carries the full TR-sourced key set; a miss
                # here renders English inside a non-English window.
                unknown.append(f"{code}: {key!r}")
        self.assertFalse(unknown,
                         f"keys missing from their language table: {unknown}")

    def test_navigation_selects_exact_page(self):
        window = self.window
        self.assertTrue(window.navigate_to("meeting"))
        self.assertEqual(window.current_page(), "meeting")
        # Absorbed pages land on the tool that holds them.
        self.assertTrue(window.navigate_to("minutes"))
        self.assertEqual(window.current_page(), "meeting")
        self.assertTrue(window.navigate_to("history"))
        self.assertEqual(window.current_page(), "dictation")
        self.assertTrue(window.navigate_to("shared_ai"))
        self.assertEqual(window.current_page(), "settings")
        self.assertEqual(window.current_section(), "audio_models")
        self.assertTrue(window.navigate_to("application"))
        self.assertEqual(window.current_page(), "settings")
        self.assertEqual(window.current_section(), "application")
        self.assertFalse(window.navigate_to("agent"))
        self.assertEqual(
            [window.nav.item(index).text() for index in range(window.nav.count())],
            [t("Notes"), t("Dictation"), t("Meeting"), t("Audio file"), t("Speak"),
             t("Audio recording"), t("Screen recording"),
             t("Screenshot"), t("Settings")],
        )
        self.assertTrue(window.navigate_to("screenshot"))
        self.assertEqual(window.current_page(), "screenshot")
        self.assertEqual(window.screenshot_shortcut.currentText(), "Ctrl+Alt+S")

    def test_noop_save_preserves_every_config_key_and_leaves_startup_alone(self):
        window = self.window
        before = dict(window.conf.data)
        applied = mock.Mock()
        window.applied.connect(applied)
        with mock.patch.object(settings_ui.startup, "set_enabled") as startup_set, \
             mock.patch.object(settings_ui, "info_box"):
            window._save()
        self.assertEqual(window.conf.data, before)
        startup_set.assert_not_called()
        cfg.credential_store.write_all.assert_called_once_with([])
        applied.assert_called_once_with()

    def test_failed_first_read_never_marks_empty_list_trusted(self):
        # The exact review finding: the load-time read fails (empty
        # list) while the save-time read succeeds (keys exist). The
        # empty list must stay untrusted and the save must be blocked.
        failed = cfg.credential_store.CredentialError("locked")
        with mock.patch.object(cfg.credential_store, "read_all",
                               side_effect=[failed, ["vault-key"]]), \
             mock.patch.object(settings_ui, "warn_box") as warned:
            loaded = settings_ui.SettingsWindow(cfg.Config(),
                                                "wordarc toggle")
            try:
                self.assertEqual(loaded._gemini_keys, [])
                self.assertFalse(loaded._gemini_keys_trusted)
                self.assertFalse(loaded._save())
            finally:
                loaded.close()
                loaded.deleteLater()
                self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        warned.assert_called_once()
        cfg.credential_store.write_all.assert_not_called()

    def test_deliberate_key_removal_still_saves_empty_list(self):
        # Trusted load plus an explicit UI removal: clearing the last
        # key on purpose must still write the empty list through.
        with mock.patch.object(cfg.credential_store, "read_all",
                               return_value=["k1"]), \
             mock.patch.object(settings_ui.startup, "set_enabled"), \
             mock.patch.object(settings_ui, "info_box"):
            loaded = settings_ui.SettingsWindow(cfg.Config(),
                                                "wordarc toggle")
            try:
                self.assertEqual(loaded._gemini_keys, ["k1"])
                self.assertTrue(loaded._gemini_keys_trusted)
                loaded._remove_gemini_key(0)
                self.assertEqual(loaded._gemini_keys, [])
                self.assertTrue(loaded._save(quiet=True))
            finally:
                loaded.close()
                loaded.deleteLater()
                self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        cfg.credential_store.write_all.assert_called_once_with([])

    def test_partial_vault_read_cannot_replace_a_complete_keyring(self):
        failed = cfg.credential_store.CredentialError("locked")
        with mock.patch.object(cfg.credential_store, "read_all",
                               side_effect=[failed, ["first", "second"]]), \
             mock.patch.object(cfg.credential_store, "read", return_value="first"), \
             mock.patch.object(settings_ui, "warn_box") as warned:
            loaded = settings_ui.SettingsWindow(cfg.Config(), "wordarc toggle")
            try:
                self.assertEqual(loaded._gemini_keys, ["first"])
                self.assertFalse(loaded._gemini_keys_trusted)
                self.assertFalse(loaded._save(quiet=True))
            finally:
                loaded.close()
                loaded.deleteLater()
                self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        warned.assert_called_once()
        cfg.credential_store.write_all.assert_not_called()
        settings_ui.startup.set_enabled.assert_not_called()

    def test_save_requires_a_complete_snapshot_to_roll_back_key_changes(self):
        window = self.window
        failed = cfg.credential_store.CredentialError("locked")
        with mock.patch.object(cfg.credential_store, "read_all", side_effect=failed), \
             mock.patch.object(settings_ui, "warn_box") as warned:
            self.assertFalse(window._save(quiet=True))
        warned.assert_called_once()
        cfg.credential_store.write_all.assert_not_called()
        settings_ui.startup.set_enabled.assert_not_called()

    def test_saving_other_settings_does_not_write_startup_registration(self):
        self.window.close_to_tray.setChecked(False)
        with mock.patch.object(settings_ui.startup, "set_enabled",
                               side_effect=settings_ui.startup.StartupError("denied")) as startup:
            self.assertTrue(self.window._save(quiet=True))
        startup.assert_not_called()
        self.assertFalse(self.window.conf["close_to_tray"])

    def test_failed_settings_write_restores_startup_registration(self):
        self.window.start_with_windows.setChecked(False)
        with mock.patch.object(self.window.conf, "save", side_effect=OSError("disk full")), \
             mock.patch.object(settings_ui, "warn_box"), \
             mock.patch.object(settings_ui.startup, "set_enabled") as startup:
            self.assertFalse(self.window._save(quiet=True))
        self.assertEqual(startup.call_args_list, [mock.call(False), mock.call(True)])
        self.assertTrue(self.window.conf["start_with_windows"])

    def test_screen_record_target_picker_loads_the_requested_target_type(self):
        window = self.window
        targets = settings_ui.window_targets
        with mock.patch.object(targets, "list_windows", return_value=[
                targets.WindowTarget(42, "Test editor", "test.exe", QRect(), False),
        ]), mock.patch.object(targets, "list_browser_tabs", return_value=[
                targets.TabTarget(43, "Test browser", "Test page", True, QRect()),
        ]):
            window.show_screen_record_target_picker("window")
            self.assertEqual(window.current_page(), "screen_record")
            self.assertTrue(window.screen_rec_mode_buttons["window"].isChecked())
            self.assertEqual(window.screen_rec_window.currentData(), 42)
            window.show_screen_record_target_picker("tab")
            self.assertTrue(window.screen_rec_mode_buttons["tab"].isChecked())
            self.assertEqual(window.screen_rec_tab.currentData(),
                             (43, "Test page", QRect()))

    def test_agent_surface_is_gone_and_legacy_values_survive_save(self):
        window = self.window
        window.conf["assistant_provider"] = "codex"
        window.conf["assistant_prompt"] = "legacy custom prompt"
        self.assertFalse(window.navigate_to("agent"))
        with mock.patch.object(settings_ui.startup, "set_enabled"), \
             mock.patch.object(settings_ui, "info_box"):
            window._save()
        self.assertEqual(window.conf["assistant_provider"], "codex")
        self.assertEqual(window.conf["assistant_prompt"], "legacy custom prompt")

    def test_screenshot_preferences_round_trip_and_own_tab(self):
        window = self.window
        self.assertTrue(window.navigate_to("screenshot"))
        self.assertEqual(window.current_page(), "screenshot")
        window.screenshot_shortcut.setCurrentText("Ctrl+Alt+S")
        window.screenshot_directory.setText("C:/Screenshots")
        window.screenshot_format.setCurrentIndex(
            window.screenshot_format.findData("JPEG"))
        with mock.patch.object(settings_ui.startup, "set_enabled"), \
             mock.patch.object(settings_ui, "info_box"):
            window._save(quiet=True)
        self.assertEqual(window.conf["screenshot_shortcut"], "Ctrl+Alt+S")
        self.assertEqual(window.conf["screenshot_directory"], "C:/Screenshots")
        self.assertEqual(window.conf["screenshot_format"], "JPEG")
        loaded = settings_ui.SettingsWindow(window.conf, "wordarc toggle")
        try:
            self.assertEqual(loaded.screenshot_shortcut.currentText(), "Ctrl+Alt+S")
            self.assertEqual(loaded.screenshot_directory.text(), "C:/Screenshots")
            self.assertEqual(loaded.screenshot_format.currentData(), "JPEG")
        finally:
            loaded.close()
            loaded.deleteLater()
            self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_shortcuts_page_edits_the_same_shortcut_as_the_tool(self):
        window = self.window
        mirrors = {partner: mirror for mirror, partner in window._shortcut_mirrors}
        # Every global shortcut has an editable row, the new one included.
        for attr in ("shortcut", "meeting_shortcut", "tts_shortcut",
                     "tts_stop_shortcut", "screenshot_shortcut",
                     "all_screens_shortcut", "audio_record_shortcut",
                     "screen_record_shortcut"):
            self.assertIn(getattr(window, attr), mirrors, attr)
        # Tool box -> Shortcuts page.
        window.tts_shortcut.assign("Ctrl+Alt+R")
        self.assertEqual(mirrors[window.tts_shortcut].currentText(), "Ctrl+Alt+R")
        # Shortcuts page -> tool box, and Save writes the shared value.
        mirrors[window.all_screens_shortcut].assign("Shift+F12")
        mirrors[window.shortcut].assign("")
        self.assertEqual(window.all_screens_shortcut.currentText(), "Shift+F12")
        with mock.patch.object(settings_ui.startup, "set_enabled"), \
             mock.patch.object(settings_ui, "info_box"):
            self.assertTrue(window._save(quiet=True))
        self.assertEqual(window.conf["all_screens_shortcut"], "Shift+F12")
        self.assertEqual(window.conf["tts_shortcut"], "Ctrl+Alt+R")
        self.assertEqual(window.conf["shortcut"], "Ctrl+Space")
        self.assertEqual(window.shortcut.currentText(), "Ctrl+Space")
        self.assertEqual(mirrors[window.shortcut].currentText(), "Ctrl+Space")
        # Clearing from the page clears the tool's box too.
        mirrors[window.tts_shortcut].assign("")
        self.assertEqual(window.tts_shortcut.currentText(), "")

    def test_shortcut_controls_fit_at_narrow_and_wide_window_sizes(self):
        window = self.window
        window.show()
        window.navigate_to("settings", "shortcuts")
        for width in (window.width(), 520, 1400):
            with self.subTest(width=width):
                window.resize(width, 750)
                for _ in range(6):
                    self.app.processEvents()
                for field, _partner in window._shortcut_mirrors:
                    row = field.parentWidget()
                    boxes = [widget.geometry() for widget in
                             [field, *row.findChildren(QPushButton)]]
                    for index, box in enumerate(boxes):
                        self.assertTrue(row.rect().contains(box), (row.rect(), box))
                        for other in boxes[index + 1:]:
                            self.assertFalse(box.intersects(other),
                                             (row.rect(), box, other))
                bar = window._settings_scroller.verticalScrollBar()
                bar.setValue(bar.maximum())
                self.app.processEvents()
                self.assertTrue(_fully_on_screen(window, field.line))

    def test_menus_and_sections_end_at_their_content(self):
        window = self.window
        window.resize(1300, 1000)
        window.show()
        window.navigate_to("settings", "api_keys")
        for _ in range(4):
            self.app.processEvents()
        for rail in (window.nav, window.settings_section_list):
            last = rail.item(rail.count() - 1)
            self.assertLessEqual(rail.height(), rail.content_height() + 1)
            self.assertGreaterEqual(rail.viewport().height(),
                                    rail.visualItemRect(last).bottom())
        # A short section is not stretched to the tallest one's height.
        page = window.settings_sections.currentWidget()
        self.assertLess(window.settings_sections.sizeHint().height(),
                        window.settings_sections.widget(
                            window._section_index["application"]).sizeHint().height())
        self.assertEqual(window.settings_sections.sizeHint().height(),
                         page.sizeHint().height())
        window.hide()

    def test_duplicate_shortcuts_are_rejected_before_changing_config(self):
        window = self.window
        window.shortcut.setCurrentText("Ctrl+Print")
        window.screenshot_shortcut.setCurrentText("Control+PrintScreen")
        before = dict(window.conf.data)
        with mock.patch.object(settings_ui, "warn_box") as warning:
            self.assertFalse(window._save(quiet=True))
        warning.assert_called_once()
        self.assertEqual(window.conf.data, before)

    def test_capture_controller_shutdown_does_not_restore_hidden_window(self):
        owner = settings_ui.QWidget()
        owner.show()
        owner.hide()
        controller = screenshot_capture.ScreenshotController(self.window.conf)
        controller._hidden_owner = owner
        controller.shutdown()
        self.assertFalse(owner.isVisible())
        owner.close()
        controller.deleteLater()

    def test_screenshot_values_save_from_the_overlay_without_global_settings_save(self):
        image = QImage(12, 8, QImage.Format.Format_RGB32)
        image.fill(QColor("#235577"))
        controller = screenshot_capture.ScreenshotController(self.window.conf)
        self.addCleanup(controller.deleteLater)
        controller.preferences_saved.connect(
            lambda folder, fmt: (self.window.screenshot_directory.setText(folder),
                                 settings_ui.SettingsWindow._select_data(
                                     self.window.screenshot_format, fmt)))
        self.window.conf.save = mock.Mock()
        with tempfile.TemporaryDirectory() as folder:
            target = str(pathlib.Path(folder) / "capture.png")
            with mock.patch.object(screenshot_capture.QFileDialog, "getSaveFileName",
                                   return_value=(target, "PNG image (*.png)")):
                controller._on_overlay_save(image)
            self.app.processEvents()
            self.app.processEvents()
            self.assertTrue(pathlib.Path(target).is_file())
            self.assertEqual(self.window.screenshot_directory.text(), folder)
            self.assertEqual(self.window.screenshot_format.currentData(), "PNG")
            self.window.conf.save.assert_called_once_with()
        controller.close()

    def test_cleanup_master_switch_sets_all_three_tabs(self):
        window = self.window
        window.cleanup_enabled.setChecked(False)
        window.meeting_cleanup.setChecked(False)
        window.file_cleanup.setChecked(False)
        window._refresh_cleanup_all()
        self.assertFalse(window.cleanup_all.isChecked())
        window.cleanup_all.setChecked(True)
        self.assertTrue(window.cleanup_enabled.isChecked())
        self.assertTrue(window.meeting_cleanup.isChecked())
        self.assertTrue(window.file_cleanup.isChecked())
        window.meeting_cleanup.setChecked(False)
        window._refresh_cleanup_all()
        self.assertFalse(window.cleanup_all.isChecked())
        window.cleanup_all.setChecked(True)
        window.cleanup_all.setChecked(False)
        self.assertFalse(window.cleanup_enabled.isChecked())
        self.assertFalse(window.file_cleanup.isChecked())

    def test_cleanup_master_switch_loads_from_saved_tabs(self):
        window = self.window
        window.conf.data["cleanup_enabled"] = True
        window.conf.data["meeting_cleanup"] = True
        window.conf.data["file_cleanup"] = True
        window._load()
        self.assertTrue(window.cleanup_all.isChecked())

    def test_cleanup_master_follows_single_tab_without_manual_refresh(self):
        window = self.window
        window.cleanup_all.setChecked(True)
        # The user unchecks one tab: no manual refresh call, and the other
        # tabs must stay on (no cascade through the master switch).
        window.cleanup_enabled.setChecked(False)
        self.assertFalse(window.cleanup_all.isChecked())
        self.assertTrue(window.meeting_cleanup.isChecked())
        self.assertTrue(window.file_cleanup.isChecked())
        scope = window.cleanup_scope.text()
        self.assertIn(t("Meeting"), scope)
        self.assertNotIn(f"<s>{t('Meeting')}</s>", scope)
        self.assertIn(f"<s>{t('Dictation')}</s>", scope)
        window.cleanup_enabled.setChecked(True)
        self.assertTrue(window.cleanup_all.isChecked())

    def test_card_test_button_reports_result(self):
        window = self.window
        window._gemini_keys = ["key-1-aaaa"]
        window._refresh_gemini_keys()
        with mock.patch.object(settings_ui.api, "gemini_models",
                               return_value=["m1", "m2"]):
            window._test_gemini(0)
            deadline = time.monotonic() + 5
            while window._gemini_testing is not None \
                    and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.005)
        self.assertIsNone(window._gemini_testing)
        self.assertIn("2", window.gemini_test_label.text())

    def test_gemini_keys_can_be_reordered_without_showing_secrets(self):
        window = self.window
        window._gemini_keys = ["primary-secret", "backup-secret"]
        window._gemini_labels = ["", ""]
        window._refresh_gemini_keys(1)
        texts = _gemini_card_texts(window)
        self.assertEqual(len(texts), 2)
        self.assertNotIn("primary-secret", texts[0])
        self.assertNotIn("backup-secret", texts[1])
        window._move_gemini_key(1, -1)
        self.assertEqual(window._gemini_keys, ["backup-secret", "primary-secret"])

    def test_startup_failure_does_not_report_success_or_apply(self):
        window = self.window
        window.start_with_windows.setChecked(False)
        applied = mock.Mock()
        window.applied.connect(applied)
        with mock.patch.object(
            settings_ui.startup, "set_enabled",
            side_effect=settings_ui.startup.StartupError("registry failed"),
        ), mock.patch.object(settings_ui, "warn_box") as warning, \
             mock.patch.object(settings_ui, "info_box") as information:
            window._save()
        warning.assert_called_once()
        information.assert_not_called()
        applied.assert_not_called()

    def test_confirm_buttons_speak_the_ui_language(self):
        import i18n
        previous = i18n.language()
        i18n.set_language("tr")
        try:
            box = settings_ui.QMessageBox(
                settings_ui.QMessageBox.Icon.Question, "t", "t",
                settings_ui.QMessageBox.StandardButton.Yes
                | settings_ui.QMessageBox.StandardButton.No)
            settings_ui._box_button_texts(box)
            yes = box.button(settings_ui.QMessageBox.StandardButton.Yes)
            no = box.button(settings_ui.QMessageBox.StandardButton.No)
            self.assertEqual(yes.text(), "Evet")
            self.assertEqual(no.text(), "Hayır")
            with mock.patch.object(
                settings_ui.QMessageBox, "exec",
                return_value=settings_ui.QMessageBox.StandardButton.Yes,
            ):
                self.assertTrue(settings_ui.confirm_box(None, "t", "t"))
        finally:
            i18n.set_language(previous)

    def test_minimum_size_has_no_horizontal_or_nested_page_scrollers(self):
        window = self.window
        # The window must shrink to its floor for small screens.
        self.assertLessEqual(window.minimumWidth(), 520)
        self.assertLessEqual(window.minimumHeight(), 400)
        window.resize(520, 400)
        window.show()
        for page_id, _title, _desc in settings_ui.SettingsWindow.TOOL_PAGES:
            window.navigate_to(page_id)
            self.app.processEvents()
        for index in range(window.pages.count()):
            for scroller in window.pages.widget(index).findChildren(
                    settings_ui.QScrollArea):
                self.assertEqual(
                    scroller.horizontalScrollBar().maximum(), 0, index
                )

    def test_dictation_first_view_holds_action_status_and_result(self):
        window = self.window
        window.resize(1040, 760)
        window.show()
        window.navigate_to("dictation")
        self.app.processEvents()
        # Daily controls stay on the page: action, status, result, history.
        for control in (window.dictation_record_button,
                        window.dictation_record_status,
                        window.mic, window.language,
                        window.cleanup_enabled,
                        window.dictation_output, window.history):
            self.assertTrue(control.isVisibleTo(window), control)
            self.assertTrue(_fully_on_screen(window, control), control)
        # Rare controls and shortcut moved to the tool's own settings drawer.
        self.assertFalse(window.shortcut.isVisibleTo(window))
        self.assertFalse(window.max_seconds.isVisibleTo(window))
        self.assertFalse(window.auto_paste.isVisibleTo(window))
        window.navigate_to("settings", "dictation")
        self.app.processEvents()
        for control in (window.max_seconds, window.auto_paste,
                        window.translate_enabled, window.translate_mode):
            self.assertTrue(control.isVisibleTo(window), control)

    def test_every_tool_page_has_one_header_settings_entry(self):
        window = self.window
        window.show()
        sizes = set()
        for page_id, _section_id, button_key in (
                ("notes", "notes", "Notes settings"),
                ("dictation", "dictation", "Dictation settings"),
                ("meeting", "meeting", "Meeting settings"),
                ("audio_file", "audio_file", "Audio file settings"),
                ("speak", "speak", "Speak settings"),
                ("audio_record", "audio_record", "Audio recording settings"),
                ("screen_record", "screen_record", "Screen recording settings"),
                ("screenshot", "screenshot", "Screenshot settings")):
            window.navigate_to(page_id)
            self.app.processEvents()
            entry = window.tool_settings_button
            self.assertEqual(entry.text(), t(button_key), page_id)
            self.assertTrue(_fully_on_screen(window, entry), page_id)
            drawer = window._drawers[page_id]
            self.assertIsInstance(drawer, settings_ui.QDialog, page_id)
            self.assertFalse(drawer.isVisible(), page_id)
            entry.click()
            self.app.processEvents()
            self.assertEqual(window.current_page(), page_id)
            self.assertTrue(drawer.isVisible(), page_id)
            sizes.add((drawer.width(), drawer.height()))
            entry.click()
            self.app.processEvents()
            self.assertFalse(drawer.isVisible(), page_id)
        self.assertEqual(len(sizes), 1, f"Popup sizes diverged: {sizes}")
        self.assertEqual(next(iter(sizes)), (720, 560))

    def test_header_buttons_toggle_and_persist(self):
        # QMenu.exec() stays modal offscreen; the same flow (_apply_lang) is
        # run through a stub that behaves as if the language was picked in the
        # menu.
        window = self.window
        fired = []
        window.language_changed.connect(lambda: fired.append(True))
        self.assertEqual(window.header_lang.text(), "English")

        def _click_as(lang):
            # The bound-method copy taken at connect time is not affected by
            # the class patch; _apply_lang runs as if the language had been
            # picked in the menu.
            window.header_lang.clicked.disconnect()
            window.header_lang.clicked.connect(lambda: window._apply_lang(lang))
            window.header_lang.click()

        _click_as("tr")
        self.assertEqual(window.conf["ui_language"], "tr")
        self.assertTrue(fired)
        window = self.window
        self.assertEqual(window.header_lang.text(), "Türkçe")
        _click_as("en")
        self.assertEqual(window.conf["ui_language"], "en")
        self.assertEqual(window.header_theme.text(), t("Dark"))
        window.header_theme.click()
        self.assertEqual(window.conf["theme_mode"], "light")
        self.assertEqual(window.header_theme.text(), t("Light"))
        # The theme applies app-wide: leave the default behind, or every
        # later window in the session inherits light metrics.
        window.header_theme.click()
        self.assertEqual(window.conf["theme_mode"], "dark")

    def test_file_tab_holds_pick_and_transcript_only(self):
        window = self.window
        window.navigate_to("audio_file")
        workspace = window.pages.currentWidget().findChild(settings_ui.Workspace)
        cards = workspace.findChildren(settings_ui.QGroupBox)
        titles = [card.title() for card in cards]
        for expected in ("Audio file", "Transcript"):
            self.assertIn(t(expected), titles)
        self.assertTrue(window.file_drop.acceptDrops())
        for moved in ("Options", "Audio file cleanup"):
            self.assertNotIn(t(moved), titles)
        window.navigate_to("settings", "audio_file")
        self.app.processEvents()
        drawer = window._drawers["audio_file"]
        titles = [card.title() for card in
                  drawer.findChildren(settings_ui.QGroupBox)]
        for expected in ("Options", "Audio file cleanup"):
            self.assertIn(t(expected), titles)

    def test_meeting_tab_holds_sources_names_and_minutes_only(self):
        window = self.window
        window.navigate_to("meeting")
        workspace = window.pages.currentWidget().findChild(settings_ui.Workspace)
        cards = workspace.findChildren(settings_ui.QGroupBox)
        titles = [card.title() for card in cards]
        for expected in ("Sound", "Who is talking", "Minutes"):
            self.assertIn(t(expected), titles)
        for moved in ("Recording", "Minutes instruction"):
            self.assertNotIn(t(moved), titles)
        window.navigate_to("settings", "meeting")
        self.app.processEvents()
        drawer = window._drawers["meeting"]
        titles = [card.title() for card in
                  drawer.findChildren(settings_ui.QGroupBox)]
        for expected in ("Recording", "Minutes", "Minutes instruction"):
            self.assertIn(t(expected), titles)

    def test_device_names_are_listed_whole(self):
        """A long device name is shown as it is; the list opens wide for it."""
        window = self.window
        long_name = "Mikrofon (3- USBGH8-Plus-7.1-ENC) (Windows DirectSound)"
        # Bluetooth hands-free entries really do carry a line break inside.
        broken = ("Kulaklık (@System32\\drivers\\bthhfenum.sys,#2;%1 "
                  "Hands-Free%0\r\n;(REDMI Buds 8 Lite))")
        window._fill_device_combo(
            window.mic, [("sd:one", long_name), ("sd:two", broken)],
            t("Default microphone"), "")
        texts = [window.mic.itemText(index)
                 for index in range(window.mic.count())]
        self.assertEqual(texts[0], t("Default microphone"))
        self.assertEqual(texts[1], long_name)
        self.assertNotIn("\n", texts[2])
        self.assertNotIn("\r", texts[2])
        self.assertTrue(texts[2].endswith("(REDMI Buds 8 Lite))"))
        metrics = QFontMetrics(window.mic.font())
        widest = max(metrics.horizontalAdvance(text) for text in texts)
        limit = window.mic.screen().availableGeometry().width() - 80
        wanted = widest + settings_ui.SettingsWindow.DEVICE_POPUP_PADDING
        self.assertEqual(window.mic.view().minimumWidth(),
                         wanted if wanted <= limit else limit)

    def test_missing_audio_devices_survive_save_and_reconnect(self):
        w = self.window
        targets = {"mic_target": "sd:2:USB Mic", "meeting_mic_target": "sd:3:Headset",
                   "meeting_system_target": "Speakers", "audio_record_mic_target": "sd:4:Desk",
                   "audio_record_system_target": "Monitor"}
        for key, value in targets.items():
            w.conf[key] = value
        w._load()
        with mock.patch.object(settings_ui.audio, "describe_sources", side_effect=OSError()):
            w._refresh_audio_devices()
        self.assertTrue(w._save(quiet=True))
        saved = cfg.Config()
        self.assertEqual({k: saved[k] for k in targets}, targets)
        with mock.patch.object(settings_ui.audio, "describe_sources", return_value=[("sd:9:USB Mic", "USB Mic")]), \
             mock.patch.object(settings_ui.audio, "describe_monitors", return_value=[]):
            w._refresh_audio_devices()
        self.assertEqual(w.mic.currentData(), "sd:9:USB Mic")
        w.meeting_mic.setCurrentIndex(0)
        self.assertTrue(w._save(quiet=True))
        self.assertEqual(cfg.Config()["meeting_mic_target"], "")

    def test_saved_microphone_survives_the_merged_device_rows(self):
        """A microphone saved as its MME copy still selects the kept row."""
        window = self.window
        full = "Mikrofon (3- USBGH8-Plus-7.1-ENC)"
        window._fill_device_combo(
            window.mic, [("sd:2:" + full, full)], t("Default microphone"),
            "sd:0:" + full[:settings_ui.audio.MME_NAME_LIMIT])
        self.assertEqual(window.mic.currentData(), "sd:2:" + full)

    def test_saved_hands_free_target_matches_its_row(self):
        """A saved target still matches when the driver line break was lost."""
        window = self.window
        broken = ("Kulaklık (@System32\\drivers\\bthhfenum.sys,#2;%1 "
                  "Hands-Free%0\r\n;(REDMI Buds 8 Lite))")
        window._fill_device_combo(
            window.mic, [("sd:2:" + broken,
                          "Kulaklık (REDMI Buds 8 Lite) — Hands-Free")],
            t("Default microphone"), "sd:2:" + " ".join(broken.split()))
        self.assertEqual(window.mic.currentData(), "sd:2:" + broken)

    def test_reload_lists_devices_that_appeared_later(self):
        """A device plugged in after the window opened shows up on Reload."""
        window = self.window
        with mock.patch.object(settings_ui.audio, "list_sources",
                               return_value=[("sd:2:Bluetooth Mic",
                                              "Bluetooth Mic")]):
            window._refresh_audio_devices()
        texts = [window.mic.itemText(index)
                 for index in range(window.mic.count())]
        self.assertEqual(texts, [t("Default microphone"), "Bluetooth Mic"])
        self.assertEqual(window.mic.itemData(1), "sd:2:Bluetooth Mic")

    def test_save_confirms_with_the_banner_and_a_chime(self):
        """A save says so in the window itself; no modal box comes back."""
        window = self.window
        applied = mock.Mock()
        window.applied.connect(applied)
        with mock.patch.object(settings_ui.startup, "set_enabled"), \
             mock.patch.object(settings_ui.sounds, "play") as chime, \
             mock.patch.object(settings_ui, "info_box") as box:
            window._save()
        box.assert_not_called()
        chime.assert_called_once_with(settings_ui.sounds.SAVED)
        self.assertEqual(window.save_banner.label.text(), t("Settings saved"))
        applied.assert_called_once_with()

    def test_save_after_deferred_deletions_still_confirms(self):
        """The layout rebuild parks replaced cards with deleteLater; once the
        event loop runs, a save must still reach every widget it reads."""
        window = self.window
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        applied = mock.Mock()
        window.applied.connect(applied)
        with mock.patch.object(settings_ui.startup, "set_enabled"), \
             mock.patch.object(settings_ui.sounds, "play") as chime, \
             mock.patch.object(settings_ui, "info_box") as box:
            self.assertTrue(window._save())
        box.assert_not_called()
        chime.assert_called_once_with(settings_ui.sounds.SAVED)
        self.assertEqual(window.save_banner.label.text(), t("Settings saved"))
        applied.assert_called_once_with()

    def test_no_live_widget_reference_is_deleted(self):
        """Every widget the window keeps on self.* must survive the layout
        rebuild; a dangling reference crashes the next save silently."""
        from PyQt6 import sip
        from PyQt6.QtWidgets import QWidget

        window = self.window
        self.app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        dead = sorted(
            name for name, value in vars(window).items()
            if isinstance(value, QWidget) and sip.isdeleted(value))
        self.assertEqual(dead, [])

    def test_changing_language_in_settings_marks_it_explicit(self):
        import i18n
        window = self.window
        previous = i18n.language()
        self.assertFalse(window.conf.data["ui_language_explicit"])
        window._select_data(window.ui_language, "de")
        try:
            with mock.patch.object(settings_ui.startup, "set_enabled"), \
                 mock.patch.object(settings_ui, "info_box"):
                window._save()
            self.app.processEvents()
            self.assertEqual(window.conf.data["ui_language"], "de")
            self.assertTrue(window.conf.data["ui_language_explicit"])
        finally:
            i18n.set_language(previous)
            self.app.processEvents()

    def test_save_banner_floats_centered_in_header_gap(self):
        window = self.window
        window.resize(1040, 760)
        window.show()
        self.app.processEvents()
        # No permanent footer Save button on tool pages; Settings page keeps its own Save.
        self.assertEqual(window.findChildren(settings_ui.QDialogButtonBox), [])
        self.assertIsNotNone(window._settings_save_button)
        self.assertEqual(window._settings_save_button.objectName(), "saveButton")

        banner = window.save_banner
        banner.show_saved(t("Settings saved"))
        self.app.processEvents()
        self.assertTrue(banner.isVisible())
        self.assertLessEqual(banner.width(), 360)
        self.assertGreaterEqual(banner.width(), 180)
        left_edge = window.brand_name_label.mapTo(
            window, settings_ui.QPoint(window.brand_name_label.width(), 0)).x()
        right_edge = window.header_lang.mapTo(window, settings_ui.QPoint(0, 0)).x()
        self.assertGreaterEqual(banner.x(), left_edge)
        self.assertLessEqual(banner.x() + banner.width(), right_edge)
        rule_y = window._header_rule.mapTo(window, settings_ui.QPoint(0, 0)).y()
        self.assertLessEqual(banner.y() + banner.height(), rule_y + 8)
        # Nothing to click, and it leaves on its own.
        self.assertTrue(banner.testAttribute(
            settings_ui.Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        self.assertTrue(banner._hold.isActive())
        # Resize keeps it inside window bounds and centered on narrow widths.
        window.resize(760, 600)
        self.app.processEvents()
        self.app.processEvents()
        self.assertGreaterEqual(banner.x(), 0)
        self.assertLessEqual(banner.x() + banner.width(), window.width())
        first = (banner.x(), banner.y(), banner.width(), banner.height())
        banner.show_saved(t("Settings saved"))
        self.app.processEvents()
        self.assertEqual((banner.x(), banner.y(), banner.width(),
                          banner.height()), first)
        banner.fade_out()
        self.assertEqual(banner._animation.endValue(), 0.0)

    def test_header_has_no_tagline_and_pages_have_no_duplicate_title(self):
        window = self.window
        labels = window.findChildren(settings_ui.QLabel)
        texts = [label.text() for label in labels]
        self.assertNotIn(t("Dictation and meetings — in one flow."), texts)
        self.assertFalse([text for text in texts if "tek akışta" in text])
        self.assertEqual([l for l in labels if l.objectName() == "pageTitle"], [])
        self.assertEqual(
            len([l for l in labels if l.objectName() == "pageDescription"]), 0)
        self.assertIsNotNone(window.findChild(settings_ui.QFrame, "headerRule"))

    def test_settings_tab_shows_every_section(self):
        window = self.window
        window.resize(920, 700)
        window.show()
        self.app.processEvents()
        window.navigate_to("settings")
        self.app.processEvents()
        sections = {}
        for section_id, _title in settings_ui.SettingsWindow.SETTINGS_SECTIONS:
            self.assertTrue(window.select_section(section_id), section_id)
            self.app.processEvents()
            sections[section_id] = [
                box.title() for box in
                window.settings_sections.currentWidget().findChildren(
                    settings_ui.QGroupBox)]
        for expected in ("Speech to text", "Transcript cleanup"):
            self.assertIn(t(expected), sections["audio_models"])
        for expected in ("Cleanup rules", "Names and terms"):
            self.assertIn(t(expected), sections["text_rules"])
        self.assertNotIn(t("Audio file cleanup"), sections["text_rules"])
        self.assertIn(t("Keys"), sections["api_keys"])
        self.assertIn(t("Global shortcuts"), sections["shortcuts"])
        for expected in ("Interface", "Startup", "Support"):
            self.assertIn(t(expected), sections["application"])
        self.assertNotIn(t("Reading aloud"), sections["application"])

        drawers = {
            page_id: [box.title() for box in drawer.findChildren(settings_ui.QGroupBox)]
            for page_id, drawer in window._drawers.items()
        }
        self.assertEqual(set(drawers.keys()), {
            "dictation", "notes", "meeting", "audio_file", "speak",
            "audio_record", "screen_record", "screenshot",
        })
        for expected in ("Recording", "Output", "Cleanup"):
            self.assertIn(t(expected), drawers["dictation"])
        for expected in ("Shortcut and recording", "Cleanup and prompt", "Backup and safety"):
            self.assertIn(t(expected), drawers["notes"])
        for expected in ("Recording", "Minutes", "Minutes instruction"):
            self.assertIn(t(expected), drawers["meeting"])
        for expected in ("Options", "Audio file cleanup"):
            self.assertIn(t(expected), drawers["audio_file"])
        self.assertIn(t("Reading aloud"), drawers["speak"])
        self.assertIn(t("Audio recording settings"), drawers["audio_record"])
        self.assertIn(t("Screen recording settings"), drawers["screen_record"])
        self.assertIn(t("Screenshot options"), drawers["screenshot"])
        window.select_section("audio_models")
        self.app.processEvents()
        self.assertFalse(window.ui_language.isVisibleTo(window))
        window.select_section("application")
        self.app.processEvents()
        for control in (window.ui_language, window.corner,
                        window.start_with_windows, window.close_to_tray):
            self.assertTrue(control.isVisibleTo(window), control)

    def test_api_keys_card_layout_and_button_styles(self):
        window = self.window
        self.assertEqual(window.gemini_keys_list.minimumHeight(), 120)
        self.assertEqual(window.gemini_add_button.objectName(), "accentButton")
        window._gemini_keys = ["key-1-aaaa", "key-2-bbbb"]
        window._refresh_gemini_keys()
        cards = [
            window.gemini_cards_layout.itemAt(pos).widget()
            for pos in range(window.gemini_cards_layout.count())
        ]
        cards = [card for card in cards
                 if card is not None and card is not window.gemini_empty_label]
        self.assertEqual(len(cards), 2)
        for card in cards:
            danger = [button for button in card.findChildren(settings_ui.QPushButton)
                      if button.objectName() == "dangerButton"]
            self.assertEqual(len(danger), 1)
        self.assertEqual(window.gemini_today_value.text(), "0")
        self.assertEqual(window.gemini_total_value.text(), "0")
        src = pathlib.Path(settings_ui.__file__).read_text(encoding="utf-8")
        self.assertNotIn("Keys are tried from top to bottom and stored only", src)

    def test_key_list_shows_last_used_times(self):
        window = self.window
        window._gemini_keys = ["first-key-aaaa", "second-key-bbbb"]
        window.conf.data["gemini_last_used"] = ["2026-09-27T14:32:11+03:00", ""]
        window._refresh_gemini_keys()
        first, second = _gemini_card_texts(window)
        self.assertIn("API 1", first)
        self.assertNotIn("Varsayılan", first)
        self.assertNotIn("Default", first)
        self.assertIn("27.09.2026 14:32:11", first)
        self.assertIn("API 2", second)
        self.assertIn(t("not used yet"), second)

    def test_key_cards_show_daily_and_total_use(self):
        import datetime
        window = self.window
        window._gemini_keys = ["first-key-aaaa", "second-key-bbbb"]
        window.conf.data["gemini_usage"] = {
            "day": datetime.date.today().isoformat(),
            "daily": [3, 0],
            "total": [10, 4],
        }
        window._refresh_gemini_keys()
        self.assertEqual(window.gemini_today_value.text(), "3")
        self.assertEqual(window.gemini_total_value.text(), "14")
        first, second = _gemini_card_texts(window)
        self.assertIn(t("Today: {count}", count=3), first)
        self.assertIn(t("Total: {count}", count=10), first)
        self.assertIn(t("Today: {count}", count=0), second)
        self.assertIn(t("Total: {count}", count=4), second)

    def test_key_labels_show_on_cards_and_follow_reorder(self):
        from unittest import mock
        window = self.window
        with mock.patch.object(window, "_prompt_gemini_key",
                               return_value=("new-key-aaaa", "Ofis")):
            window._add_gemini_key()
        self.assertEqual(window._gemini_labels, ["Ofis"])
        texts = _gemini_card_texts(window)
        self.assertEqual(len(texts), 1)
        self.assertIn("Ofis", texts[0])
        self.assertNotIn("API 1", texts[0].split("|")[0])
        chips = [label for label in window.findChildren(settings_ui.QLabel)
                 if label.objectName() == "keyChip"]
        self.assertTrue(any("Ofis" in chip.text() for chip in chips))
        window._gemini_keys.append("second-key-bbbb")
        window._gemini_labels.append("")
        window._refresh_gemini_keys()
        texts = _gemini_card_texts(window)
        self.assertIn("API 2", texts[1])
        window._move_gemini_key(1, -1)
        self.assertEqual(window._gemini_keys,
                         ["second-key-bbbb", "new-key-aaaa"])
        self.assertEqual(window._gemini_labels, ["", "Ofis"])
        with mock.patch.object(window, "_prompt_gemini_key",
                               return_value=("second-key-bbbb", "Ev")):
            window._edit_gemini_key(0)
        self.assertEqual(window._gemini_labels, ["Ev", "Ofis"])

    def test_key_labels_persist_through_save(self):
        window = self.window
        window._gemini_keys = ["key-1-aaaa"]
        window._gemini_labels = ["Yedek"]
        window._refresh_gemini_keys()
        with mock.patch.object(settings_ui.startup, "set_enabled"), \
             mock.patch.object(settings_ui, "info_box"):
            self.assertTrue(window._save())
        self.assertEqual(window.conf.data["gemini_labels"], ["Yedek"])

    def test_card_shows_test_verdict(self):
        window = self.window
        window._gemini_keys = ["key-1-aaaa"]
        window._gemini_labels = [""]
        window._refresh_gemini_keys()
        window._on_test_done(0, True, "38 models visible.")
        texts = _gemini_card_texts(window)
        self.assertIn("38 models visible.", texts[0])
        self.assertIn("✓", texts[0])

    def test_showing_window_refreshes_key_usage(self):
        window = self.window
        window._gemini_keys = ["key-1-aaaa"]
        window._refresh_gemini_keys()
        before = _gemini_card_texts(window)[0]
        window.conf.data["gemini_last_used"] = ["2026-09-27T14:32:11+03:00"]
        window.show()
        self.app.processEvents()
        after = _gemini_card_texts(window)[0]
        window.hide()
        self.assertNotEqual(before, after)
        self.assertIn("27.09.2026 14:32:11", after)

    def test_key_usage_refreshes_while_window_stays_open(self):
        """While the window stays open the stamps refresh on a 5 s tick."""
        window = self.window
        window._gemini_keys = ["key-1-aaaa"]
        window._refresh_gemini_keys()
        before = _gemini_card_texts(window)[0]
        window.show()
        self.app.processEvents()
        self.assertTrue(window._usage_timer.isActive())
        original = window.gemini_cards_layout.itemAt(0).widget()
        for _ in range(12):
            window._on_usage_tick()
        self.assertIs(original, window.gemini_cards_layout.itemAt(0).widget())
        window.conf.data["gemini_last_used"] = ["2026-09-27T14:32:11+03:00"]
        window._on_usage_tick()
        after = _gemini_card_texts(window)[0]
        window.hide()
        self.assertFalse(window._usage_timer.isActive())
        self.assertNotEqual(before, after)
        self.assertIn("27.09.2026 14:32:11", after)

    def test_inline_gemini_editor_adds_shows_and_validates(self):
        window = self.window
        self.assertTrue(window.gemini_editor_panel.isHidden())
        window.gemini_add_button.click()
        self.assertFalse(window.gemini_editor_panel.isHidden())
        self.assertEqual(window.gemini_editor_title.text(), t("New API key"))
        window.gemini_editor_submit.click()
        self.assertFalse(window.gemini_editor_error.isHidden())
        window.gemini_key_input.setText("inline-key-1111")
        window.gemini_label_input.setText("Ofis")
        window.gemini_key_toggle.click()
        self.assertEqual(window.gemini_key_input.echoMode(),
                         settings_ui.QLineEdit.EchoMode.Normal)
        self.assertEqual(window.gemini_key_toggle.text(), t("Hide"))
        window.gemini_editor_submit.click()
        self.assertTrue(window.gemini_editor_panel.isHidden())
        self.assertEqual(window._gemini_keys, ["inline-key-1111"])
        self.assertEqual(window._gemini_labels, ["Ofis"])

    def test_key_prompt_speaks_the_ui_language(self):
        import i18n
        previous = i18n.language()
        i18n.set_language("tr")
        try:
            dialog = self.window._key_dialog("Add API", "", "")
            dialog.show()
            self.app.processEvents()
            texts = [b.text() for b in dialog.findChildren(settings_ui.QPushButton)]
            self.assertIn("Tamam", texts)
            self.assertIn("İptal", texts)
            labels = [label.text() for label in dialog.findChildren(settings_ui.QLabel)]
            self.assertIn("Gemini API anahtarı", labels)
            self.assertIn("API etiketi (isteğe bağlı)", labels)
            self.assertEqual(dialog.key_edit.text(), "")
            self.assertEqual(dialog.label_edit.text(), "")
            dialog.close()
        finally:
            i18n.set_language(previous)

    def test_qt_translator_follows_the_ui_language(self):
        from PyQt6.QtCore import QCoreApplication
        self.assertTrue(settings_ui.install_qt_translator(self.app, "tr"))
        self.assertNotEqual(QCoreApplication.translate("QLineEdit", "&Paste"),
                            "&Paste")
        self.assertFalse(settings_ui.install_qt_translator(self.app, "en"))
        self.assertEqual(QCoreApplication.translate("QLineEdit", "&Paste"),
                         "&Paste")

    def test_the_engine_box_starts_on_the_cloud_and_says_what_is_installed(self):
        """Cloud is the default, and the local row only exists when it is chosen."""
        window = self.window
        window.navigate_to("settings")
        self.app.processEvents()
        self.assertEqual(window.transcribe_engine.currentData(), "cloud")
        # A model box the chosen engine ignores is a control that does nothing.
        self.assertFalse(window.local_row.isVisibleTo(window))
        self.assertFalse(window.local_status.isVisibleTo(window))
        self.assertTrue(window.cloud_row.isVisibleTo(window))
        self.assertTrue(window.transcribe_model.isVisibleTo(window))

        window.transcribe_engine.setCurrentIndex(
            window.transcribe_engine.findData("local"))
        self.app.processEvents()
        self.assertTrue(window.local_row.isVisibleTo(window))
        self.assertTrue(window.local_status.isVisibleTo(window))
        self.assertFalse(window.cloud_row.isVisibleTo(window))
        self.assertFalse(window.transcribe_model.isVisibleTo(window))
        # Nothing is downloaded in a test run, so the button is offered.
        self.wait_local_inspection()
        self.assertTrue(window.local_download_button.isEnabled())
        self.assertFalse(window.local_remove_button.isEnabled())

    def test_installed_vulkan_model_offers_missing_engine_download(self):
        window = self.window
        states = {name: localspeech.ModelState(name, True, 2048, 2048, "ggml.bin")
                  for name in localspeech.model_names()}
        with mock.patch.object(localspeech, "get_best_device", side_effect=localspeech.VulkanUnavailable("missing")), \
             mock.patch.object(localspeech, "state", side_effect=lambda name, **kw: states[name]), \
             mock.patch.object(settings_ui.vulkan_runtime, "ready", return_value=False):
            window.local_stt_device.setCurrentIndex(window.local_stt_device.findData("vulkan"))
            window.transcribe_engine.setCurrentIndex(window.transcribe_engine.findData("local"))
            self.wait_local_inspection()
        self.assertTrue(window.local_download_button.isEnabled())
        self.assertEqual(window.local_download_button.text(), t("Download engine"))
        self.assertIn(t("The model is installed, but the Vulkan engine is missing. Download the engine to continue."), window.local_status.text())
        # A missing runtime must be repaired even though the model is installed.
        with mock.patch.object(settings_ui.vulkan_runtime, "ensure") as ensure, \
             mock.patch.object(localspeech, "download") as download, \
             mock.patch.object(settings_ui, "confirm_box", side_effect=AssertionError("unnecessary confirmation")):
            window._download_local_model()
            deadline = time.monotonic() + 5
            while window._download_name and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.005)
            ensure.assert_called_once()
            download.assert_called_once()
            self.assertFalse(download.call_args.kwargs["force"])

    def test_installed_model_offers_safe_redownload(self):
        window = self.window
        with mock.patch.object(localspeech, "state", side_effect=lambda name, **kw:
                               localspeech.ModelState(name, True, 2048, 2048, "cpu-model")):
            window.transcribe_engine.setCurrentIndex(window.transcribe_engine.findData("local"))
            self.wait_local_inspection()
        self.assertTrue(window.local_download_button.isEnabled())
        self.assertEqual(window.local_download_button.text(), t("Re-download"))

    def test_selecting_engine_clears_previous_session_failure(self):
        with mock.patch.object(localspeech.vulkan_speech, "_failed", True), \
             mock.patch.object(self.window, "_refresh_local_controls"):
            self.window._on_vulkan_selected("")
            self.assertFalse(localspeech.vulkan_speech._failed)

    def test_update_check_error_and_retry_restore_buttons_and_clear_stale_offer(self):
        window = self.window
        import update
        info = update.UpdateInfo("9.9.9", "WordArc-9.9.9.exe", "", "", 1000, "")
        window.show_update_available(info)
        window.show_update_checking()
        self.assertFalse(window.update_check_button.isEnabled())
        self.assertTrue(window.update_install_button.isHidden())
        self.assertIsNone(window._update_info)
        window.show_update_error("network error")
        self.assertTrue(window.update_check_button.isEnabled())
        window.show_update_checking()
        window.show_update_latest()
        self.assertTrue(window.update_check_button.isEnabled())
        self.assertFalse(window.update_check_button.isHidden())
        self.assertTrue(window.update_cancel_button.isHidden())

    def test_the_box_and_the_status_line_agree_on_the_download_size(self):
        """One number for one file: a user who reads both must not see two."""
        window = self.window
        window.navigate_to("settings")
        window.transcribe_engine.setCurrentIndex(
            window.transcribe_engine.findData("local"))
        self.wait_local_inspection()
        for index in range(window.local_stt_model.count()):
            name = window.local_stt_model.itemData(index)
            window.local_stt_model.setCurrentIndex(index)
            self.app.processEvents()
            if localspeech.is_builtin(name):
                self.assertIn(t(localspeech.MODEL_NOTES[name]), window.local_stt_model.itemText(index), name)
                self.assertIn(localspeech.human_size(localspeech.state(name).size), window.local_status.text(), name)
                continue
            shown = localspeech.human_size(localspeech.state(name).expected)
            self.assertIn(shown, window.local_stt_model.itemText(index), name)
            # The line under the box is about the model that is selected, so it
            # has to quote the same figure that model carries in the list.
            self.assertIn(shown, window.local_status.text(), name)

    def test_switching_engine_survives_a_save_and_reload(self):
        window = self.window
        window.transcribe_engine.setCurrentIndex(
            window.transcribe_engine.findData("local"))
        window.local_stt_model.setCurrentIndex(
            window.local_stt_model.findData("tinyasr-tr"))
        with mock.patch.object(settings_ui.startup, "set_enabled"):
            window._save()
        self.assertEqual(window.conf["transcribe_engine"], "local")
        self.assertEqual(window.conf["local_stt_model"], "tinyasr-tr")
        window._load()
        self.assertEqual(window.transcribe_engine.currentData(), "local")
        self.assertEqual(window.local_stt_model.currentData(), "tinyasr-tr")

    def test_the_device_box_offers_four_choices_and_survives_a_save(self):
        window = self.window
        self.assertEqual(
            [window.local_stt_device.itemData(index)
             for index in range(window.local_stt_device.count())],
            ["auto", "cuda", "vulkan", "cpu"])
        self.assertEqual(window.local_stt_device.currentData(), "auto")
        window.navigate_to("settings")
        self.app.processEvents()
        self.assertFalse(window.device_row.isVisibleTo(window))
        window.transcribe_engine.setCurrentIndex(
            window.transcribe_engine.findData("local"))
        window.local_stt_device.setCurrentIndex(
            window.local_stt_device.findData("cpu"))
        self.app.processEvents()
        self.assertTrue(window.device_row.isVisibleTo(window))
        self.wait_local_inspection()
        self.assertIn("CPU", window.local_device_note.text())
        with mock.patch.object(settings_ui.startup, "set_enabled"):
            window._save()
        self.assertEqual(window.conf["local_stt_device"], "cpu")
        window._load()
        self.assertEqual(window.local_stt_device.currentData(), "cpu")

    def test_the_local_box_names_every_model_and_its_cost(self):
        window = self.window
        self.assertEqual(window.local_stt_model.count(), 2)
        # Default stays Whisper large-v3-turbo; TinyASR is selectable as offline Turkish backup.
        self.assertEqual(window.local_stt_model.currentData(), "large-v3-turbo")
        for index, name in enumerate(localspeech.model_names()):
            text = window.local_stt_model.itemText(index)
            label, note = localspeech.model_label(name)
            self.assertIn(label, text)
            self.assertIn(t(note), text)
            self.assertEqual(window.local_stt_model.itemData(index), name)
        tiny_index = window.local_stt_model.findData("tinyasr-tr")
        self.assertGreaterEqual(tiny_index, 0)
        window.navigate_to("settings")
        window.transcribe_engine.setCurrentIndex(
            window.transcribe_engine.findData("local"))
        window.local_stt_model.setCurrentIndex(tiny_index)
        self.assertFalse(window.local_language_note.isHidden())
        self.assertTrue(window.local_download_button.isHidden())
        self.assertTrue(window.local_remove_button.isHidden())
        self.assertTrue(window.device_row.isHidden())
        self.assertIn("TinyASR", window._engine_summary())
        window.local_stt_model.setCurrentIndex(
            window.local_stt_model.findData("large-v3-turbo"))
        self.assertTrue(window.local_language_note.isHidden())
        self.assertFalse(window.local_download_button.isHidden())
        self.assertFalse(window.device_row.isHidden())

    def test_saving_a_new_language_rebuilds_the_window(self):
        """The box on the Settings tab does what the header button does.

        Saving a new language used to leave the window standing in the old one
        while the tray menu and the dialogs already spoke the new one.
        """
        import i18n
        window = self.window
        previous = i18n.language()
        fired = []
        window.language_changed.connect(lambda: fired.append(True))
        window._select_data(window.ui_language, "tr")
        try:
            with mock.patch.object(settings_ui.startup, "set_enabled"), \
                 mock.patch.object(settings_ui.sounds, "play"), \
                 mock.patch.object(settings_ui.QTimer, "singleShot") as later:
                window._save()
            later.assert_called_once()
            self.assertEqual(later.call_args[0][0], 0)
            self.assertFalse(fired, "the rebuild must not run inside the save")
            later.call_args[0][1]()          # the queued emit
            self.assertTrue(fired)
            self.assertEqual(window.conf["ui_language"], "tr")
        finally:
            i18n.set_language(previous)

    def test_a_failed_rescan_keeps_the_devices_already_listed(self):
        """A rescan that cannot read anything must not empty the boxes.

        An emptied box would write the default back over a saved microphone
        the next time Save is pressed.
        """
        window = self.window
        window._fill_device_combo(window.mic, [("sd:2:USB Mic", "USB Mic")],
                                  t("Default microphone"), "sd:2:USB Mic")
        with mock.patch.object(settings_ui.audio, "describe_sources",
                               side_effect=RuntimeError("device list failed")):
            window._refresh_audio_devices()
        self.assertEqual(window.mic.currentData(), "sd:2:USB Mic")
        self.assertEqual(window.mic.count(), 2)

    def test_a_rebuild_lands_on_the_same_page_and_place(self):
        """The language change rebuilds the window; the user should not be able
        to tell beyond the words."""
        window = self.window
        window.resize(900, 620)
        window.move(120, 80)
        window.navigate_to("application")
        self.app.processEvents()
        view = settings_ui.WindowView(window)
        fresh = settings_ui.SettingsWindow(window.conf, "wordarc toggle")
        try:
            view.apply(fresh)
            self.assertEqual(fresh.current_page(), window.current_page())
            self.assertEqual((fresh.width(), fresh.height()), (900, 620))
            self.assertEqual(fresh.current_section(), "application")
        finally:
            fresh.close()
            fresh.deleteLater()

    def test_switching_tabs_keeps_a_maximized_window_maximized(self):
        """The placement check slides the window inside its screen. A maximized
        window is already inside it, and moving it there clears the state, so
        the window fell back to its old size on a tab switch."""
        window = self.window
        window.showMaximized()
        self.app.processEvents()
        window.navigate_to("meeting")
        self.app.processEvents()
        self.assertTrue(window.isMaximized())

    def test_the_placement_check_does_not_grow_a_decorated_window(self):
        """Like must be compared with like.

        The check measured frameGeometry() — title bar and borders included —
        and compared it against width()/x(), which leave the frame out, so a
        decorated window never looked like it was already in place: every tab
        switch called setGeometry() with the frame's size and grew the window
        by the frame.
        """
        window = self.window
        window.show()
        self.app.processEvents()
        window.move(120, 90)
        self.app.processEvents()
        before = window.geometry()
        decorated = before.adjusted(-8, -31, 8, 8)  # frame around the client
        with mock.patch.object(settings_ui.SettingsWindow, "frameGeometry",
                               return_value=decorated):
            window._fit_on_screen(QRect(0, 0, 4000, 3000))
        self.app.processEvents()
        self.assertEqual(window.geometry(), before)

    def test_a_window_off_the_bottom_is_pulled_back_in(self):
        window = self.window
        window.show()
        self.app.processEvents()
        avail = QRect(0, 0, 1200, 800)
        window.resize(700, 900)
        window.move(100, 400)
        self.app.processEvents()
        window._fit_on_screen(avail)
        self.app.processEvents()
        self.assertLessEqual(window.geometry().bottom(), avail.bottom())
        self.assertGreaterEqual(window.geometry().height(), window.minimumHeight())

    def test_a_maximized_rebuild_comes_back_maximized(self):
        window = self.window
        window.showMaximized()
        self.app.processEvents()
        window.navigate_to("meeting")
        self.app.processEvents()
        view = settings_ui.WindowView(window)
        fresh = settings_ui.SettingsWindow(window.conf, "wordarc toggle")
        try:
            view.apply(fresh)
            fresh.show()
            self.app.processEvents()
            self.assertTrue(fresh.isMaximized())
            self.assertEqual(fresh.current_page(), window.current_page())
        finally:
            fresh.close()
            fresh.deleteLater()


    def test_scrolled_tabs_shrink_below_short_screens(self):
        from PyQt6.QtWidgets import QScrollArea
        window = self.window
        for page_id, _title, _desc in settings_ui.SettingsWindow.TOOL_PAGES:
            if page_id in ("speak", "notes"):
                continue  # their lists/panels scroll inside themselves
            window.navigate_to(page_id)
            page = window.pages.currentWidget()
            self.assertTrue(page.findChild(QScrollArea) is not None,
                            f"{page_id} page does not scroll")
        self.assertLess(window.minimumSizeHint().height(), 500,
                        "window cannot shrink onto a 1080p screen")

    def test_opening_size_remembers_and_clamps(self):
        window = self.window
        window.conf["settings_size"] = [1600, 900]
        self.assertEqual(window._opening_size(1920, 1080), (1600, 900))
        # A size remembered on 4K is clamped when reopened on 1080p.
        _width, height = window._opening_size(1920, 1000)
        self.assertLessEqual(height, 1000 - 80)
        window.conf["settings_size"] = []
        self.assertEqual(window._opening_size(3840, 2160), (1040, 760))

    def test_close_remembers_size(self):
        window = self.window
        window.resize(900, 700)
        window.close()
        self.assertEqual(window.conf["settings_size"], [900, 700])

    def test_empty_reading_shortcuts_stay_empty(self):
        window = self.window
        window.tts_shortcut.setCurrentText("")
        window.tts_stop_shortcut.setCurrentText("")
        self.assertTrue(window._save())
        self.assertEqual(window.conf["tts_shortcut"], "")
        self.assertEqual(window.conf["tts_stop_shortcut"], "")

    def test_maket_a_tool_drawers_toggle_and_audio_record_to_file_bridge(self):
        window = self.window
        window.resize(1040, 760)
        window.show()
        self.app.processEvents()

        self.assertTrue(window.navigate_to("dictation"))
        self.app.processEvents()
        drawer = window._drawers["dictation"]
        btn = window.tool_settings_button
        self.assertFalse(drawer.isVisible())
        self.assertFalse(btn.isChecked())

        self.assertTrue(window.open_tool_drawer("dictation", True))
        self.app.processEvents()
        self.assertTrue(drawer.isVisible())
        self.assertTrue(btn.isChecked())

        self.assertTrue(window.open_tool_drawer("dictation", False))
        self.app.processEvents()
        self.assertFalse(drawer.isVisible())
        self.assertFalse(btn.isChecked())

        tmp = tempfile.TemporaryDirectory()
        try:
            sample = pathlib.Path(tmp.name) / "clip.wav"
            sample.write_bytes(b"RIFFdemo")
            self.assertTrue(window.navigate_to("audio_record"))
            window.audio_rec_list.clear()
            item = settings_ui.QListWidgetItem("clip.wav · 1 KB")
            item.setData(settings_ui.Qt.ItemDataRole.UserRole, str(sample))
            window.audio_rec_list.addItem(item)
            window.audio_rec_list.setCurrentItem(item)
            window._transcribe_audio_rec()
            self.app.processEvents()
            self.assertEqual(window.current_page(), "audio_file")
            self.assertEqual(window.file_path, str(sample))
            self.assertEqual(window.file_label.text(), "clip.wav")
        finally:
            tmp.cleanup()

class TestTheWindowSurvivesABadAudioLibrary(unittest.TestCase):
    """The device rescan runs while the settings window is being built.

    PortAudio answers a stale pointer with an error for a stream that is
    already over (error -9988). That error came out of the rescan, out of the
    window's constructor, and the language change — which closes the window it
    has before building the new one — left nothing on screen at all.
    """

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_a_rescan_that_raises_still_gives_a_whole_window(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        with mock.patch.object(cfg, "CONFIG_DIR", root / "cfg"), \
             mock.patch.object(cfg, "CONFIG_FILE", root / "cfg" / "config.json"), \
             mock.patch.object(cfg, "DATA_DIR", root / "data"), \
             mock.patch.object(cfg, "HISTORY_FILE", root / "data" / "h.jsonl"), \
             mock.patch.object(cfg, "MEETINGS_DIR", root / "data" / "m"), \
             mock.patch.object(cfg, "MEETINGS_FILE", root / "data" / "m.jsonl"), \
             mock.patch.object(cfg.credential_store, "read", return_value=""), \
             mock.patch.object(cfg.credential_store, "read_all", return_value=[]), \
             mock.patch.object(cfg.credential_store, "write_all"), \
             mock.patch.object(settings_ui.audio, "refresh_devices",
                               side_effect=audio.sd.PortAudioError(
                                   "Invalid stream pointer [PaErrorCode -9988]")), \
             mock.patch.object(settings_ui.audio, "list_sources", return_value=[]), \
             mock.patch.object(settings_ui.audio, "list_monitors", return_value=[]), \
             mock.patch.object(settings_ui.startup, "is_enabled", return_value=True):
            window = settings_ui.SettingsWindow(cfg.Config(), "wordarc toggle")
            try:
                self.assertEqual(window.nav.count(), 9)
                self.assertEqual(window.mic.count(), 1)
                self.assertEqual(window.mic.currentData(), "")
                self.assertTrue(window.dictation_output.isReadOnly())
            finally:
                window.close()
                window.deleteLater()


class TestDeviceCards(unittest.TestCase):
    """Long device lists draw as cards: the name, and under it how the device is
    connected. A short list stays a plain row.

    The split exists because a machine with a headset, a USB interface and a
    laptop array shows three near-identical names, and one line each left the
    user opening every row to find out which was which. Two lines say it once.
    """

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @staticmethod
    def _devices(count, kinds=None):
        kinds = kinds or ["usb", "built-in", "bluetooth"]
        return [(f"t{i}", f"Mikrofon ({i})", kinds[i % len(kinds)])
                for i in range(count)]

    def _filled(self, items, default="Varsayılan mikrofon", selected="t1"):
        box = settings_ui.FitsOnScreenCombo()
        settings_ui.SettingsWindow._fill_device_combo(
            box, items, default, selected)
        return box

    def test_a_long_device_list_draws_as_cards(self):
        box = self._filled(self._devices(6))
        delegate = box.view().itemDelegate()
        self.assertIsInstance(delegate, settings_ui.DeviceCardDelegate,
                              "a 7-row device list stayed a plain list")

    def test_a_short_list_is_left_plain(self):
        """Two rows have nothing to tell apart, and a card would double the
        height of every such box in the app to say less."""
        box = self._filled([("t0", "Bulut (Gemini)", ""),
                            ("t1", "Yerel (bu bilgisayar)", "")])
        self.assertNotIsInstance(box.view().itemDelegate(),
                                 settings_ui.DeviceCardDelegate)

    def test_the_card_keeps_its_delegate_across_a_rescan(self):
        """Devices are rescanned on every hot-plug. If the delegate did not
        survive the refill, the list would silently fall back to one line and
        the second line would vanish with no error."""
        box = self._filled(self._devices(6))
        settings_ui.SettingsWindow._fill_device_combo(
            box, self._devices(7, ["bluetooth"]), "Varsayılan mikrofon", "t2")
        self.app.processEvents()
        self.assertIsInstance(box.view().itemDelegate(),
                              settings_ui.DeviceCardDelegate)

    def test_the_second_line_is_the_connection_not_the_row_number(self):
        box = self._filled(self._devices(6))
        delegate = box.view().itemDelegate()
        # Row 0 is the "default" entry and carries no connection; row 1 is the
        # first device, and its sub-line is that device's kind.
        self.assertEqual(delegate.connection_text(0), "")
        self.assertEqual(delegate.connection_text(1), "USB")
        self.assertNotIn(",", delegate.connection_text(1),
                         "the (row, text) pair leaked through as the text")

    def test_a_card_row_is_taller_than_a_plain_one(self):
        long_box = self._filled(self._devices(6))
        short_box = self._filled([("t0", "Bulut (Gemini)", ""),
                                  ("t1", "Yerel (bu bilgisayar)", "")])
        self.app.processEvents()
        self.assertGreater(long_box._row_height(), short_box._row_height() + 5,
                           "a card row is the same height as a plain one")

    def test_a_card_row_is_tall_enough_for_both_of_its_lines(self):
        """The height has to fit the name and the label under it. Measuring
        with one font's line spacing left every second line sitting on the
        row below it."""
        from PyQt6.QtWidgets import QStyleOptionViewItem
        box = self._filled(self._devices(6))
        self.app.processEvents()
        delegate = box.view().itemDelegate()
        view = box.view()
        opt = QStyleOptionViewItem()
        opt.font = view.font()
        opt.fontMetrics = view.fontMetrics()
        opt.rect = QRect(0, 0, 300, 100)
        index = view.model().index(1, 0)
        hint = delegate.sizeHint(opt, index)
        small = QFont(view.font())
        small.setPointSizeF(max(8.0, view.font().pointSizeF() - 1.5))
        needed = (QFontMetrics(view.font()).lineSpacing()
                  + QFontMetrics(small).lineSpacing()
                  + settings_ui.DeviceCardDelegate.PAINT_PADDING_TOP
                  + settings_ui.DeviceCardDelegate.PAINT_PADDING_BOTTOM)
        self.assertGreaterEqual(hint.height(), needed,
                                f"card is {hint.height()}px, needs {needed}px")


class TestConnectionGuess(unittest.TestCase):
    """What the card says under a device name, and what it refuses to guess.

    Windows has no field for this, so it is read out of the names PortAudio
    reports. A wrong "USB" on a Bluetooth headset is worse than no second
    line at all, so the guess is only made when something actually matches.
    """

    def test_the_kinds_a_device_can_be(self):
        self.assertEqual(audio._connection_kind("Kulaklık (REDMI Buds 8 Lite) "
                                                "- Hands-Free"),
                         "bluetooth")
        self.assertEqual(audio._connection_kind(
            "Mikrofon (3- USBGH8-Plus-7.1-ENC)"), "usb")
        self.assertEqual(audio._connection_kind(
            "Mikrofon (Realtek HD Audio Mic input)"), "built-in")
        self.assertEqual(audio._connection_kind(
            "Microsoft Ses Eşleştiricisi - Input"), "built-in")

    def test_a_name_that_says_nothing_gets_no_second_line(self):
        self.assertEqual(audio._connection_kind("Karaoke mikrofonu"), "")

    def test_bluetooth_wins_over_a_usb_word_in_the_name(self):
        """A Bluetooth headset can be plugged into a USB port and say so in
        its name; the transport is what matters when choosing where it is."""
        self.assertEqual(
            audio._connection_kind("Kulaklık (USB Kulaklık) Hands-Free"),
            "bluetooth")

    def test_describe_sources_agrees_with_list_sources(self):
        """The card's second line must come from the same device list the
        recording code uses, or the two can name different devices."""
        with mock.patch.object(audio, "list_sources",
                               return_value=[("a", "Mikrofon (USBGH8)"),
                                             ("b", "Kulaklık Hands-Free"),
                                             ("c", "Karaoke")]):
            described = audio.describe_sources()
        self.assertEqual([row[0] for row in described], ["a", "b", "c"])
        self.assertEqual([row[2] for row in described],
                         ["usb", "bluetooth", ""])

    def test_describe_monitors_agrees_with_list_monitors(self):
        with mock.patch.object(audio, "list_monitors",
                               return_value=[("a", "Stereo Karışımı (Realtek)"),
                                             ("b", "Kulaklık Hands-Free")]):
            described = audio.describe_monitors()
        self.assertEqual([row[2] for row in described],
                         ["built-in", "bluetooth"])


class TestPlacementMath(unittest.TestCase):
    """The popup placement decision, without needing a screen.

    _choose_placement is pure arithmetic so the cases a real monitor cannot
    produce on demand — a list taller than both sides — are still pinned down.
    Every result must sit fully inside the screen: a popup pushed off-screen
    is what the user reported as a list showing nothing at all.
    """

    # A plain alias would become a bound method (self counts as an argument);
    # keep it static so the call reads as the arithmetic it is.
    @staticmethod
    def place(*args):
        return settings_ui.FitsOnScreenCombo._choose_placement(*args)

    def assertInside(self, result, screen_top, screen_bottom):
        self.assertIsNotNone(result, "expected a placement, got None")
        top, height = result
        self.assertGreaterEqual(top, screen_top, "hangs off the top")
        self.assertLessEqual(top + height - 1, screen_bottom,
                             "hangs off the bottom")
        self.assertGreater(height, 0, "zero-height popup shows nothing")

    def test_qt_placement_that_fits_is_untouched(self):
        self.assertIsNone(self.place(500, 528, 415, 45, 10, 0, 1031,
                                     528, 943))

    def test_qt_top_overflow_moves_below_the_box(self):
        # Qt lines the selected row up with the box; with a late selection
        # that puts the popup's top above the screen even though the whole
        # list fits below.
        self.assertEqual(self.place(500, 528, 415, 45, 10, 0, 1031,
                                    -100, 315),
                         (528, 415))

    def test_no_room_below_opens_upward_at_full_height(self):
        self.assertEqual(self.place(900, 928, 200, 24, 10, 0, 1031,
                                    928, 1200),
                         (700, 200))

    def test_neither_side_fits_takes_the_roomier_side_shrunk(self):
        # A 415px list, 300px below and 100px above: must come back at most
        # 300 high and fully inside, so it scrolls instead of vanishing.
        result = self.place(100, 128, 415, 45, 10, 0, 399,
                            128, 600)
        self.assertInside(result, 0, 399)
        self.assertLessEqual(result[1], 300 + 1)

    def test_neither_side_fits_above_roomier_opens_upward_shrunk(self):
        result = self.place(300, 328, 415, 45, 10, 0, 399,
                            -200, 215)
        self.assertInside(result, 0, 399)
        self.assertLessEqual(result[1], 300 + 1)

    def test_result_always_inside_across_a_sweep(self):
        for screen_h in (600, 800, 1032, 1392):
            bottom = screen_h - 1
            for box_top in (20, 200, 500, 900, 1200):
                if box_top >= bottom:
                    continue
                for full in (91, 200, 415, 900):
                    result = self.place(box_top, box_top + 28, full, 45, 10,
                                        0, bottom, box_top + 28,
                                        box_top + 28 + full)
                    if result is not None:
                        self.assertInside(result, 0, bottom)


class TestDropdownsStayOnScreen(unittest.TestCase):
    """A combo's popup opens where its box is, and Qt clips whatever hangs off
    the screen rather than opening upward. A dropdown in the last row of the
    settings window on a short screen therefore showed its final item sliced in
    half — the report that started this."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _open(self, box, avail_bottom):
        """Open the popup and report how far it hangs off the screen."""
        box.showPopup()
        self.app.processEvents()
        rect = box.view().window().geometry()
        box.hidePopup()
        self.app.processEvents()
        return rect.bottom() - avail_bottom, -rect.top()

    def test_short_lists_use_the_menu_long_lists_the_picker(self):
        for count in (2, 4, 7, 8):
            box = settings_ui.FitsOnScreenCombo()
            box.addItems([f"item {index}" for index in range(count)])
            with mock.patch.object(box, "_search_picker") as picker, \
                 mock.patch.object(box, "_menu_popup") as menu, \
                 mock.patch.object(QComboBox, "showPopup") as native:
                box.showPopup()
            self.assertEqual(menu.call_count, 1)
            self.assertEqual(picker.call_count, 0)
            self.assertEqual(native.call_count, 0)
        for count in (9, 44):
            box = settings_ui.FitsOnScreenCombo()
            box.addItems([f"item {index}" for index in range(count)])
            with mock.patch.object(box, "_search_picker") as picker, \
                 mock.patch.object(box, "_menu_popup") as menu, \
                 mock.patch.object(QComboBox, "showPopup") as native:
                box.showPopup()
            self.assertEqual(picker.call_count, 1)
            self.assertEqual(menu.call_count, 0)
            self.assertEqual(native.call_count, 0)

    def test_every_settings_combo_is_protected(self):
        """Applied everywhere rather than patched per screenshot: which
        dropdown breaks depends on where the window sits and how tall the
        screen is, and neither is knowable until the click."""
        tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(tmp.name)
        with mock.patch.object(cfg, "CONFIG_DIR", root / "cfg"), \
             mock.patch.object(cfg, "CONFIG_FILE", root / "cfg" / "config.json"), \
             mock.patch.object(cfg, "DATA_DIR", root / "data"), \
             mock.patch.object(cfg, "HISTORY_FILE", root / "data" / "h.jsonl"), \
             mock.patch.object(cfg, "MEETINGS_DIR", root / "data" / "m"), \
             mock.patch.object(cfg, "MEETINGS_FILE", root / "data" / "m.jsonl"), \
             mock.patch.object(cfg.credential_store, "read", return_value=""), \
             mock.patch.object(cfg.credential_store, "read_all", return_value=[]), \
             mock.patch.object(cfg.credential_store, "write_all"), \
             mock.patch.object(settings_ui.audio, "list_sources", return_value=[]), \
             mock.patch.object(settings_ui.audio, "refresh_devices"), \
             mock.patch.object(settings_ui.audio, "list_monitors", return_value=[]), \
             mock.patch.object(settings_ui.startup, "is_enabled", return_value=True):
            window = settings_ui.SettingsWindow(cfg.Config(), "wordarc toggle")
        try:
            protected = window.findChildren(settings_ui.FitsOnScreenCombo)
            plain = [b for b in window.findChildren(QComboBox)
                     if not isinstance(b, settings_ui.FitsOnScreenCombo)]
            self.assertGreater(len(protected), 10, "expected the settings combos")
            self.assertEqual(plain, [], "a plain QComboBox is left unprotected")
        finally:
            window.deleteLater()

    def test_failed_save_rolls_back_in_memory_conf_before_close(self):
        tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(tmp.name)
        with mock.patch.object(cfg, "CONFIG_DIR", root / "cfg"), \
             mock.patch.object(cfg, "CONFIG_FILE", root / "cfg" / "config.json"), \
             mock.patch.object(cfg, "DATA_DIR", root / "data"), \
             mock.patch.object(cfg, "HISTORY_FILE", root / "data" / "h.jsonl"), \
             mock.patch.object(cfg, "MEETINGS_DIR", root / "data" / "m"), \
             mock.patch.object(cfg, "MEETINGS_FILE", root / "data" / "m.jsonl"), \
             mock.patch.object(cfg.credential_store, "read", return_value=""), \
             mock.patch.object(cfg.credential_store, "read_all", return_value=[]), \
             mock.patch.object(cfg.credential_store, "write_all"), \
             mock.patch.object(settings_ui.audio, "list_sources", return_value=[]), \
             mock.patch.object(settings_ui.audio, "refresh_devices"), \
             mock.patch.object(settings_ui.audio, "list_monitors", return_value=[]), \
             mock.patch.object(settings_ui.startup, "is_enabled", return_value=True):
            conf = cfg.Config()
            original_max = conf["max_seconds"]
            window = settings_ui.SettingsWindow(conf, "wordarc toggle")
            try:
                window.max_seconds.setValue(original_max + 30)
                window.start_with_windows.setChecked(False)
                with mock.patch.object(settings_ui.startup, "set_enabled",
                                       side_effect=settings_ui.startup.StartupError("denied")), \
                     mock.patch.object(settings_ui, "warn_box"):
                    window._save()
                self.assertEqual(conf["max_seconds"], original_max)
                window.close()
                self.assertEqual(cfg.Config()["max_seconds"], original_max)
            finally:
                window.deleteLater()
                tmp.cleanup()
