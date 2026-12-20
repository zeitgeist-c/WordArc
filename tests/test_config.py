import unittest, os, json, tempfile, pathlib, threading
from unittest import mock
import config as cfg

class TestConfigPaths(unittest.TestCase):
    def test_config_dir_uses_appdata(self):
        self.assertEqual(cfg.CONFIG_DIR.name, "WordArc")
        self.assertIn("WordArc", str(cfg.CONFIG_DIR))
    def test_data_dir_uses_localappdata(self):
        self.assertEqual(cfg.DATA_DIR.name, "WordArc")

class TestRecordingRescue(unittest.TestCase):
    def test_same_second_recording_rescues_preserve_every_file(self):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            with mock.patch.object(cfg, "RECORDINGS_DIR", root / "rescued"), \
                 mock.patch.object(cfg.time, "strftime", return_value="fixed-time"):
                paths = []
                for index in range(7):
                    source = root / f"take-{index}.wav"
                    source.write_bytes(bytes([index]))
                    paths.append(cfg.rescue_recording(source))
            self.assertEqual(len(set(paths)), 7)
            self.assertEqual([pathlib.Path(path).read_bytes() for path in paths],
                             [bytes([index]) for index in range(7)])


class TestConfigLoadSave(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_cfg = cfg.CONFIG_DIR
        self.old_file = cfg.CONFIG_FILE
        self.old_data = cfg.DATA_DIR
        self.old_history = cfg.HISTORY_FILE
        cfg.CONFIG_DIR = pathlib.Path(self.tmp.name) / "cfg"
        cfg.CONFIG_FILE = cfg.CONFIG_DIR / "config.json"
        cfg.DATA_DIR = pathlib.Path(self.tmp.name) / "data"
        cfg.HISTORY_FILE = cfg.DATA_DIR / "history.jsonl"
        cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    def tearDown(self):
        cfg.CONFIG_DIR = self.old_cfg
        cfg.CONFIG_FILE = self.old_file
        cfg.DATA_DIR = self.old_data
        cfg.HISTORY_FILE = self.old_data / "history.jsonl"
        self.tmp.cleanup()
    def test_defaults_loaded(self):
        c = cfg.Config()
        self.assertEqual(c["language"], "tr")
        self.assertEqual(c["theme_mode"], "dark")
        self.assertEqual(c["config_schema"], 5)
        self.assertTrue(c["start_with_windows"])
        self.assertTrue(c["close_to_tray"])
        self.assertEqual(c["screenshot_shortcut"], "Ctrl+Alt+S")
        self.assertEqual(c["all_screens_shortcut"], "Alt+Pause")
        self.assertEqual(c["screenshot_directory"], "")
        self.assertEqual(c["screenshot_format"], "PNG")
    def test_invalid_theme_falls_back_to_dark(self):
        cfg.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        cfg.CONFIG_FILE.write_text(json.dumps({"theme_mode": "neon"}), encoding="utf-8")
        self.assertEqual(cfg.Config()["theme_mode"], "dark")
    def test_upgrade_keeps_start_with_windows_off(self):
        cfg.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        cfg.CONFIG_FILE.write_text(json.dumps(
            {"config_schema": 4, "start_with_windows": False}), encoding="utf-8")
        c = cfg.Config()
        self.assertFalse(c["start_with_windows"])
        c.save()
        self.assertFalse(cfg.Config()["start_with_windows"])

    def test_local_device_defaults_to_auto_and_bad_values_migrate(self):
        self.assertEqual(cfg.Config()["local_stt_device"], "auto")

    @unittest.skipUnless(os.name == "nt", "Uses Windows shortcut parsing")
    def test_upgrade_preserves_an_existing_alt_pause_binding(self):
        cfg.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        cfg.CONFIG_FILE.write_text(json.dumps({
            "audio_record_shortcut": "Menu + Pause",
        }), encoding="utf-8")
        config = cfg.Config()
        self.assertEqual(config["audio_record_shortcut"], "Menu + Pause")
        self.assertEqual(config["all_screens_shortcut"], "")
        cfg.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        cfg.CONFIG_FILE.write_text(json.dumps({"local_stt_device": "gpu"}), encoding="utf-8")
        self.assertEqual(cfg.Config()["local_stt_device"], "auto")
    def test_bad_window_size_resets_to_auto(self):
        cfg.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        cfg.CONFIG_FILE.write_text(json.dumps({"settings_size": [1600]}), encoding="utf-8")
        self.assertEqual(cfg.Config()["settings_size"], [])
        cfg.CONFIG_FILE.write_text(json.dumps({"settings_size": [1600, 900]}), encoding="utf-8")
        self.assertEqual(cfg.Config()["settings_size"], [1600, 900])
    def test_old_reading_defaults_migrate_to_tab_only(self):
        cfg.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        cfg.CONFIG_FILE.write_text(json.dumps({"tts_shortcut": "Ctrl+Shift+O", "tts_stop_shortcut": "Ctrl+Shift+X"}), encoding="utf-8")
        migrated = cfg.Config()
        self.assertEqual(migrated["tts_shortcut"], "")
        self.assertEqual(migrated["tts_stop_shortcut"], "")
    def test_save_then_load(self):
        stored = {"value": ""}
        with mock.patch.object(cfg.credential_store, "write",
                               side_effect=lambda value: stored.update(value=value)), \
             mock.patch.object(cfg.credential_store, "read",
                               side_effect=lambda: stored["value"]), \
             mock.patch.object(cfg.credential_store, "read_all",
                               side_effect=lambda: [stored["value"]]
                               if stored["value"] else []):
            c = cfg.Config()
            c["gemini_api_key"] = "ai-test"
            c.save()
            payload = json.loads(cfg.CONFIG_FILE.read_text(encoding="utf-8"))
            self.assertEqual(payload["gemini_api_key"], "")
            c2 = cfg.Config()
            self.assertEqual(c2["gemini_api_key"], "")
            self.assertEqual(c2.gemini_key(), "ai-test")
            self.assertEqual(c2.gemini_keys(), ["ai-test"])

    def test_plaintext_key_is_migrated_to_credential_store_on_load(self):
        cfg.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        cfg.CONFIG_FILE.write_text(json.dumps({"gemini_api_key": "legacy-plain"}), encoding="utf-8")
        stored = {"value": ""}
        with mock.patch.object(cfg.credential_store, "write",
                               side_effect=lambda value: stored.update(value=value)):
            c = cfg.Config()
        self.assertEqual(stored["value"], "legacy-plain")
        self.assertEqual(c["gemini_api_key"], "")
        payload = json.loads(cfg.CONFIG_FILE.read_text(encoding="utf-8"))
        self.assertEqual(payload["gemini_api_key"], "")

    def test_plaintext_key_stays_when_credential_store_unavailable(self):
        cfg.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        cfg.CONFIG_FILE.write_text(json.dumps({"gemini_api_key": "legacy-plain"}), encoding="utf-8")
        with mock.patch.object(cfg.credential_store, "write",
                               side_effect=cfg.credential_store.CredentialError("unavailable")):
            c = cfg.Config()
        self.assertEqual(c["gemini_api_key"], "legacy-plain")
        payload = json.loads(cfg.CONFIG_FILE.read_text(encoding="utf-8"))
        self.assertEqual(payload["gemini_api_key"], "legacy-plain")

    def test_fits_type_rules_and_deepcopy_defaults(self):
        self.assertTrue(cfg._fits(0.9, 1))
        self.assertFalse(cfg._fits(0.9, True))
        self.assertFalse(cfg._fits(10, True))
        self.assertTrue(cfg._fits(True, False))
        c1 = cfg.Config()
        c2 = cfg.Config()
        c1["settings_size"].append(999)
        self.assertEqual(c2["settings_size"], [])

    def test_environment_key_is_used_only_without_stored_keys(self):
        with mock.patch.object(cfg.credential_store, "read_all",
                               return_value=["stored"]), \
             mock.patch.dict(os.environ, {"GEMINI_API_KEY": "environment"}):
            self.assertEqual(cfg.Config().gemini_keys(), ["stored"])
        with mock.patch.object(cfg.credential_store, "read_all", return_value=[]), \
             mock.patch.object(cfg.credential_store, "read", return_value=""), \
             mock.patch.dict(os.environ, {"GEMINI_API_KEY": "environment"}):
            self.assertEqual(cfg.Config().gemini_keys(), ["environment"])
    def test_credential_failure_never_writes_plaintext_key(self):
        c = cfg.Config()
        c["gemini_api_key"] = "must-not-touch-disk"
        with mock.patch.object(
                cfg.credential_store, "write",
                side_effect=cfg.credential_store.CredentialError("unavailable")):
            with self.assertRaises(OSError):
                c.save()
        self.assertFalse(cfg.CONFIG_FILE.exists())
    def test_unknown_keys_ignored(self):
        cfg.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        cfg.CONFIG_FILE.write_text(json.dumps({"unknown_key": "ignored"}), encoding="utf-8")
        c = cfg.Config()
        self.assertNotIn("unknown_key", c.data)

    def test_a_settings_file_in_another_encoding_does_not_stop_the_app(self):
        """A UnicodeDecodeError is not a JSONDecodeError.

        It escaped load() and reached main(), which meant no window and no log:
        the file is now read as far as it can be, and a copy is kept.
        """
        cfg.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        cfg.CONFIG_FILE.write_bytes(
            '{"cleanup_prompt": "açıklama"}'.encode("cp1254"))
        c = cfg.Config()
        self.assertEqual(c["cleanup_prompt"], cfg.DEFAULTS["cleanup_prompt"])
        kept = cfg.CONFIG_FILE.parent / (cfg.CONFIG_FILE.name + ".corrupt")
        self.assertTrue(kept.exists(), "an unreadable settings file must be kept")

    def test_repeated_damage_preserves_originals_and_allows_recovery(self):
        conf = cfg.Config()
        conf["history_limit"] = 123
        conf.save()
        for raw in (b'{first', b'{second', b'{second'):
            cfg.CONFIG_FILE.write_bytes(raw)
            conf = cfg.Config()
            self.assertEqual(conf["history_limit"], 123)
            conf.save()
        self.assertCountEqual([p.read_bytes() for p in cfg.CONFIG_DIR.glob('config.json.corrupt*')],
                              [b'{first', b'{second'])

    def test_legacy_audio_recording_inherits_existing_targets(self):
        cfg.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        cfg.CONFIG_FILE.write_text(json.dumps({"mic_target": "Mic", "meeting_system_target": "Output"}))
        conf = cfg.Config()
        self.assertEqual(conf["audio_record_mic_target"], "Mic")
        self.assertEqual(conf["audio_record_system_target"], "Output")
        conf["audio_record_mic_target"] = ""
        conf.save()
        self.assertEqual(cfg.Config()["audio_record_mic_target"], "")

    def test_existing_profile_backup_recovers_when_primary_is_damaged(self):
        cfg.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        saved = {"theme_mode": "light", "history_limit": 123,
                 "ui_language": "tr", "config_schema": 5,
                 "tts_shortcut": "Ctrl+Shift+O", "future_option": [3]}
        cfg.CONFIG_FILE.write_text(json.dumps(saved), encoding="utf-8-sig")
        cfg.Config().ensure_backup()
        damaged = b'{"theme_mode": '
        cfg.CONFIG_FILE.write_bytes(damaged)
        recovered = cfg.Config()
        self.assertFalse(recovered.fresh)
        self.assertEqual(recovered["theme_mode"], "light")
        self.assertEqual(recovered["tts_shortcut"], "Ctrl+Shift+O")
        self.assertEqual(cfg.CONFIG_FILE.read_bytes(), damaged)
        recovered.save()
        stored = json.loads(cfg.CONFIG_FILE.read_text(encoding="utf-8"))
        self.assertEqual(stored["future_option"], [3])
        self.assertEqual(stored["history_limit"], 123)
        self.assertEqual(cfg.CONFIG_FILE.with_suffix(".json.corrupt").read_bytes(), damaged)
        self.assertEqual(json.loads(cfg.CONFIG_FILE.with_suffix(".json.bak").read_text(
            encoding="utf-8")), stored)

    def test_missing_primary_recovers_latest_save_before_legacy_settings(self):
        import brand_migration
        conf = cfg.Config()
        conf["history_limit"] = 79
        conf.save()
        conf["history_limit"] = 123
        conf.save()
        cfg.CONFIG_FILE.unlink()
        legacy = cfg.CONFIG_DIR.parent / "Verbatim"
        legacy.mkdir()
        (legacy / "config.json").write_text('{"history_limit": 5}', encoding="utf-8")
        brand_migration.migrate_storage(legacy, cfg.CONFIG_DIR,
                                        legacy / "data", cfg.DATA_DIR)
        self.assertFalse(cfg.CONFIG_FILE.exists())
        recovered = cfg.Config()
        self.assertFalse(recovered.fresh)
        self.assertEqual(recovered["history_limit"], 123)

    def test_unrecoverable_settings_cannot_be_overwritten_with_defaults(self):
        cfg.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        for invalid in (b'[]', b'{}', b'{"bad":'):
            with self.subTest(invalid=invalid):
                cfg.CONFIG_FILE.write_bytes(invalid)
                conf = cfg.Config()
                self.assertFalse(conf.fresh)
                with self.assertRaisesRegex(OSError, "could not recover"):
                    conf.save()
                self.assertEqual(cfg.CONFIG_FILE.read_bytes(), invalid)

    def test_a_setting_of_the_wrong_type_falls_back_to_its_default(self):
        """A hand-edited file can hold a number where a string belongs, and the
        strip()/int() calls that read it took the app down before it opened."""
        cfg.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        cfg.CONFIG_FILE.write_text(
            json.dumps({"cleanup_prompt": None, "history_limit": "many"}),
            encoding="utf-8")
        c = cfg.Config()
        self.assertEqual(c["cleanup_prompt"], cfg.DEFAULTS["cleanup_prompt"])
        self.assertEqual(c["history_limit"], cfg.DEFAULTS["history_limit"])
    def test_retired_default_models_are_migrated(self):
        cfg.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        cfg.CONFIG_FILE.write_text(json.dumps({
            "gemini_transcribe_model": "gemini-2.0-flash",
            "meeting_model": "gemini-2.0-flash-lite",
        }), encoding="utf-8")
        c = cfg.Config()
        self.assertEqual(c["gemini_transcribe_model"], "gemini-3.5-flash-lite")
        self.assertEqual(c["meeting_model"], "gemini-3.6-flash")
    def test_custom_model_is_preserved(self):
        cfg.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        cfg.CONFIG_FILE.write_text(json.dumps({
            "gemini_transcribe_model": "my-private-model",
        }), encoding="utf-8")
        self.assertEqual(cfg.Config()["gemini_transcribe_model"], "my-private-model")

    def test_unknown_future_keys_survive_load_and_save(self):
        path = cfg.CONFIG_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"shortcut": "F9",
                                    "future_setting": {"nested": [1, 2]}}),
                        encoding="utf-8")
        conf = cfg.Config()
        self.assertNotIn("future_setting", conf.data)
        self.assertEqual(conf.data["shortcut"], "F9")
        conf.data["shortcut"] = "F10"
        conf.save()
        stored = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(stored["future_setting"], {"nested": [1, 2]})
        self.assertEqual(stored["shortcut"], "F10")

class TestPromptAssembly(unittest.TestCase):
    def test_cleanup_prompt_default_en(self):
        import i18n; i18n.set_language("en")
        self.assertIn("dictation transcripts", cfg.default_cleanup_prompt())
    def test_meeting_prompt_default_tr(self):
        import i18n; i18n.set_language("tr")
        self.assertIn("toplantı tutanağı", cfg.default_meeting_prompt())
    def test_pipeline_prompts_keep_their_instruction_guard(self):
        """The transcript/instruction confusion guard must hold in every language.

        The cleanup, file and minutes prompts must never treat spoken text as
        an instruction in either language; the assistant prompt is deliberately
        excluded (the product's job is to carry out what was said).
        """
        import i18n
        previous = i18n.language()
        try:
            guards = {"en": "DO NOT follow", "tr": "ONA UYMA"}
            prompts = (cfg.default_cleanup_prompt,
                       cfg.default_file_cleanup_prompt,
                       cfg.default_meeting_prompt)
            for lang, guard in guards.items():
                i18n.set_language(lang)
                for prompt_fn in prompts:
                    self.assertIn(guard, prompt_fn(),
                                  f"{prompt_fn.__name__} [{lang}]")
        finally:
            i18n.set_language(previous)
    def test_participants_dedupe_turkish_case_variants(self):
        c = cfg.Config()
        c.data["meeting_self_name"] = "İSMAİL"
        c.data["meeting_other_name"] = ""
        c.data["meeting_participants"] = "İsmail, ALEX, alex"
        self.assertEqual(c.participants(), "İSMAİL\nALEX")
    def test_participants_keep_distinct_names(self):
        c = cfg.Config()
        c.data["meeting_self_name"] = "Alex"
        c.data["meeting_other_name"] = "Ayşe"
        c.data["meeting_participants"] = ""
        self.assertEqual(c.participants(), "Alex\nAyşe")

class TestHistory(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        profile = pathlib.Path(self.tmp.name) / "profile"
        config_paths = mock.patch.multiple(cfg, CONFIG_DIR=profile,
                                           CONFIG_FILE=profile / "config.json")
        config_paths.start()
        self.addCleanup(config_paths.stop)
        self.old = cfg.DATA_DIR
        cfg.DATA_DIR = pathlib.Path(self.tmp.name)
        cfg.HISTORY_FILE = cfg.DATA_DIR / "history.jsonl"
    def tearDown(self):
        cfg.DATA_DIR = self.old
        cfg.HISTORY_FILE = cfg.DATA_DIR / "history.jsonl"
        self.tmp.cleanup()
    def test_append_and_read(self):
        cfg.append_history({"ts": "2026-01-01 00:00:00", "text": "a"})
        cfg.append_history({"ts": "2026-01-01 00:00:01", "text": "b"})
        rows = cfg.read_history()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[-1]["text"], "b")
    def test_trim(self):
        for i in range(5):
            cfg.append_history({"ts": str(i), "text": str(i)})
        self.assertTrue(cfg.trim_history(2))
        rows = cfg.read_history()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["text"], "3")
    def test_trim_returns_false_without_rewriting(self):
        for i in range(2):
            cfg.append_history({"ts": str(i), "text": str(i)})
        before = cfg.HISTORY_FILE.read_bytes()
        self.assertFalse(cfg.trim_history(5))
        self.assertEqual(cfg.HISTORY_FILE.read_bytes(), before)
        self.assertFalse(cfg.trim_history(0))
    def test_concurrent_appends_do_not_lose_rows(self):
        threads = [threading.Thread(
            target=cfg.append_history,
            args=({"ts": str(i), "text": str(i)},)) for i in range(40)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(cfg.read_history()), 40)

    def test_two_threads_saving_at_once_keep_the_file(self):
        """The pipeline saves rotation while the GUI saves a setting.

        Both wrote CONFIG_FILE with the same .json.tmp name; one replace then
        lost the file to the other (PermissionError WinError 32), which the
        caller reported as "settings could not be saved".
        """
        c = cfg.Config()
        errors = []

        def write(index):
            for step in range(20):
                c["history_limit"] = index + step
                try:
                    c.save()
                except OSError as exc:
                    errors.append(exc)
                    return

        threads = [threading.Thread(target=write, args=(index,))
                   for index in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        payload = json.loads(cfg.CONFIG_FILE.read_text(encoding="utf-8"))
        self.assertIn("history_limit", payload)

class TestApiRotation(unittest.TestCase):
    def test_rotation_defaults_exist(self):
        self.assertIn("gemini_next_slot", cfg.DEFAULTS)
        self.assertIn("gemini_last_used", cfg.DEFAULTS)
        self.assertIn("gemini_usage", cfg.DEFAULTS)
        self.assertIn("gemini_labels", cfg.DEFAULTS)
        self.assertEqual(cfg.DEFAULTS["gemini_next_slot"], 0)
        self.assertEqual(cfg.DEFAULTS["gemini_last_used"], [])

    def _fresh_conf(self, n_keys, next_slot=0):
        conf = cfg.Config.__new__(cfg.Config)
        conf.data = dict(cfg.DEFAULTS)
        conf._unknown = {}
        conf.data["gemini_next_slot"] = next_slot
        conf.data["gemini_last_used"] = [""] * n_keys
        return conf

    def test_claim_returns_next_slot_without_advancing(self):
        conf = self._fresh_conf(n_keys=3, next_slot=2)
        self.assertEqual(conf.claim_api_slot(3), 2)
        self.assertEqual(conf.claim_api_slot(3), 2)

    def test_claim_wraps_and_clamps(self):
        self.assertEqual(self._fresh_conf(1).claim_api_slot(1), 0)
        self.assertEqual(self._fresh_conf(2, next_slot=99).claim_api_slot(2), 0)
        self.assertEqual(self._fresh_conf(2, next_slot=-1).claim_api_slot(2), 0)
        self.assertEqual(self._fresh_conf(0).claim_api_slot(0), 0)

    def test_record_success_advances_and_stamps(self):
        conf = self._fresh_conf(n_keys=3, next_slot=2)
        with mock.patch.object(cfg.Config, "save"):
            conf.record_api_success(2, n_keys=3)
        self.assertEqual(conf["gemini_next_slot"], 0)
        self.assertRegex(conf["gemini_last_used"][2],
                         r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
        self.assertEqual(conf["gemini_last_used"][:2], ["", ""])

    def test_record_attempt_advances_without_stamp(self):
        conf = self._fresh_conf(n_keys=2, next_slot=0)
        with mock.patch.object(cfg.Config, "save"):
            conf.record_api_attempt(0, n_keys=2)
        self.assertEqual(conf["gemini_next_slot"], 1)
        self.assertEqual(conf["gemini_last_used"], ["", ""])
        self.assertEqual(conf.usage_counts(2), ([0, 0], [0, 0]))

    def test_record_success_counts_daily_and_total(self):
        import datetime
        conf = self._fresh_conf(n_keys=2, next_slot=0)
        with mock.patch.object(cfg.Config, "save"):
            conf.record_api_success(1, n_keys=2)
            conf.record_api_success(1, n_keys=2)
        daily, totals = conf.usage_counts(2)
        self.assertEqual((daily, totals), ([0, 2], [0, 2]))
        self.assertEqual(conf.data["gemini_usage"]["day"],
                         datetime.date.today().isoformat())

    def test_daily_counts_reset_next_day_totals_keep(self):
        import datetime
        conf = self._fresh_conf(n_keys=2, next_slot=0)
        yesterday = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
        conf.data["gemini_usage"] = {"day": yesterday,
                                     "daily": [5, 1], "total": [9, 4]}
        daily, totals = conf.usage_counts(2)
        self.assertEqual((daily, totals), ([0, 0], [9, 4]))

    def test_key_labels_pad_and_trim(self):
        conf = self._fresh_conf(n_keys=2, next_slot=0)
        conf.data["gemini_labels"] = ["Ofis"]
        self.assertEqual(conf.key_labels(2), ["Ofis", ""])
        self.assertEqual(conf.key_labels(1), ["Ofis"])
        self.assertEqual(conf.key_labels(0), [])

    def test_record_normalises_shorter_stamp_list(self):
        conf = self._fresh_conf(n_keys=1, next_slot=0)
        with mock.patch.object(cfg.Config, "save"):
            conf.record_api_success(1, n_keys=2)
        self.assertEqual(len(conf["gemini_last_used"]), 2)
        self.assertEqual(conf["gemini_last_used"][0], "")
        self.assertEqual(conf["gemini_next_slot"], 0)

    def test_record_save_failure_does_not_raise(self):
        conf = self._fresh_conf(n_keys=2, next_slot=0)
        with mock.patch.object(cfg.Config, "save", side_effect=OSError("disk full")):
            conf.record_api_success(0, n_keys=2)
        self.assertEqual(conf["gemini_next_slot"], 1)

if __name__ == "__main__":
    unittest.main()
