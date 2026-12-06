"""English README screenshots for WordArc (1950x1400, light/dark).

Fresh-profile captures: a temp config dir, synthetic neutral targets, no real
microphones, and an empty credential store. Nothing personal ever reaches the
images.
"""
from contextlib import ExitStack
import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.pop("QT_QPA_PLATFORM", None)

import config as cfg  # noqa: E402
import localspeech  # noqa: E402
import settings_ui  # noqa: E402
import window_targets  # noqa: E402
from PyQt6.QtCore import QEvent, QRect, Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "docs" / "screenshots"

SHOTS = [
    # (file, page id, settings section, theme)
    ("01-dictation.png", "dictation", None, "light"),
    ("02-meeting.png", "meeting", None, "light"),
    ("03-audio-file.png", "audio_file", None, "light"),
    ("04-speak.png", "speak", None, "light"),
    ("05-screenshot.png", "screenshot", None, "light"),
    ("06-settings.png", "settings", "audio_models", "light"),
    ("07-dictation-dark.png", "dictation", None, "dark"),
    ("08-meeting-dark.png", "meeting", None, "dark"),
    ("09-api-keys.png", "settings", "api_keys", "dark"),
    ("10-audio-recording.png", "audio_record", None, "light"),
    ("11-screen-recording.png", "screen_record", None, "light"),
    ("12-screen-recording-dark.png", "screen_record", None, "dark"),
]


def shoot(which=None):
    app = QApplication.instance() or QApplication([])
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    sample_monitors = [
        window_targets.MonitorTarget(
            0, "DISPLAY1", 0, 0, 2560, 1440, 1.0, True, QRect(0, 0, 2560, 1440),
        ),
        window_targets.MonitorTarget(
            1, "DISPLAY2", 2560, 0, 1920, 1080, 1.0, False, QRect(2560, 0, 1920, 1080),
        ),
    ]
    sample_windows = [
        window_targets.WindowTarget(
            101, "Notes - Notepad", "notepad.exe", QRect(80, 80, 1100, 760), False,
        ),
        window_targets.WindowTarget(
            102, "WordArc Docs - Chrome", "chrome.exe", QRect(160, 120, 1280, 820), True,
        ),
    ]
    sample_tabs = [
        window_targets.TabTarget(
            102, "Chrome", "WordArc Documentation", True, QRect(160, 200, 1280, 740),
        ),
        window_targets.TabTarget(
            102, "Chrome", "Release Notes", False, QRect(160, 200, 1280, 740),
        ),
    ]
    patchers = [
        mock.patch.object(cfg, "CONFIG_DIR", root / "cfg"),
        mock.patch.object(cfg, "CONFIG_FILE", root / "cfg" / "config.json"),
        mock.patch.object(cfg, "DATA_DIR", root / "data"),
        mock.patch.object(cfg, "MEETINGS_FILE", root / "data" / "meetings.jsonl"),
        mock.patch.object(cfg, "MEETINGS_DIR", root / "data" / "meetings"),
        mock.patch.object(cfg, "HISTORY_FILE", root / "data" / "history.jsonl"),
        mock.patch.object(cfg, "RECORDINGS_DIR", root / "data" / "recordings"),
        mock.patch.object(cfg, "AUDIO_RECORDINGS_DIR", root / "data" / "audio_recordings"),
        mock.patch.object(cfg, "SCREEN_RECORDINGS_DIR", root / "data" / "screen_recordings"),
        mock.patch.object(cfg, "LOG_DIR", root / "data" / "logs"),
        mock.patch.object(cfg.credential_store, "read", return_value=""),
        mock.patch.object(cfg.credential_store, "read_all", return_value=[]),
        mock.patch.object(settings_ui.audio, "list_sources", return_value=[]),
        mock.patch.object(settings_ui.audio, "refresh_devices"),
        mock.patch.object(settings_ui.audio, "list_monitors", return_value=[]),
        mock.patch.object(settings_ui.startup, "is_enabled", return_value=True),
        mock.patch.object(settings_ui.startup, "set_enabled"),
        mock.patch.object(localspeech.vulkan_speech, "available", return_value=False),
        mock.patch.object(settings_ui.window_targets, "list_monitors", return_value=sample_monitors),
        mock.patch.object(settings_ui.window_targets, "list_windows", return_value=sample_windows),
        mock.patch.object(settings_ui.window_targets, "list_browser_tabs", return_value=sample_tabs),
    ]
    with ExitStack() as stack:
        for patcher in patchers:
            stack.enter_context(patcher)
        conf = cfg.Config()
        conf["ui_language"] = "en"
        import i18n
        import theme
        i18n.set_language("en")
        for name, page, section, theme_name in SHOTS:
            if which and name != which:
                continue
            conf["theme_mode"] = theme_name
            theme.ThemeManager.apply(theme_name, app)
            window = settings_ui.SettingsWindow(conf, "wordarc toggle")
            window.resize(1950, 1400)
            window.navigate_to(page, section)
            window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            window.show()
            for _ in range(4):
                app.processEvents()
            window.grab().save(str(OUT / name))
            print(f"wrote {name}", flush=True)
            window.close()
            window.deleteLater()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()


if __name__ == "__main__":
    shoot(sys.argv[1] if len(sys.argv) > 1 else None)
