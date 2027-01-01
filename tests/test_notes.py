import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import pathlib
import tempfile
import unittest
from unittest import mock

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtWidgets import QApplication

import api
import config as cfg
import i18n
import notes
import overlay
import settings_ui
import theme


class _FakeConf:
    def __init__(self, overrides=None):
        import copy
        self.data = copy.deepcopy(cfg.DEFAULTS)
        if overrides:
            self.data.update(overrides)
        self.fresh = False
        self.settings_write_blocked = False
        self.saved = 0

    def __getitem__(self, key):
        return self.data[key]

    def __setitem__(self, key, value):
        self.data[key] = value

    def get(self, key, default=None):
        return self.data.get(key, default)

    def gemini_keys(self):
        return ["fake-key"]

    def stored_gemini_keys_verified(self):
        return (["fake-key"], True)

    def claim_api_slot(self, n):
        return 0

    def record_api_success(self, slot, n):
        pass

    def record_api_attempt(self, slot, n):
        pass

    def rotation_stamps(self, n):
        return [""] * max(0, n)

    def save(self):
        self.saved += 1

    def note_stt_engine(self):
        return self.data.get("note_stt_engine") or self.data.get("transcribe_engine", "cloud")

    def note_language(self):
        return self.data.get("note_language") or self.data.get("language", "tr")

    def note_prompt(self):
        return (self.data.get("note_prompt") or "").strip() or cfg.default_note_prompt()


class TestNoteParsing(unittest.TestCase):
    def setUp(self):
        i18n.set_language("en")

    def test_derive_title_short_and_truncated(self):
        self.assertEqual(notes.derive_title("Buy coffee tomorrow. Also milk."), "Buy coffee tomorrow")
        long_text = " ".join(["word"] * 30)
        title = notes.derive_title(long_text, max_len=40)
        self.assertTrue(title.endswith("…"))
        self.assertLessEqual(len(title), 40)
        self.assertEqual(notes.derive_title("   "), "Untitled note")

    def test_normalize_tags(self):
        self.assertEqual(notes.normalize_tags("#Work, idea; WORK, #deep focus"), ["work", "idea", "deep-focus"])
        self.assertEqual(notes.normalize_tags("#one #two"), ["one", "two"])

    def test_parse_note_response_en_and_tr(self):
        title, body, tags = notes.parse_note_response(
            "# Grocery list\n\n- Milk\n- Coffee\n\nTags: home, shopping"
        )
        self.assertEqual(title, "Grocery list")
        self.assertEqual(body, "- Milk\n- Coffee")
        self.assertEqual(tags, ["home", "shopping"])

        title_tr, body_tr, tags_tr = notes.parse_note_response(
            "# Sunum kontrolü\n\nGiriş slaytını güncelle.\n\nEtiketler: iş, sunum"
        )
        self.assertEqual(title_tr, "Sunum kontrolü")
        self.assertEqual(body_tr, "Giriş slaytını güncelle.")
        self.assertEqual(tags_tr, ["iş", "sunum"])

    def test_parse_note_response_fallbacks(self):
        title, body, tags = notes.parse_note_response("", fallback_raw="Call dentist on Friday")
        self.assertEqual(title, "Call dentist on Friday")
        self.assertEqual(body, "Call dentist on Friday")
        self.assertEqual(tags, [])

        title2, body2, _ = notes.parse_note_response("```\n# Fenced title\n\nHello\n```")
        self.assertEqual(title2, "Fenced title")
        self.assertEqual(body2, "Hello")


class TestNoteStoreDurability(unittest.TestCase):
    def setUp(self):
        i18n.set_language("en")
        self._tmp = tempfile.TemporaryDirectory()
        self.notes_dir = pathlib.Path(self._tmp.name) / "notes"

    def tearDown(self):
        self._tmp.cleanup()

    def test_crud_filters_search_and_undo(self):
        store = notes.NoteStore(self.notes_dir)
        n1 = store.add_note(title="Alpha task", body="Fix login bug", tags=["work"])
        n2 = store.add_note(title="Beta idea", body="Voice shortcut", tags=["idea"], pinned=True)
        n3 = store.add_note(title="Gamma done", body="Already finished", done=True)
        n4 = store.add_note(title="Delta old", body="Archived item", archived=True)

        self.assertEqual(store.counts(), {"active": 2, "done": 1, "archive": 1, "all": 4})
        active = store.list_notes(status="active")
        self.assertEqual([n["id"] for n in active], [n2["id"], n1["id"]])  # pinned first
        self.assertEqual([n["id"] for n in store.list_notes(status="done")], [n3["id"]])
        self.assertEqual([n["id"] for n in store.list_notes(status="archive")], [n4["id"]])
        self.assertEqual([n["id"] for n in store.list_notes(status="all", query="login")], [n1["id"]])

        store.toggle_done(n1["id"])
        self.assertTrue(store.get(n1["id"])["done"])
        store.toggle_archive(n2["id"])
        self.assertTrue(store.get(n2["id"])["archived"])

        removed = store.delete_note(n3["id"])
        self.assertIsNotNone(removed)
        self.assertIsNone(store.get(n3["id"]))
        store.restore_note(removed)
        self.assertIsNotNone(store.get(n3["id"]))

    def test_atomic_save_creates_bak_and_daily_snapshot(self):
        store = notes.NoteStore(self.notes_dir)
        store.add_note(title="First", body="Important note")
        self.assertTrue(store.notes_file.is_file())
        daily = list(store.backups_dir.glob("notes-*.json"))
        self.assertEqual(len(daily), 1)

        store.add_note(title="Second", body="Second note")
        self.assertTrue(store.backup_file.is_file())
        bak_payload = json.loads(store.backup_file.read_text(encoding="utf-8"))
        self.assertEqual(len(bak_payload["notes"]), 1)

    def test_corrupt_primary_recovers_from_bak_and_preserves_corrupt(self):
        store = notes.NoteStore(self.notes_dir)
        store.add_note(title="Keep me", body="Safe text")
        store.add_note(title="Second", body="More text")
        store.notes_file.write_text("{corrupt json", encoding="utf-8")

        recovered = notes.NoteStore(self.notes_dir)
        self.assertFalse(recovered.write_blocked)
        self.assertTrue(recovered.recovered_from)
        self.assertTrue((self.notes_dir / "notes.json.corrupt").is_file())
        self.assertGreaterEqual(len(recovered.all_notes()), 1)

    def test_corrupt_primary_recovers_from_daily_backup_when_bak_missing(self):
        store = notes.NoteStore(self.notes_dir)
        store.add_note(title="Snapshot saved", body="From daily")
        store.notes_file.write_text("not json!", encoding="utf-8")
        store.backup_file.unlink(missing_ok=True)

        recovered = notes.NoteStore(self.notes_dir)
        self.assertFalse(recovered.write_blocked)
        self.assertEqual(len(recovered.all_notes()), 1)
        self.assertEqual(recovered.all_notes()[0]["title"], "Snapshot saved")

    def test_corrupt_primary_without_backups_blocks_writes(self):
        self.notes_dir.mkdir(parents=True, exist_ok=True)
        (self.notes_dir / "notes.json").write_text("broken!!!", encoding="utf-8")

        store = notes.NoteStore(self.notes_dir)
        self.assertTrue(store.write_blocked)
        self.assertTrue((self.notes_dir / "notes.json.corrupt").is_file())
        self.assertFalse(store._save_locked())

    def test_export_and_merge_import_and_markdown(self):
        store = notes.NoteStore(self.notes_dir)
        n1 = store.add_note(title="One", body="Body one", tags=["a"])
        export_path = self.notes_dir / "backup.json"
        self.assertEqual(store.export_json(export_path), 1)

        md_path = self.notes_dir / "all.md"
        self.assertEqual(store.export_markdown(md_path), 1)
        self.assertIn("# One", md_path.read_text(encoding="utf-8"))

        store2 = notes.NoteStore(pathlib.Path(self._tmp.name) / "notes2")
        n2 = store2.add_note(title="Two", body="Body two")
        added, updated = store2.import_json(export_path)
        self.assertEqual((added, updated), (1, 0))
        ids = {n["id"] for n in store2.all_notes()}
        self.assertEqual(ids, {n1["id"], n2["id"]})


class TestNotePipeline(unittest.TestCase):
    def setUp(self):
        i18n.set_language("en")
        self._tmp = tempfile.TemporaryDirectory()
        self.store = notes.NoteStore(pathlib.Path(self._tmp.name) / "notes")

    def tearDown(self):
        self._tmp.cleanup()

    def test_deliver_cleanup_enabled_saves_structured_note(self):
        conf = _FakeConf({"note_cleanup_enabled": True, "skip_silent": False, "filter_hallucinations": False})
        pipe = notes.NotePipeline(conf, self.store)
        seen = []
        pipe.finished.connect(lambda note, warn, oid: seen.append((note, warn, oid)))

        fake_client = mock.Mock()
        fake_client.active_slot = 0
        fake_client.cleanup.return_value = "# Weekly plan\n\n- Finish report\n\nTags: work"

        pipe._deliver("um weekly plan finish report", None, 4.0, (), "op1", fake_client, ["k"], True, "cloud")
        self.assertEqual(len(seen), 1)
        note, warn, oid = seen[0]
        self.assertEqual(warn, "")
        self.assertEqual(oid, "op1")
        self.assertEqual(note["title"], "Weekly plan")
        self.assertEqual(note["body"], "- Finish report")
        self.assertEqual(note["tags"], ["work"])
        self.assertEqual(note["raw_transcript"], "um weekly plan finish report")
        self.assertTrue(note["cleaned"])

    def test_deliver_cleanup_disabled_saves_raw_note(self):
        conf = _FakeConf({"note_cleanup_enabled": False, "skip_silent": False, "filter_hallucinations": False})
        pipe = notes.NotePipeline(conf, self.store)
        seen = []
        pipe.finished.connect(lambda note, warn, oid: seen.append((note, warn, oid)))
        fake_client = mock.Mock()

        pipe._deliver("Remember to buy bread", None, 2.0, (), "op2", fake_client, [], False, "local")
        fake_client.cleanup.assert_not_called()
        self.assertEqual(seen[0][0]["body"], "Remember to buy bread")
        self.assertFalse(seen[0][0]["cleaned"])

    def test_deliver_cleanup_error_falls_back_to_raw_with_warning(self):
        conf = _FakeConf({"note_cleanup_enabled": True, "skip_silent": False, "filter_hallucinations": False})
        pipe = notes.NotePipeline(conf, self.store)
        seen = []
        pipe.finished.connect(lambda note, warn, oid: seen.append((note, warn, oid)))

        fake_client = mock.Mock()
        fake_client.active_slot = 0
        fake_client.cleanup.side_effect = api.ApiError("timeout")

        pipe._deliver("Important meeting detail", None, 3.0, (), "op3", fake_client, ["k"], True, "cloud")
        self.assertEqual(len(seen), 1)
        note, warn, _ = seen[0]
        self.assertIn("timeout", warn)
        self.assertEqual(note["body"], "Important meeting detail")
        self.assertFalse(note["cleaned"])

    def test_reprocess_updates_existing_note(self):
        existing = self.store.add_note(
            title="Raw title", body="raw text", raw_transcript="um call alex tomorrow", cleaned=False)
        conf = _FakeConf({"note_cleanup_enabled": True})
        pipe = notes.NotePipeline(conf, self.store)
        seen = []
        pipe.finished.connect(lambda note, warn, oid: seen.append((note, warn, oid)))

        fake_client = mock.Mock()
        fake_client.active_slot = 0
        fake_client.cleanup.return_value = "# Call Alex\n\nCall Alex tomorrow.\n\nTags: calls"
        with mock.patch("api.GeminiClient", return_value=fake_client):
            pipe._work_reprocess(existing["id"], existing["raw_transcript"], "op4")

        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0]["title"], "Call Alex")
        self.assertEqual(seen[0][0]["tags"], ["calls"])
        self.assertTrue(seen[0][0]["cleaned"])


class TestNoteOverlayAndSettingsUi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        i18n.set_language("en")
        self._tmp = tempfile.TemporaryDirectory()
        self.store = notes.NoteStore(pathlib.Path(self._tmp.name) / "notes")

    def tearDown(self):
        theme.set_mode = None
        self._tmp.cleanup()

    def test_overlay_show_note_paints_dark_and_light(self):
        ov = overlay.Overlay()
        for mode in ("dark", "light"):
            theme.ThemeManager.apply(mode, self.app)
            ov.show_note()
            ov.push_level(0.45)
            ov.set_seconds(12.0)
            img = QImage(ov.size(), QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(Qt.GlobalColor.transparent)
            ov.render(img)
            self.assertEqual(ov.state, "note")
        ov.dismiss()

    def test_settings_notes_tab_and_shortcut_relocation_and_sync(self):
        root = pathlib.Path(self._tmp.name) / "ui"
        with mock.patch.object(cfg, "CONFIG_DIR", root / "cfg"), \
             mock.patch.object(cfg, "CONFIG_FILE", root / "cfg" / "config.json"), \
             mock.patch.object(cfg, "DATA_DIR", root / "data"), \
             mock.patch.object(cfg, "HISTORY_FILE", root / "data" / "history.jsonl"), \
             mock.patch.object(cfg, "MEETINGS_DIR", root / "data" / "meetings"), \
             mock.patch.object(cfg, "MEETINGS_FILE", root / "data" / "meetings.jsonl"), \
             mock.patch.object(cfg, "NOTES_DIR", self.store.notes_dir), \
             mock.patch.object(cfg, "NOTES_FILE", self.store.notes_file), \
             mock.patch.object(cfg.credential_store, "read", return_value=""), \
             mock.patch.object(cfg.credential_store, "read_all", return_value=[]), \
             mock.patch.object(cfg.credential_store, "write_all"), \
             mock.patch.object(settings_ui.audio, "list_sources", return_value=[]), \
             mock.patch.object(settings_ui.audio, "list_monitors", return_value=[]), \
             mock.patch.object(settings_ui.audio, "refresh_devices"), \
             mock.patch.object(settings_ui.startup, "is_enabled", return_value=True), \
             mock.patch.object(settings_ui.startup, "set_enabled"), \
             mock.patch.object(settings_ui.localspeech.vulkan_speech, "available", return_value=False):
            win = settings_ui.SettingsWindow(cfg.Config(), "wordarc")
            win.set_note_store(self.store)
            try:
                # 1. Default opening page is "notes", first nav item is "notes", note_shortcut is empty.
                self.assertEqual(win.current_page(), "notes")
                self.assertEqual(win.nav.item(0).data(Qt.ItemDataRole.UserRole), "notes")
                self.assertEqual(win.note_shortcut.currentText(), "")

                # 2. Dictation shortcut is inside the Dictation drawer, NOT main dictation page.
                dictation_drawer = win._drawers["dictation"]
                self.assertTrue(dictation_drawer.isAncestorOf(win.shortcut))
                self.assertFalse(win.shortcut.parentWidget() is None)
                self.assertFalse(win.dictation_output.parentWidget().isAncestorOf(win.shortcut))

                # 3. Persistent collapsible sidebar + contextual tool settings button below nav.
                self.assertTrue(win.tool_settings_button.isVisibleTo(win) or not win.tool_settings_button.isHidden())
                self.assertEqual(win.tool_settings_button.text(), i18n.t("Notes settings"))
                win.navigate_to("dictation")
                self.assertEqual(win.tool_settings_button.text(), i18n.t("Dictation settings"))
                win.tool_settings_button.setChecked(True)
                self.assertTrue(dictation_drawer.isVisible())
                win.tool_settings_button.setChecked(False)
                self.assertFalse(dictation_drawer.isVisible())
                win.navigate_to("settings")
                self.assertTrue(win.tool_settings_button.isHidden())
                win.navigate_to("notes")

                expanded_w = win.sidebar_container.width()
                win._toggle_sidebar_collapsed()
                self.assertTrue(win._sidebar_collapsed)
                self.assertTrue(win.conf.get("sidebar_collapsed"))
                self.assertLessEqual(win.sidebar_container.maximumWidth(), 60)
                self.assertEqual(win.nav.item(0).text(), "")
                self.assertEqual(win.tool_settings_button.text(), "")
                win._toggle_sidebar_collapsed()
                self.assertFalse(win._sidebar_collapsed)
                self.assertFalse(win.conf.get("sidebar_collapsed"))
                self.assertEqual(win.nav.item(0).text(), i18n.t("Notes"))
                self.assertGreaterEqual(win.sidebar_container.minimumWidth(), 100)

                # 4. Two-way shortcut sync for both Dictation and Notes.
                mirrors = {partner: mirror for mirror, partner in win._shortcut_mirrors}
                self.assertIn(win.shortcut, mirrors)
                self.assertIn(win.note_shortcut, mirrors)
                mirrors[win.note_shortcut].assign("Ctrl+Alt+N")
                self.assertEqual(win.note_shortcut.currentText(), "Ctrl+Alt+N")
                win.shortcut.assign("Ctrl+Shift+Space")
                self.assertEqual(mirrors[win.shortcut].currentText(), "Ctrl+Shift+Space")

                # 5. Notes tab full-width list + popup editor dialog + CRUD + Undo flow.
                win.navigate_to("notes")
                win._create_blank_note()
                self.assertTrue(win._note_dialog.isVisible())
                win.note_title_edit.setText("Presentation checklist")
                win.note_tags_edit.setText("work, slides")
                win.note_body_edit.setPlainText("Check chart numbers")
                win._flush_note_edit()

                self.assertEqual(len(self.store.all_notes()), 1)
                win.note_search.setText("chart")
                self.assertEqual(win.note_list.count(), 1)
                win.note_search.setText("nomatch")
                self.assertEqual(win.note_list.count(), 0)
                win.note_search.setText("")

                win._toggle_current_note_done()
                self.assertEqual(self.store.counts()["done"], 1)
                win._set_note_filter("done")
                self.assertEqual(win.note_list.count(), 1)

                win._delete_current_note()
                self.assertEqual(len(self.store.all_notes()), 0)
                self.assertFalse(win._note_dialog.isVisible())
                self.assertFalse(win.note_undo_bar.isHidden())
                win._undo_delete_note()
                self.assertEqual(len(self.store.all_notes()), 1)
            finally:
                win.close()
                win.deleteLater()


if __name__ == "__main__":
    unittest.main()
