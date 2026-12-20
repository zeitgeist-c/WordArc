import unittest, os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import ast
import pathlib

import i18n

class TestI18n(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.get(k) for k in ("LC_ALL", "LC_MESSAGES", "LANG")}
        os.environ.pop("LC_ALL", None)
        os.environ.pop("LC_MESSAGES", None)

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        i18n.set_language("en")

    def test_resolve_auto_en(self):
        os.environ["LANG"] = "C"
        self.assertEqual(i18n.resolve("auto"), "en")
    def test_resolve_legacy_auto_always_en(self):
        # 'auto' is gone: every unknown code, including auto in old configs,
        # falls back to the explicit English default; the OS language does not
        # take precedence.
        os.environ["LANG"] = "tr_TR.UTF-8"
        self.assertEqual(i18n.resolve("auto"), "en")
        self.assertEqual(i18n.resolve("xx"), "en")
    def test_resolve_known_codes(self):
        for code, _label in i18n.LANGUAGES:
            self.assertEqual(i18n.resolve(code), code)
    def test_default_language_is_english(self):
        import importlib
        importlib.reload(i18n)
        self.assertEqual(i18n.language(), "en")
    def test_t_en_passthrough(self):
        i18n.set_language("en")
        self.assertEqual(i18n.t("Start recording"), "Start recording")
    def test_t_tr_translates(self):
        i18n.set_language("tr")
        self.assertEqual(i18n.t("Start recording"), "Kaydı başlat")
    def test_t_formats_kwargs(self):
        i18n.set_language("en")
        self.assertEqual(i18n.t("{action}: {preview}", action="Pasted", preview="hi"), "Pasted: hi")
    def test_name_dative_tr(self):
        i18n.set_language("tr")
        self.assertEqual(i18n.name("Claude", "dative"), "Claude'a")
    def test_name_en_passthrough(self):
        i18n.set_language("en")
        self.assertEqual(i18n.name("Claude", "dative"), "Claude")
    def test_no_linux_strings_remain(self):
        i18n.set_language("en")
        from pathlib import Path
        src = Path(__file__).resolve().parent.parent.joinpath("i18n.py").read_text(encoding="utf-8")
        for banned in ("pw-record", "wl-copy", "wl-paste", "ydotool", "ydotoold",
                       "/dev/input", "kglobalshortcutsrc", "KDE shortcut is live"):
            self.assertNotIn(banned, src, f"Linux-specific string remains: {banned}")

# Both languages share these on purpose: product names, model names and the
# format-only strings that carry other text.
UNTRANSLATED = {
    "WordArc", "Video",
    "Gemini", "Model", "Google Gemini", "Claude Code", "Codex",
    "{action}: {preview}", "{name}: {preview}", "{message} ({action})",
    # Model names, the same in both languages.
    "Whisper base", "Whisper small", "Whisper large-v3-turbo",
    # Compute device names, the same in both languages.
    "Nvidia GPU", "CPU",
}

SOURCE_FILES = ("settings_ui.py", "screenshot_capture.py", "screenshot_editor.py",
                "wordarc.py", "meeting.py", "worker.py",
                "audio.py", "filetranscribe.py", "paste.py", "api.py",
                "localspeech.py", "engine_scan_ui.py",
                "audio_recorder.py", "screen_recorder.py", "window_targets.py")

# Helpers that run their string arguments through t() themselves, so the
# literal at the call site IS the translation key: {name: argument indexes}
WRAPPING_HELPERS = {
    "_section_card": (0, 1),
    "_label_row": (0,),
    "_wrap_page": (1,),
    "_prompt_gemini_key": (0,),
    "_key_dialog": (0,),
    "_card": (0,),
}


def _root():
    return pathlib.Path(__file__).resolve().parent.parent


def _call_name(node):
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return ""


def _visible_literals(path):
    """(line, text) for every literal that reaches t() somewhere."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _call_name(node)
        if name == "t":
            indexes = (0,)
        elif name in WRAPPING_HELPERS:
            indexes = WRAPPING_HELPERS[name]
        else:
            continue
        for index in indexes:
            if len(node.args) > index:
                arg = node.args[index]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    found.append((node.lineno, arg.value))
    return found


class TestRuntimeLabels(unittest.TestCase):
    """Labels built from constants at runtime that the literal scan misses."""

    def test_screenshot_overlay_labels_have_turkish_entries(self):
        import screenshot_capture
        missing = [label for label
                   in screenshot_capture.RegionOverlay.TOOL_LABELS.values()
                   if label not in i18n.TR]
        self.assertFalse(missing, f"no TR entry: {missing}")

    def test_shortcut_field_strings_have_turkish_entries(self):
        for label in ("Press shortcut keys…", "Press the keys now…",
                      "Press Save to apply.",
                      "Windows reserves this combination: {shortcut}",
                      "This key combination cannot be assigned."):
            self.assertIn(label, i18n.TR, f"no TR entry: {label!r}")


class TestTranslationCoverage(unittest.TestCase):
    def test_every_visible_literal_has_a_turkish_entry(self):
        missing = []
        for name in SOURCE_FILES:
            for line, text in _visible_literals(_root() / name):
                if text in UNTRANSLATED or text in i18n.TR:
                    continue
                missing.append(f"{name}:{line}: {text!r}")
        self.assertFalse(missing, "no TR entry:\n" + "\n".join(missing))

    def test_no_plain_literal_reaches_a_message_box(self):
        plain = []
        for name in SOURCE_FILES:
            tree = ast.parse((_root() / name).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                if _call_name(node) not in ("warn_box", "info_box", "confirm_box"):
                    continue
                for index in (1, 2):
                    if len(node.args) > index:
                        arg = node.args[index]
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                            plain.append(f"{name}:{node.lineno}: {arg.value!r}")
        self.assertFalse(plain, "box text that does not go through t():\n" + "\n".join(plain))

    def test_turkish_table_has_no_untranslated_duplicates(self):
        leftovers = [key for key, value in i18n.TR.items()
                     if key == value and key not in UNTRANSLATED]
        self.assertFalse(leftovers, f"untranslated TR entry: {leftovers}")

    def test_tab_titles_and_descriptions_are_translated(self):
        """TOOL_PAGES is the one place a literal reaches t() unseen."""
        import settings_ui
        pages = settings_ui.SettingsWindow.TOOL_PAGES
        self.assertEqual(len(pages), 8)
        for _page_id, title, description in pages:
            self.assertIn(title, i18n.TR, title)
            self.assertIn(description, i18n.TR, description)
        for group_title in settings_ui.SettingsWindow.NAV_GROUPS.values():
            self.assertIn(group_title, i18n.TR, group_title)

    def test_settings_section_titles_and_book_panels_are_translated(self):
        """Section rails and book panels pass plain ids/titles around; the
        runtime table is the only place their words meet t()."""
        import settings_ui
        self.assertEqual(len(settings_ui.SettingsWindow.SETTINGS_SECTIONS), 5)
        for _section_id, title in settings_ui.SettingsWindow.SETTINGS_SECTIONS:
            self.assertIn(title, i18n.TR, title)
        for title in ("Model", "Download"):
            self.assertIn(title, i18n.TR, title)

    def test_combo_label_lists_are_translated(self):
        import settings_ui
        # UI_LANGUAGES labels are each language's own name (Türkçe, Deutsch…);
        # they are not translated, matching the contract of the language
        # picker in HeraAi.
        own_names = {label for label, _code in settings_ui.UI_LANGUAGES}
        self.assertEqual(len(own_names), 13)
        for label, _value in (settings_ui.LANGUAGES
                              + settings_ui.REASONING_LEVELS):
            self.assertIn(label, i18n.TR)
        for corner in settings_ui.CORNERS:
            self.assertIn(corner, i18n.TR)
        # The settings language list must match the shared 13-language contract
        # exactly.
        self.assertEqual([code for _label, code in settings_ui.UI_LANGUAGES],
                         [code for code, _label in i18n.LANGUAGES])


class TestAllLanguagesParity(unittest.TestCase):
    """The 13-language job: every TR key must exist in the other 11 languages
    too, otherwise that text silently falls back to English in the UI."""

    def test_every_turkish_key_exists_in_all_languages(self):
        missing = []
        for code, table in i18n.TABLES.items():
            if code == "tr":
                continue
            for key in i18n.TR:
                if key not in table:
                    missing.append(f"{code}: {key!r}")
        self.assertFalse(
            missing,
            f"{len(missing)} translations missing (first 10):\n" + "\n".join(missing[:10]))


if __name__ == "__main__":
    unittest.main()
