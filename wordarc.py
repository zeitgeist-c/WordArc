#!/usr/bin/env python3
"""WordArc: press Ctrl+Space, talk, press again to transcribe, clean up and paste.

Usage:
  wordarc.py             open Settings and keep the tray service running
  wordarc.py background  run in the background (Windows startup)
  wordarc.py toggle      start / stop recording
  wordarc.py cancel      discard the current recording
  wordarc.py meeting     start / end a meeting recording
  wordarc.py meeting-cancel  discard the meeting being recorded
  wordarc.py settings    open the settings window
  wordarc.py restart     reload the running instance
  wordarc.py quit        shut the application down
"""

import ctypes
import getpass
import hashlib
import logging
import os
import subprocess
import sys
import threading
from pathlib import Path

from brand import BRAND, set_windows_app_id

__version__ = BRAND.version

# Probe native libraries in a disposable process, before importing Qt/audio or
# touching the running application's IPC, settings and startup registration.
if __name__ == "__main__" and "--speech-probe" in sys.argv:
    from engine_discovery import probe_entry
    sys.exit(probe_entry(sys.argv[sys.argv.index("--speech-probe") + 1:]))

if __name__ == "__main__" and "--installation-check" in sys.argv:
    from installation_check import run
    sys.exit(run(sys.argv[sys.argv.index("--installation-check") + 1:]))

from PyQt6.QtCore import QObject, QTimer, QElapsedTimer, Qt, QRectF, pyqtSignal  # noqa: E402
from PyQt6.QtGui import (QAction, QBrush, QColor, QFont,  # noqa: E402
                         QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                         QRadialGradient)
from PyQt6.QtNetwork import QLocalServer, QLocalSocket  # noqa: E402
from PyQt6.QtWidgets import (QApplication, QMenu, QSplashScreen,
                             QSystemTrayIcon)  # noqa: E402

import audio  # noqa: E402
import audio_duck  # noqa: E402
import audio_recorder  # noqa: E402
import config as cfg  # noqa: E402
import diagnostics  # noqa: E402
import hotkey  # noqa: E402
import media_tools  # noqa: E402
import meeting  # noqa: E402
import notes  # noqa: E402
import paste  # noqa: E402
import tts_ema  # noqa: E402
from cuda_recovery import CudaRecovery  # noqa: E402
import operation  # noqa: E402
import brand_migration  # noqa: E402
import theme  # noqa: E402
import startup  # noqa: E402
from brand import brand_asset, brand_icon  # noqa: E402
import i18n  # noqa: E402
from i18n import t  # noqa: E402
import livespeech  # noqa: E402
import screen_recorder  # noqa: E402
import screenshot_capture  # noqa: E402
import selection_bar  # noqa: E402
from meeting import MeetingPipeline  # noqa: E402
import overlay  # noqa: E402
from overlay import Overlay  # noqa: E402
from settings_ui import SettingsWindow, WindowView, install_qt_translator  # noqa: E402
import worker  # noqa: E402
from worker import Pipeline  # noqa: E402

def _portable_instance_suffix(root: Path | None) -> str:
    if root is None:
        return ""
    # Windows can expose the same directory through distinct local and SMB
    # paths. Prefer the volume and file IDs when the filesystem supplies both.
    try:
        identity = root.stat()
    except OSError:
        identity = None
    if identity and identity.st_dev and identity.st_ino:
        key = f"directory:{identity.st_dev}:{identity.st_ino}".encode("ascii")
    else:
        canonical = os.path.normcase(os.fspath(root.resolve()))
        key = b"path:" + os.fsencode(canonical)
    token = hashlib.sha256(key).hexdigest()[:32]
    return f"-portable-{token}"


_PORTABLE_INSTANCE_SUFFIX = _portable_instance_suffix(cfg.PORTABLE_ROOT)
SERVER_NAME = BRAND.ipc_name(getpass.getuser())
LEGACY_SERVER_NAME = BRAND.legacy_ipc_name(getpass.getuser())
if _PORTABLE_INSTANCE_SUFFIX:
    SERVER_NAMES = (SERVER_NAME + _PORTABLE_INSTANCE_SUFFIX,)
else:
    SERVER_NAMES = (SERVER_NAME, LEGACY_SERVER_NAME)

# Flag the replacement process carries after an in-app restart. The old
# instance is still quitting while the child boots, so the child must not
# hand a command to it (it would talk to the dying instance and exit,
# leaving nothing running) and must not replay the launch command either.
RESTART_FLAG = "--restarted"

# One-shot commands a restarted child must never replay: booting straight
# into one would make the fresh instance act on a stale request — or exit
# outright, which is what a restart looked like when it silently killed
# the app instead of reloading it.
_ONE_SHOT_COMMANDS = frozenset((
    "toggle", "cancel", "settings", "restart", "quit", "start", "stop",
    "background", "ask", "ask-reset", "ask-cancel", "meeting",
    "meeting-cancel",
))

# Post-roll after the stop keypress: the microphone stays open this long
# before the take is closed, so the final word — spoken in the same instant
# as the keypress — is fully captured instead of clipped. 400 ms covers a
# trailing syllable without the wait feeling laggy (1 s already does).
STOP_TAIL_MS = 400


def _restart_args(argv):
    """Argv for the replacement process: flags kept, commands dropped."""
    kept = [a for a in argv[1:]
            if a.startswith("-") and a != RESTART_FLAG]
    return kept + [RESTART_FLAG]

# The socket check in main() loses a race when two launches land in the same
# instant: neither finds the other's socket, and both go on to serve. A named
# mutex decides the owner instead. "Local\" keeps it to this logon session, the
# same reach the sockets have.
SINGLETON_MUTEX = f"Local\\{BRAND.slug}-single-instance{_PORTABLE_INSTANCE_SUFFIX}"
ERROR_ALREADY_EXISTS = 183
_instance_mutex = None


def _acquire_instance_mutex(name=None):
    """True when this process owns the instance; False when another one does.

    Any failure to create the mutex counts as "mine", so a mutex problem can
    never stop the app from starting.
    """
    global _instance_mutex
    if os.name != "nt":
        return True
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                          ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel32.CreateMutexW(None, 0, name or SINGLETON_MUTEX)
    except OSError:
        return True
    if not handle:
        return True
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return False
    _instance_mutex = (kernel32, handle)
    return True


def _release_instance_mutex():
    """Hand the instance over, so a restarted copy can take it."""
    global _instance_mutex
    if _instance_mutex is None:
        return
    kernel32, handle = _instance_mutex
    _instance_mutex = None
    try:
        kernel32.CloseHandle(handle)
    except OSError:
        pass
IDLE, RECORDING, BUSY = "idle", "recording", "busy"
# A meeting runs alongside dictation rather than through it: writing up an hour
# of audio takes minutes, and dictation should not be held hostage to it.
M_IDLE, M_RECORDING, M_WORKING = "idle", "recording", "working"


class _LiveOpener(QObject):
    """Open a live session off the GUI thread; report via signals."""

    opened = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, keys, mode, generation=0, model="", language="",
                 prompt="", parent=None):
        super().__init__(parent)
        self._keys = list(keys)
        self._mode = mode
        self._model = model
        self._language = language
        self._prompt = prompt
        self._generation = generation

    def run(self):
        try:
            session = livespeech.LiveSession.open_with_keys(
                self._keys, self._mode, model=self._model,
                language=self._language, prompt=self._prompt)
        except livespeech.LiveError as exc:
            self.failed.emit(str(exc))
            return
        session.generation = self._generation
        self.opened.emit(session)


class _LiveFinisher(QObject):
    """Finish a live session off the GUI thread; hand over the transcript.

    The rescue WAV travels with the finisher, not with the shared
    streamer: by the time this runs the streamer may already belong to a
    newer take. The path rides the signal so a stale result can only ever
    touch its own file.
    """

    ready = pyqtSignal(str, float, object, str, str)
    failed = pyqtSignal(str, str, str)

    def __init__(self, session, duration, rms_values, operation_id,
                 wav_path="", parent=None):
        super().__init__(parent)
        self._session = session
        self._duration = duration
        self._rms = list(rms_values)
        self._operation_id = operation_id
        # The signal is typed str: only ever carry a real path string.
        self._wav_path = wav_path if isinstance(wav_path, str) else ""

    def run(self):
        try:
            text = self._session.finish()
        except livespeech.LiveError as exc:
            self.failed.emit(str(exc), self._operation_id, self._wav_path)
            return
        self.ready.emit(text, self._duration, self._rms, self._operation_id,
                        self._wav_path)


class _UpdateWorker(QObject):
    """Ask the public release repo off the GUI thread; report via signals."""

    checked = pyqtSignal(object)        # UpdateInfo or None (already latest)
    failed = pyqtSignal(str)
    progress = pyqtSignal(int, int)     # bytes done, bytes total
    cancelled = pyqtSignal()
    installed = pyqtSignal(str, str)    # version, new exe path

    def __init__(self, current, parent=None):
        super().__init__(parent)
        self._current = current
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()

    def run(self):
        import update as update_mod
        try:
            info = update_mod.check_for_update(self._current)
        except update_mod.UpdateError as exc:
            self.failed.emit(str(exc))
            return
        except Exception:
            logging.getLogger("wordarc.update").exception("update check worker failed")
            self.failed.emit("Could not check for updates. Please try again.")
            return
        self.checked.emit(info)

    def install(self, info):
        import update as update_mod
        try:
            dest = update_mod.setup_temp_path(info.version)
            update_mod.download(info, dest, progress=self._progress,
                                cancel=self._cancel)
        except update_mod.UpdateError as exc:
            if str(exc) == "cancelled":
                logging.getLogger("wordarc.update").info(
                    "update download cancelled")
                self.cancelled.emit()
                return
            self.failed.emit(str(exc))
            return
        except Exception as exc:
            logging.getLogger("wordarc.update").exception("update download failed")
            self.failed.emit(str(exc))
            return
        self.installed.emit(info.version, str(dest))

    def _progress(self, done, total):
        # Coalesce: one emit per megabyte keeps the GUI thread free.
        if done % (1024 * 1024) < 256 * 1024 or done == total:
            self.progress.emit(done, total)


class _SetupWorker(QObject):
    ready = pyqtSignal()
    failed = pyqtSignal(str)

    def __init__(self, path, info):
        super().__init__()
        self.path, self.info = path, info

    def run(self):
        import update
        try:
            update.spawn_setup(Path(self.path), version=self.info.version, sha256=self.info.sha256)
        except Exception as exc:
            logging.getLogger("wordarc.update").exception("setup readiness failed")
            self.failed.emit(str(exc))
            return
        self.ready.emit()


class _VideoExportWorker(QObject):
    finished = pyqtSignal(str, str)  # output_path, kind ("gif" | "mp4")
    failed = pyqtSignal(str)

    def __init__(self, source_path, kind):
        super().__init__()
        self.source_path = source_path
        self.kind = kind

    def run(self):
        try:
            if self.kind == "gif":
                out = media_tools.export_gif(self.source_path)
            else:
                out = media_tools.compress_video(self.source_path)
        except Exception as exc:
            logging.getLogger("wordarc.screen_recorder").warning("video export failed: %s", exc)
            self.failed.emit(str(exc))
            return
        self.finished.emit(out, self.kind)


class WordArc:
    def __init__(self, app, conf=None):
        self.app = app
        self.conf = conf or cfg.Config()
        self.cuda_recovery = CudaRecovery(self.conf)
        self.state = IDLE
        self.dictation_operation = operation.OperationController()
        self.meeting_operation = operation.OperationController()
        self.meeting_state = M_IDLE
        self.meeting_base = ""
        self.meeting_message = ""
        self.note_operation = operation.OperationController()
        self.note_state = IDLE
        self.settings_window = None
        self._settings_view = None
        self._last_dictation = ""
        self._quitting = False

        overlay.set_meter(self.conf.get("overlay_meter") or "spectrum")
        self.overlay = Overlay(self.conf["overlay_corner"])
        self.recorder = audio.Recorder()
        self.pipeline = Pipeline(self.conf)
        self.meeting_recorder = audio.MeetingRecorder()
        self._ducker = audio_duck.AudioDucker()
        self.meetings = MeetingPipeline(self.conf)
        self.note_store = notes.NoteStore()
        self.note_recorder = audio.Recorder()
        self.note_pipeline = notes.NotePipeline(self.conf, self.note_store)
        self.note_live_streamer = audio.LiveStreamer()
        self.note_live_session = None
        self.note_live_keys = []
        self.note_live_start_slot = 0
        self._note_live_generation = 0
        self._note_live_opener = None
        self._note_live_finisher = None
        self._note_finishing_session = None
        self.note_live_timer = QTimer()
        self.note_live_timer.setInterval(200)
        self.note_live_timer.timeout.connect(self._note_live_poll)
        self.note_elapsed = QElapsedTimer()
        self.note_ticker = QTimer()
        self.note_ticker.setInterval(100)
        self.note_ticker.timeout.connect(self._note_tick)
        self.note_recorder.level.connect(self._on_note_level)
        self.note_recorder.stopped.connect(self._on_note_recorded)
        self.note_recorder.failed.connect(self._on_note_recorder_error)
        self.note_live_streamer.chunk.connect(
            self._on_note_live_chunk, Qt.ConnectionType.QueuedConnection)
        self.note_live_streamer.level.connect(
            self._on_note_level, Qt.ConnectionType.QueuedConnection)
        self.note_live_streamer.failed.connect(self._on_note_live_stream_error)
        self.note_pipeline.stage.connect(self._on_note_stage)
        self.note_pipeline.finished.connect(self._on_note_finished)
        self.note_pipeline.failed.connect(self._on_note_failed)
        self.note_pipeline.recovered.connect(self._on_note_recovered)
        self.note_pipeline.cancelled.connect(self._on_note_cancelled)
        self.evdev = hotkey.EvdevHotkey()
        self.cancel_hotkey = hotkey.EvdevHotkey()

        self.recorder.level.connect(self._on_level)
        self.recorder.stopped.connect(self._on_recorded)
        self.recorder.failed.connect(self._on_recorder_error)
        self.live_streamer = audio.LiveStreamer()
        self.live_streamer.chunk.connect(
            self._on_live_chunk, Qt.ConnectionType.QueuedConnection)
        # The meter: without this the ribbon sits flat through a whole live
        # dictation — the capture was reading levels and nobody was listening.
        self.live_streamer.level.connect(
            self._on_level, Qt.ConnectionType.QueuedConnection)
        self.live_streamer.failed.connect(self._on_live_stream_error)
        self.live_session = None
        self.live_keys = []
        self.live_start_slot = 0
        self._live_generation = 0
        self._live_stream_epoch = 0
        self._live_opener = None
        self._live_finisher = None
        self._finishing_session = None
        self.live_timer = QTimer()
        self.live_timer.setInterval(200)
        self.live_timer.timeout.connect(self._live_poll)
        self.pipeline.stage.connect(self._on_dictation_stage)
        self.pipeline.recovered.connect(self._remember_dictation)
        self.pipeline.cancelled.connect(self._on_pipeline_cancelled)
        self.pipeline.finished.connect(self._on_finished)
        self.pipeline.failed.connect(self._on_error)
        self.meeting_recorder.levels.connect(self._on_meeting_levels)
        self.meeting_recorder.stopped.connect(self._on_meeting_recorded)
        self.meeting_recorder.died.connect(self._on_meeting_died)
        self.meeting_recorder.limit_reached.connect(self.stop_meeting)
        self.meeting_recorder.failed.connect(self._on_meeting_error)
        self.meetings.progress.connect(self._on_meeting_progress)
        self.meetings.finished.connect(self._on_meeting_finished)
        self.meetings.failed.connect(self._on_meeting_failed)
        self.meetings.cancelled.connect(self._on_meeting_cancelled)
        self.tts = tts_ema.TtsWorker()
        self.tts.finished.connect(self._on_speak_finished)
        self.tts.failed.connect(self._on_speak_failed)
        self.audio_recorder = audio_recorder.AudioRecorder()
        self.audio_hud = screen_recorder.ScreenRecordHud()
        self.audio_hud.stack_after(self.overlay)
        self.audio_hud.set_corner(self.conf["overlay_corner"])
        self.audio_hud.pause_requested.connect(self._pause_audio_record)
        self.audio_hud.stop_requested.connect(self._stop_audio_record)
        self.audio_hud.cancel_requested.connect(self._cancel_audio_record)
        self.audio_recorder.levels.connect(self._on_audio_rec_levels)
        self.audio_recorder.elapsed.connect(self._on_audio_rec_elapsed)
        self.audio_recorder.paused_changed.connect(self._on_audio_rec_paused)
        self.audio_recorder.stopped.connect(self._on_audio_rec_stopped)
        self.audio_recorder.failed.connect(self._on_audio_rec_failed)
        self.screen_recorder = screen_recorder.ScreenRecorder()
        self.screen_hud = screen_recorder.ScreenRecordHud()
        self.screen_hud.stack_after(self.overlay, self.audio_hud)
        self.screen_hud.set_corner(self.conf["overlay_corner"])
        self.screen_hud.pause_requested.connect(self.screen_recorder.toggle_pause)
        self.screen_hud.stop_requested.connect(self.screen_recorder.stop)
        self.screen_hud.cancel_requested.connect(self._cancel_screen_record)
        self.screen_recorder.state_changed.connect(self._on_screen_rec_state)
        self.screen_recorder.elapsed.connect(self._on_screen_rec_elapsed)
        self.screen_recorder.paused_changed.connect(self._on_screen_rec_paused)
        self.screen_recorder.stopped.connect(self._on_screen_rec_stopped)
        self.screen_recorder.failed.connect(self._on_screen_rec_failed)
        self.evdev.triggered.connect(self._on_hotkey)
        self.evdev.failed.connect(self._on_hotkey_failed)
        self.cancel_hotkey.triggered.connect(self._on_cancel_key)

        self.elapsed = QElapsedTimer()
        self.meeting_elapsed = QElapsedTimer()
        self.last_toggle = QElapsedTimer()
        self.ticker = QTimer()
        self.ticker.setInterval(100)
        self.ticker.timeout.connect(self._tick)
        self.meeting_ticker = QTimer()
        self.meeting_ticker.setInterval(500)
        self.meeting_ticker.timeout.connect(self._meeting_tick)
        # Post-roll after the stop keypress: single-shot, armed by stop(),
        # fired by _on_stop_tail(). _stop_tail_job says which capture to
        # close: "file" (dictation recorder) or "live" (live streamer).
        # Plain QTimer: WordArc is not a QObject, so no parent.
        self._stop_tail = QTimer()
        self._stop_tail.setSingleShot(True)
        self._stop_tail.timeout.connect(self._on_stop_tail)
        self._stop_tail_job = None

        from notifications import NotificationTray
        self.tray = NotificationTray()
        self.tray.activated.connect(self._tray_clicked)
        self._update_thread = None
        self._pending_install_info = None
        self._schedule_startup_update_check()
        self.screenshot_controller = screenshot_capture.ScreenshotController(
            self.conf, self.settings_window)
        self.screenshot_controller.failed.connect(self._on_screenshot_failed)
        self.screenshot_controller.all_screens_saved.connect(
            self._on_all_screens_saved)
        self.screenshot_controller.screenshot_saved.connect(
            self._on_screenshot_saved)
        self.screenshot_controller.preferences_saved.connect(
            self._on_screenshot_preferences_saved)
        self.screenshot_controller.ocr_done.connect(self._on_screenshot_ocr)
        self.screenshot_controller.speak_done.connect(self._on_screenshot_speak)
        self.screenshot_controller.add_capture_helper(self.tray)
        self.screenshot_controller.translate_aborted.connect(self._cancel_image_translation)
        self.screenshot_controller.translate_done.connect(
            self._on_screenshot_translate)
        self.screenshot_controller.translate_started.connect(
            self._on_screenshot_translate_started)
        self.screenshot_controller.record_region_requested.connect(
            self._start_region_screen_recording)
        self.selection_controller = selection_bar.SelectionBarController(
            self.conf)
        self.selection_controller.action_cancelled.connect(self._cancel_selection_notice)
        self.selection_controller.failed.connect(self._on_selection_failed)
        self.selection_controller.speak_requested.connect(self._read_text)
        self.selection_controller.action_started.connect(
            self._on_selection_busy)
        self.selection_controller.result_ready.connect(
            self._on_selection_result)
        self._apply_settings()
        self.tray.show()
        if getattr(self.conf, "settings_write_blocked", False) is True:
            self.tray.showMessage(BRAND.name, t(
                "WordArc could not recover the settings safely. Existing files were kept."),
                QSystemTrayIcon.MessageIcon.Warning, 10000)

    # ---- tray ----------------------------------------------------------

    def _build_tray(self):
        # Keep menu and actions on self: PyQt does not take ownership when they
        # are only passed to addAction(), and garbage collection eats them.
        self.menu = QMenu()
        self.toggle_action = QAction(t("Start recording"), self.menu)
        self.toggle_action.triggered.connect(self._toggle)
        self.menu.addAction(self.toggle_action)

        self.cancel_action = QAction(t("Cancel recording"), self.menu)
        self.cancel_action.triggered.connect(self.cancel)
        self.cancel_action.setEnabled(False)
        self.menu.addAction(self.cancel_action)
        self.note_action = QAction(t("Quick note"), self.menu)
        self.note_action.triggered.connect(self._toggle_note)
        self.menu.addAction(self.note_action)
        self.menu.addSeparator()

        self.meeting_action = QAction(t("Record a meeting"), self.menu)
        self.meeting_action.triggered.connect(self._toggle_meeting)
        self.menu.addAction(self.meeting_action)

        self.meeting_cancel_action = QAction(t("Discard the meeting"), self.menu)
        self.meeting_cancel_action.triggered.connect(self.cancel_meeting)
        self.meeting_cancel_action.setEnabled(False)
        self.menu.addAction(self.meeting_cancel_action)
        self.menu.addSeparator()

        self.screenshot_action = QAction(t("Capture screenshot"), self.menu)
        self.screenshot_action.triggered.connect(self._take_screenshot)
        self.menu.addAction(self.screenshot_action)
        self.all_screens_action = QAction(t("Save all screens instantly"),
                                          self.menu)
        # Let the tray menu fade out first, or it lands in the capture.
        self.all_screens_action.triggered.connect(
            lambda: QTimer.singleShot(300, self._capture_all_screens))
        self.menu.addAction(self.all_screens_action)

        self.audio_rec_menu = self.menu.addMenu(t("Audio recording"))
        self.audio_rec_toggle_action = QAction(t("Start recording"), self.audio_rec_menu)
        self.audio_rec_toggle_action.triggered.connect(self._toggle_audio_record)
        self.audio_rec_menu.addAction(self.audio_rec_toggle_action)
        self.audio_rec_pause_action = QAction(t("Pause"), self.audio_rec_menu)
        self.audio_rec_pause_action.triggered.connect(self._pause_audio_record)
        self.audio_rec_pause_action.setEnabled(False)
        self.audio_rec_menu.addAction(self.audio_rec_pause_action)

        self.screen_rec_menu = self.menu.addMenu(t("Screen recording"))
        self.screen_rec_toggle_action = QAction(t("Start recording"), self.screen_rec_menu)
        self.screen_rec_toggle_action.triggered.connect(self._toggle_screen_record)
        self.screen_rec_menu.addAction(self.screen_rec_toggle_action)
        self.screen_rec_pause_action = QAction(t("Pause"), self.screen_rec_menu)
        self.screen_rec_pause_action.triggered.connect(self._pause_screen_record)
        self.screen_rec_pause_action.setEnabled(False)
        self.screen_rec_menu.addAction(self.screen_rec_pause_action)
        self.screen_rec_menu.addSeparator()
        for label, mode in (
            ("Single screen", "screen"),
            ("Dual screen", "dual_screen"),
            ("Custom area", "region"),
        ):
            act = QAction(t(label), self.screen_rec_menu)
            act.triggered.connect(lambda _=False, m=mode: self._tray_start_screen_mode(m))
            self.screen_rec_menu.addAction(act)

        self.speak_stop_action = QAction(t("Stop reading"), self.menu)
        self.speak_stop_action.triggered.connect(self._stop_speaking)
        self.speak_stop_action.setEnabled(False)
        self.menu.addAction(self.speak_stop_action)
        self.menu.addSeparator()

        self.settings_action = QAction(t("Settings…"), self.menu)
        self.settings_action.triggered.connect(self.open_settings)
        self.menu.addAction(self.settings_action)

        self.restart_action = QAction(t("Restart"), self.menu)
        self.restart_action.triggered.connect(self.restart)
        self.menu.addAction(self.restart_action)
        self.menu.addSeparator()

        self.quit_action = QAction(t("Quit"), self.menu)
        self.quit_action.triggered.connect(self.app.quit)
        self.menu.addAction(self.quit_action)

        self.tray.setContextMenu(self.menu)
        self.tray.setToolTip(t("WordArc: ready"))
        self.menu.aboutToShow.connect(self._refresh_stop_action)
        self._set_icon("audio-input-microphone")

    def _refresh_stop_action(self):
        # Reading can run with the window hidden (screenshot toolbar), so
        # the tray carries its own stop switch, live only while speaking.
        self.speak_stop_action.setEnabled(self.tts.busy)

    def _tray_clicked(self, reason):
        # A left click opens the window; recording starts from the hotkey or
        # the right-click menu. Booting a take on a stray click surprised the
        # user more often than it helped.
        if reason != QSystemTrayIcon.ActivationReason.Trigger:
            return
        self.open_settings()

    def _set_icon(self, name):
        import trayicon
        self.tray.setIcon(trayicon.icon(name if name else "audio-input-microphone"))

    # ---- state ----------------------------------------------------------

    @property
    def recording(self):
        return self.state == RECORDING

    def _set_state(self, state):
        self.state = state
        self._sync_workspace()
        self._refresh_cancel_hotkey()
        self._refresh_tray()

    def _refresh_cancel_hotkey(self):
        # Escape must only be global while something is recording. Keeping it
        # registered while idle would swallow Escape in every other program.
        if (self.state == RECORDING or self.meeting_state == M_RECORDING
                or getattr(self, "note_state", IDLE) == RECORDING):
            self.cancel_hotkey.start({"cancel": "Escape"})
        else:
            self.cancel_hotkey.stop()

    def _on_cancel_key(self, _name):
        if self.recording:
            self.cancel()
        elif getattr(self, "note_state", IDLE) == RECORDING:
            self.cancel_note()
        elif self.meeting_state == M_RECORDING:
            self.cancel_meeting()

    def _set_meeting_state(self, state):
        self.meeting_state = state
        if state != M_WORKING:
            self.meeting_message = ""
        self._sync_workspace()
        self._refresh_cancel_hotkey()
        self._refresh_tray()

    def _refresh_tray(self):
        labels = {
            IDLE: ("Start recording", "audio-input-microphone", "WordArc: ready"),
            RECORDING: ("Stop and transcribe", "media-record", "WordArc: recording"),
            BUSY: ("Working…", "view-refresh", "WordArc: working"),
        }
        label, icon, tip = labels[self.state]
        self.toggle_action.setText(t(label))
        self.toggle_action.setEnabled(self.state != BUSY)
        self.cancel_action.setEnabled(self.recording)

        meeting_labels = {
            M_IDLE: "Record a meeting",
            M_RECORDING: "End the meeting and write it up",
            M_WORKING: "Writing the meeting up…",
        }
        self.meeting_action.setText(t(meeting_labels[self.meeting_state]))
        self.meeting_action.setEnabled(self.meeting_state != M_WORKING)
        self.meeting_cancel_action.setEnabled(self.meeting_state == M_RECORDING)
        if getattr(self, "note_action", None) is not None:
            note_labels = {
                IDLE: "Quick note",
                RECORDING: "Stop and save note",
                BUSY: "Saving note…",
            }
            note_state = getattr(self, "note_state", IDLE)
            self.note_action.setText(t(note_labels.get(note_state, "Quick note")))
            self.note_action.setEnabled(note_state != BUSY)
        if getattr(self, "audio_rec_toggle_action", None) is not None:
            ar = getattr(self, "audio_recorder", None)
            ar_active = bool(ar is not None and ar.active)
            ar_paused = bool(ar is not None and ar.paused)
            self.audio_rec_toggle_action.setText(
                t("Stop recording") if ar_active else t("Start recording"))
            self.audio_rec_pause_action.setEnabled(ar_active)
            self.audio_rec_pause_action.setText(t("Resume") if ar_paused else t("Pause"))
        if getattr(self, "screen_rec_toggle_action", None) is not None:
            sr = getattr(self, "screen_recorder", None)
            sr_active = bool(sr is not None and sr.active)
            sr_paused = bool(sr is not None and sr.paused)
            self.screen_rec_toggle_action.setText(
                t("Stop recording") if sr_active else t("Start recording"))
            self.screen_rec_pause_action.setEnabled(sr_active)
            self.screen_rec_pause_action.setText(t("Resume") if sr_paused else t("Pause"))

        # A meeting speaks last: it runs for an hour and then works for minutes,
        # so it would otherwise own the icon for most of the day.
        if self.state == IDLE and self.meeting_state != M_IDLE:
            if self.meeting_state == M_RECORDING:
                icon, tip = "media-record", t("WordArc: in a meeting")
            else:
                icon = "view-refresh"
                tip = self.meeting_message or t("WordArc: writing the meeting up")
            self._set_icon(icon)
            self.tray.setToolTip(tip)
            return
        self._set_icon(icon)
        self.tray.setToolTip(t(tip))

    # ---- actions ---------------------------------------------------------

    def toggle(self):
        """A toggle from outside this process: the KDE shortcut, or the CLI."""
        self._external("toggle", self._toggle)

    def toggle_meeting(self):
        self._external("meeting", self._toggle_meeting)

    def _external(self, name, handler):
        # RegisterHotKey is the single shortcut path on Windows and never echoes.
        handler()

    def _on_hotkey(self, name):
        handlers = {
            "meeting": self._toggle_meeting,
            "note": self._toggle_note,
            "screenshot": self._take_screenshot,
            "all_screens": self._capture_all_screens,
            "audio_record": self._toggle_audio_record,
            "screen_record": self._toggle_screen_record,
            "speak": self._speak_selection,
            "speak_stop": self._stop_speaking,
        }
        handlers.get(name, self._toggle)()

    def _on_hotkey_failed(self, message):
        # A hotkey that cannot register must not disturb dictation state;
        # it only names the action so the toast points at the right box.
        labels = {"toggle": t("Dictation"), "meeting": t("Meeting"),
                  "note": t("Quick note"),
                  "screenshot": t("Screenshot"),
                  "all_screens": t("Save all screens instantly"),
                  "audio_record": t("Audio recording"),
                  "screen_record": t("Screen recording"),
                  "speak": t("Read aloud"), "speak_stop": t("Stop")}
        for name, shortcut in (
                ("toggle", self.conf.get("shortcut", "")),
                ("meeting", self.conf.get("meeting_shortcut", "")),
                ("note", self.conf.get("note_shortcut", "")),
                ("screenshot", self.conf.get("screenshot_shortcut", "")),
                ("all_screens", self.conf.get("all_screens_shortcut", "")),
                ("audio_record", self.conf.get("audio_record_shortcut", "")),
                ("screen_record", self.conf.get("screen_record_shortcut", "")),
                ("speak", self.conf.get("tts_shortcut", "")),
                ("speak_stop", self.conf.get("tts_stop_shortcut", ""))):
            if shortcut and message.endswith(shortcut):
                message = t("{message} ({action})", message=message,
                            action=labels[name])
                break
        logging.getLogger("wordarc.hotkey").warning("hotkey failed: %s",
                                                    message)
        if self.tray.isVisible():
            self.tray.showMessage(BRAND.name, message,
                                  QSystemTrayIcon.MessageIcon.Warning, 5000)

    def _take_screenshot(self, *_):
        self.screenshot_controller.start("region", self.settings_window)

    def _capture_all_screens(self, *_):
        self.screenshot_controller.capture_all_now()

    def _on_all_screens_saved(self, path):
        logging.getLogger("wordarc.screenshot").info(
            "all screens saved: %s", path)
        shot = Path(path).absolute()
        msg = t("All screens saved and copied: {name}", name=shot.name)
        meta = media_tools.file_meta_line(shot, dimensions=media_tools.image_dimensions(shot))
        if meta:
            msg = f"{msg}\n{meta}"
        self._refresh_screenshots_ui()
        self._notify_saved_file(
            t("Screenshot"),
            msg,
            shot,
            on_deleted=self._refresh_screenshots_ui,
        )

    def _on_screenshot_saved(self, path):
        logging.getLogger("wordarc.screenshot").info(
            "screenshot saved: %s", path)
        shot = Path(path).absolute()
        msg = t("Screenshot saved: {name}", name=shot.name)
        meta = media_tools.file_meta_line(shot, dimensions=media_tools.image_dimensions(shot))
        if meta:
            msg = f"{msg}\n{meta}"
        self._refresh_screenshots_ui()
        self._notify_saved_file(
            t("Screenshot"),
            msg,
            shot,
            on_deleted=self._refresh_screenshots_ui,
        )

    def _stop_speaking(self, *_):
        self.tts.stop()

    def _speak_selection(self, *_):
        """Global hotkey: copy the focused selection, read it aloud."""
        if self.tts.busy:
            return
        thread = threading.Thread(target=self._grab_and_speak, daemon=True)
        thread.start()

    def _grab_and_speak(self):
        import time
        with worker._paste_lock:
            try:
                stash = paste.read_clipboard()
            except Exception:  # noqa: BLE001 - clipboard may be locked
                stash = None
            try:
                paste.press("ctrl+c")
            except Exception:  # noqa: BLE001 - nothing focused to copy from
                QTimer.singleShot(0, self, self._tts_nothing_selected)
                return
            time.sleep(0.4)
            try:
                raw = paste.read_clipboard()
            except Exception:  # noqa: BLE001 - clipboard may be locked
                raw = None
            finally:
                if stash:
                    try:
                        paste.copy(stash.decode("utf-8", "ignore"))
                    except Exception:  # noqa: BLE001 - best effort restore
                        pass
        text = (raw.decode("utf-8", "ignore").strip()
                if isinstance(raw, bytes) else "")
        if not text or (stash is not None and raw == stash):
            QTimer.singleShot(0, self, self._tts_nothing_selected)
            return
        speed = self.conf.get("tts_speed", 0.9)
        try:
            speed = float(speed)
        except (TypeError, ValueError):
            speed = 0.9
        QTimer.singleShot(
            0, self, lambda: self.tts.speak(text, speed))

    def _tts_nothing_selected(self):
        if self.tray.isVisible():
            self.tray.showMessage(t("Read aloud"), t("Could not read the selection."),
                                  QSystemTrayIcon.MessageIcon.Warning, 4000)

    def _on_speak_finished(self, path, seconds):
        if path:
            audio_file = Path(path).absolute()
            msg = t("Reading finished: {name}", name=audio_file.name)
            meta = media_tools.file_meta_line(audio_file, duration=seconds)
            if meta:
                msg = f"{msg}\n{meta}"
            self._notify_saved_file(
                t("Read aloud"),
                msg,
                audio_file,
            )

    def _on_speak_failed(self, message):
        if message == t("Reading stopped."):
            return
        logging.getLogger("wordarc.tts").warning("speak failed: %s", message)
        if self.tray.isVisible():
            self.tray.showMessage(t("Read aloud"),
                                  t("Failed: {error}", error=message),
                                  QSystemTrayIcon.MessageIcon.Warning, 5000)

    def _on_screenshot_failed(self, message):
        logging.getLogger("wordarc.screenshot").warning("capture failed: %s", message)
        if self.tray.isVisible():
            self.tray.showMessage(t("Screenshot"), message,
                                  QSystemTrayIcon.MessageIcon.Warning, 5000)

    def _cancel_selection_notice(self):
        self.tray.cancel("selection")

    def _cancel_image_translation(self):
        self.tray.cancel("image")

    def _on_selection_failed(self, message):
        self._cancel_selection_notice()
        logging.getLogger("wordarc.selection").warning("selection failed: %s",
                                                       message)
        if self.tray.isVisible():
            self.tray.showMessage(BRAND.name, message,
                                  QSystemTrayIcon.MessageIcon.Warning, 5000)

    def _on_selection_result(self, kind, text):
        titles = {"translate": t("Translation"), "explain": t("Explain"),
                  "summarize": t("Summarize")}
        self._result_notice("selection", titles.get(kind, t("Translation")),
                            text)

    def _on_selection_busy(self, kind):
        # Every action shares the translation card: same corner, same shape,
        # same Close/Copy actions. Only the heading names the action.
        busy = {"translate": (t("Translation"), t("Translating…")),
                "explain": (t("Explain"), t("Explain") + "…"),
                "summarize": (t("Summarize"), t("Summarize") + "…")}
        title, message = busy.get(kind, busy["translate"])
        self.tray.notify(title, message, key="selection", pending=True)

    def _on_screenshot_translate_started(self):
        self.tray.notify(t("Translation"), t("Translating…"), key="image", pending=True)

    def _translation_result(self, key, text):
        self._result_notice(key, t("Translation"), text)

    def _result_notice(self, key, title, text):
        if not text or not text.strip():
            self.tray.notify(title, t("No readable text found in the capture.")
                             if key == "image" else t("Could not read the selection."),
                             key=key, timeout=5000, warning=True)
            return
        self.tray.notify(title, text, key=key, timeout=12000, actions=[
            (t("Close"), lambda: None),
            (t("Copy"), lambda: QApplication.clipboard().setText(text)),
        ])

    def _on_screenshot_ocr(self, text):
        # Queued in from the OCR worker thread; safe on the GUI thread.
        if not text:
            self._on_screenshot_failed(t("No readable text found in the capture."))
            return
        QApplication.clipboard().setText(text)
        if self.tray.isVisible():
            self.tray.showMessage(t("Screenshot"), t("Text extracted — copied to the clipboard."),
                                  QSystemTrayIcon.MessageIcon.Information, 4000)

    def _on_screenshot_speak(self, text):
        # Queued in from the OCR worker thread; safe on the GUI thread.
        if not text:
            self._on_screenshot_failed(t("No readable text found in the capture."))
            return
        QApplication.clipboard().setText(text)
        self._read_text(text, capture=True)

    def _read_text(self, text, *, capture=False):
        if self.tts.busy:
            if self.tray.isVisible():
                self.tray.showMessage(t("Read aloud"), t("Already reading…"),
                                      QSystemTrayIcon.MessageIcon.Warning, 4000)
            return
        try:
            speed = float(self.conf.get("tts_speed", 0.9))
        except (TypeError, ValueError):
            speed = 0.9
        if capture and self.tray.isVisible():
            self.tray.showMessage(t("Read aloud"), t("Reading the capture…"),
                                  QSystemTrayIcon.MessageIcon.Information, 4000)
        self.tts.speak(text, speed)

    def _on_screenshot_translate(self, text):
        self._translation_result("image", text)

    def _on_screenshot_preferences_saved(self, directory, image_format):
        window = self.settings_window
        if window is not None:
            window.screenshot_directory.setText(directory)
            window._select_data(window.screenshot_format, image_format)

    def _toggle(self):
        # Two /dev/input nodes can carry the same keyboard, and a menu click can
        # land on top of a key press; swallow the immediate repeat.
        if self._repeated():
            return
        if self.state == RECORDING:
            self.stop()
        elif self.state == IDLE:
            self.start()
        # a request during its own BUSY is ignored; nothing queues up

    def _repeated(self):
        if self.last_toggle.isValid() and self.last_toggle.elapsed() < 400:
            return True
        self.last_toggle.restart()
        return False

    def start(self):
        if getattr(self, "_update_handoff_active", False):
            return
        if self.state != IDLE or getattr(self, "note_state", IDLE) == RECORDING:
            return
        self.dictation_operation.begin()
        if self._live_engine():
            self._start_live()
            return
        self.overlay.show_busy(t("Preparing…"))
        if not self._begin_recording():
            if self.dictation_operation.state == operation.State.RECORDING:
                self.dictation_operation.transition(operation.State.FAILED)
                self.dictation_operation.transition(operation.State.IDLE)
            return
        self.elapsed.restart()
        self.ticker.start()
        self.overlay.show_recording()
        self._duck_start()
        self._set_state(RECORDING)

    def _live_engine(self):
        """Whether dictation streams through Gemini Live right now."""
        try:
            return self.conf.get("transcribe_engine", "cloud") == "live"
        except Exception:
            return False

    def _start_live(self):
        """Open the live session off the GUI thread, then stream the mic.

        The ribbon says "preparing" until the session is accepted AND the
        microphone is really capturing: the counter must not run while the
        connection is still being set up.
        """
        self._live_generation += 1
        self.overlay.show_busy(t("Preparing…"))
        keys = self.conf.gemini_keys()
        start = self.conf.claim_api_slot(len(keys))
        ordered = keys[start:] + keys[:start] if keys else []
        self.live_keys = list(keys)
        self.live_start_slot = start
        mode = self.conf.get("live_transcription_mode", "smart") or "smart"
        live_model = self.conf.get("live_stt_model", "") or ""
        language = self.conf.get("language", "") or ""
        prompt = self.conf.get("transcribe_prompt", "") or ""
        self._live_opener = _LiveOpener(ordered, mode,
                                        generation=self._live_generation,
                                        model=live_model,
                                        language=language,
                                        prompt=prompt)
        self._live_opener.opened.connect(self._on_live_opened)
        gen = self._live_generation
        self._live_opener.failed.connect(
            lambda message: self._on_live_open_failed(message, gen))
        self._set_state(RECORDING)
        threading.Thread(target=self._live_opener.run, daemon=True).start()

    def _on_live_opened(self, session):
        if self.state != RECORDING:
            session.cancel()
            return
        if getattr(session, "generation", None) != self._live_generation:
            # A late session from a previous start: never let it take over
            # the new recording.
            session.cancel()
            return
        self.live_session = session
        epoch = self.live_streamer.start(self.conf["mic_target"],
                                         self.conf["max_seconds"])
        if not self.live_streamer.active:
            return  # start() has already said what went wrong
        self._live_stream_epoch = epoch
        self._duck_start()
        self.elapsed.restart()
        self.ticker.start()
        self.overlay.show_recording()
        self.live_timer.start(200)

    def _on_live_open_failed(self, message, generation=None):
        if (generation is not None
                and generation != self._live_generation):
            # A stale opener failing after a new start: not this recording.
            return
        self._live_opener = None
        self.ticker.stop()
        self._on_error(message, self.dictation_operation.operation_id)

    def _on_live_chunk(self, pcm):
        session = self.live_session
        if session is not None:
            session.push(pcm)

    def _rescue_note(self, path):
        """Second message line pointing at kept audio, or '' when nothing."""
        if not path:
            return ""
        return t("Audio kept: {path}. Reprocess it from {tab}.",
                 path=path, tab=t("Audio file"))

    def _remember_dictation(self, path, operation_id):
        if self.dictation_operation.accepts(operation_id):
            self._recovered_take = (operation_id, path)
        elif path and Path(path).is_file():
            self._notify_dictation(t("Cancelled."), path)

    def _take_recovery(self, operation_id):
        saved_id, path = getattr(self, "_recovered_take", (None, None))
        if operation_id == saved_id:
            self._recovered_take = (None, None)
            return path

    def _notify_dictation(self, message, path):
        folder = Path(path).absolute().parent
        note = self._rescue_note(path)
        if note not in message:
            message = f"{message}\n{note}"

        def transcribe():
            self.open_settings()
            return self.settings_window.transcribe_recovered(path)

        self.tray.notify(t("Dictation"), message, warning=True, timeout=30000,
                         actions=[(t("Open the folder"),
                                   lambda: self._open_recording_path(folder)),
                                  (t("Transcribe recording"), transcribe)])

    def _interrupt_capture(self, capture, tag, *, cancelled=False):
        return self._keep_interrupted(capture.cancel(), tag, cancelled=cancelled)

    def _keep_interrupted(self, path, tag, *, cancelled=False):
        if not isinstance(path, (str, Path)) or not path or not Path(path).is_file():
            return None
        kept = cfg.rescue_recording(path, tag) or path
        if cancelled:
            self._notify_dictation(t("Cancelled."), kept)
        return kept

    def _on_pipeline_cancelled(self, operation_id):
        self._on_error(t("Cancelled."), operation_id)

    def _on_live_stream_error(self, message):
        rescued = self._interrupt_capture(self.live_streamer, "live")
        session, self.live_session = self.live_session, None
        if session is not None:
            session.cancel()
        self.live_timer.stop()
        self.ticker.stop()
        self._on_error(message, self.dictation_operation.operation_id, rescued)

    def _live_poll(self):
        session = self.live_session
        if session is None or self.state != RECORDING:
            return
        if session.error:
            # The server killed the session mid-recording (or the socket
            # died): stop now instead of capturing into a dead session
            # until the length limit. stop() finishes through the normal
            # failure path, which rescues the audio captured so far.
            self.stop()
            return
        self.overlay.show_live_text(session.preview())
        if session.limit_hit.is_set():
            self.stop()

    def _duck_start(self):
        """Lower background audio for dictation; never raises or blocks it.

        Only the dictation paths below call this. While a meeting records,
        ducking stays off: the meeting captures system audio and must hear
        it at full level.
        """
        ducker = getattr(self, "_ducker", None)
        if ducker is None:
            return
        if getattr(self, "meeting_state", M_IDLE) == M_RECORDING:
            return
        try:
            enabled = self.conf.get("duck_background_audio", True)
        except Exception:  # noqa: BLE001 - a config hiccup must not block dictation
            enabled = True
        if not enabled:
            return
        try:
            reduction = self.conf.get("duck_reduction_percent",
                                      audio_duck.DEFAULT_REDUCTION)
        except Exception:  # noqa: BLE001 - same as above
            reduction = audio_duck.DEFAULT_REDUCTION
        ducker.start(reduction)

    def _duck_stop(self):
        """Bring background audio back; never raises."""
        ducker = getattr(self, "_ducker", None)
        if ducker is None:
            return
        try:
            ducker.stop()
        except Exception:  # noqa: BLE001 - the ducker itself never raises
            pass

    def _begin_recording(self):
        self.recorder.start(self.conf["mic_target"], self.conf["max_seconds"])
        return self.recorder.active

    def stop(self):
        if self.state != RECORDING:
            return
        if self._live_engine():
            self._stop_live()
            return
        self._duck_stop()
        self.ticker.stop()
        self.dictation_operation.transition(operation.State.PROCESSING)
        self._set_state(BUSY)
        self.overlay.show_busy(t("Transcribing…"))
        # The last word is often spoken together with the keypress: keep the
        # microphone open for a short post-roll instead of cutting the take
        # at this instant. _on_stop_tail() closes it.
        self._arm_stop_tail("file")

    def _arm_stop_tail(self, job):
        """(Re)arm the post-roll timer; the previous take never overlaps.

        The timer is created lazily: bare test harnesses build the
        controller without __init__, and they get a working tail too.
        """
        timer = getattr(self, "_stop_tail", None)
        if timer is None:
            timer = QTimer()
            timer.setSingleShot(True)
            timer.timeout.connect(self._on_stop_tail)
            self._stop_tail = timer
        self._stop_tail_job = job
        timer.start(STOP_TAIL_MS)

    def _disarm_stop_tail(self):
        timer = getattr(self, "_stop_tail", None)
        if timer is not None:
            timer.stop()
        self._stop_tail_job = None

    def _on_stop_tail(self):
        """Close the capture after the post-roll. The state guard drops a
        tail whose take was cancelled or failed meanwhile."""
        job, self._stop_tail_job = self._stop_tail_job, None
        if self.state != BUSY or job is None:
            return
        if job == "live":
            self._finish_live_stop()
        else:
            self.recorder.stop()

    def _live_slot(self, session):
        """Absolute rotation slot the live session spoke with."""
        total = len(self.live_keys)
        if total <= 0:
            return 0, 0
        index = getattr(session, "key_index", 0) or 0
        return (self.live_start_slot + index) % total, total

    def _stop_live(self):
        self._duck_stop()
        self.ticker.stop()
        self.live_timer.stop()
        self.dictation_operation.transition(operation.State.PROCESSING)
        self._set_state(BUSY)
        self._live_generation += 1
        self.overlay.show_busy(t("Finishing live transcription…"))
        # Same post-roll as a file take: the microphone keeps capturing the
        # final word while the session winds down.
        self._arm_stop_tail("live")

    def _finish_live_stop(self):
        session, self.live_session = self.live_session, None
        self._live_opener = None
        operation_id = self.dictation_operation.operation_id
        if session is None:
            # Still connecting, or nothing captured: a late opener lands in
            # _on_live_opened, sees no RECORDING and cancels the session.
            self.dictation_operation.transition(operation.State.CANCELLED)
            self.dictation_operation.transition(operation.State.IDLE)
            self.overlay.dismiss()
            self._set_state(IDLE)
            return
        result = self.live_streamer.stop()
        # The WAV belongs to this take, not to the shared streamer: snapshot
        # it here so a newer recording can never be touched through it, and
        # hand it to the finisher — the path rides the signal.
        wav_path = self.live_streamer.wav_path or ""
        self.live_streamer.wav_path = ""
        if result is None:
            # Too short or already cancelled: the streamer has said so
            # through its failed signal; only settle the API rotation here.
            session.cancel()
            slot, total = self._live_slot(session)
            if total:
                self.conf.record_api_attempt(slot, total)
            if self.state == BUSY:
                if self.dictation_operation.state in (
                        operation.State.RECORDING,
                        operation.State.PROCESSING):
                    self.dictation_operation.transition(
                        operation.State.CANCELLED)
                    self.dictation_operation.transition(operation.State.IDLE)
                self.overlay.dismiss()
                self._set_state(IDLE)
            return
        duration, rms_values, tail = result
        if tail:
            # The final partial piece goes to the session synchronously,
            # before finish() sends the end marker: through the queued chunk
            # signal it could land after the session already ended and the
            # last second of speech would never reach the server.
            session.push(tail)
        self._finishing_session = session
        self._live_finisher = _LiveFinisher(session, duration, rms_values,
                                           operation_id, wav_path)
        self._live_finisher.ready.connect(self._on_live_ready)
        self._live_finisher.failed.connect(self._on_live_failed)
        threading.Thread(target=self._live_finisher.run, daemon=True).start()

    def _on_live_ready(self, text, duration, rms_values, operation_id,
                       wav_path=""):
        if not self.dictation_operation.accepts(operation_id):
            # Never deliver stale text or touch the newer take's session.
            self._keep_interrupted(wav_path, "live", cancelled=True)
            return
        self._live_finisher = None
        session, self._finishing_session = self._finishing_session, None
        slot, total = self._live_slot(session)
        if total:
            self.conf.record_api_success(slot, total)
        # The capture stays bound to this job until cleanup/translation and
        # delivery resolve: the pipeline files it away (keep_audio) or drops
        # it, and on a processing failure keeps the readable WAV and reports
        # where it is.
        self.pipeline.run_transcript(text, duration, rms_values, operation_id,
                                     start_slot=self.live_start_slot,
                                     wav_path=wav_path or None)

    def _on_live_failed(self, message, operation_id, wav_path=""):
        if not self.dictation_operation.accepts(operation_id):
            # Stale failure while a newer take is finishing: same rule —
            # the new take's finisher and session stay untouched.
            kept = self._keep_interrupted(wav_path, "live")
            if kept:
                self._notify_dictation(message, kept)
            return
        self._live_finisher = None
        session, self._finishing_session = self._finishing_session, None
        # The capture was already stopped (and the WAV closed, so it is
        # movable on Windows) in _stop_live before the finisher ran. The
        # streamer may belong to a newer take now — only this take's own
        # file, carried by the signal, is filed away here.
        rescued = self._keep_interrupted(wav_path, "live")
        slot, total = self._live_slot(session)
        if total:
            self.conf.record_api_attempt(slot, total)
        self._on_error(message, operation_id, rescued)

    def cancel(self):
        """Cancel transcription but keep any captured speech."""
        if getattr(self, "_stop_tail_job", None) is not None:
            job = self._stop_tail_job
            self._disarm_stop_tail()
            live = job == "live"
        elif not self.recording:
            return
        else:
            live = self._live_engine()
        if live:
            self._cancel_live()
            return
        self._duck_stop()
        self.ticker.stop()
        self._interrupt_capture(self.recorder, "dictation", cancelled=True)
        self.dictation_operation.transition(operation.State.CANCELLED)
        self.dictation_operation.transition(operation.State.IDLE)
        self.overlay.dismiss()
        self._set_state(IDLE)

    def _cancel_live(self):
        """Abort a live dictation: session, capture and timers all go."""
        self._duck_stop()
        self.ticker.stop()
        self.live_timer.stop()
        self._live_generation += 1
        self._live_opener = None
        self._live_finisher = None
        session, self.live_session = self.live_session, None
        if session is not None:
            session.cancel()
        self._interrupt_capture(self.live_streamer, "live", cancelled=True)
        self._finishing_session = None
        self.dictation_operation.transition(operation.State.CANCELLED)
        self.dictation_operation.transition(operation.State.IDLE)
        self.overlay.dismiss()
        self._set_state(IDLE)

    def _on_level(self, level):
        self.overlay.push_level(level)

    def _tick(self):
        capture = self.live_streamer if self.live_session is not None else self.recorder
        capture.check_input()
        if self.state != RECORDING:
            return
        seconds = self.elapsed.elapsed() / 1000.0
        self.overlay.set_seconds(seconds)
        if self.live_session is not None and self.live_session.limit_hit.is_set():
            self.stop()
            return
        if seconds >= self.conf["max_seconds"]:
            self.stop()

    # ---- meetings ---------------------------------------------------------

    def _toggle_meeting(self):
        if self.meeting_state == M_IDLE:
            self.start_meeting()
        elif self.meeting_state == M_RECORDING:
            self.stop_meeting()

    def start_meeting(self):
        if getattr(self, "_update_handoff_active", False):
            return
        if self.meeting_state != M_IDLE or getattr(self, "note_state", IDLE) == RECORDING:
            return
        # Dictation may already have ducked the output (both can record at
        # once): bring the level back first so the meeting hears system audio
        # untouched. Dictation keeps recording, only the ducking ends.
        self._duck_stop()
        self.meeting_operation.begin()
        self.overlay.show_busy(t("Preparing…"))
        base = meeting.new_base()
        _, wav_path = cfg.meeting_paths(base)
        self.meeting_recorder.start(
            str(wav_path),
            self.conf["meeting_mic_target"] or self.conf["mic_target"],
            self.conf["meeting_system_target"],
            self.conf["meeting_max_seconds"],
        )
        if not self.meeting_recorder.active:
            self.overlay.dismiss()
            if self.meeting_operation.state == operation.State.RECORDING:
                self.meeting_operation.transition(operation.State.FAILED)
                self.meeting_operation.transition(operation.State.IDLE)
            return  # start() has already said what went wrong
        self.meeting_base = base
        self.meeting_elapsed.restart()
        self.meeting_ticker.start()
        self.overlay.show_meeting()
        self._set_meeting_state(M_RECORDING)

    # ---- quick voice notes -----------------------------------------------

    def _note_live_engine(self):
        try:
            engine = (self.conf.note_stt_engine() if hasattr(self.conf, "note_stt_engine")
                      else self.conf.get("transcribe_engine", "cloud"))
            return engine == "live"
        except Exception:
            return False

    def _set_note_state(self, state):
        self.note_state = state
        window = getattr(self, "settings_window", None)
        if window is not None and hasattr(window, "set_note_recording_state"):
            window.set_note_recording_state(state)
        self._refresh_cancel_hotkey()
        self._refresh_tray()

    def _toggle_note(self, *_):
        if self._repeated():
            return
        if self.note_state == RECORDING:
            self.stop_note()
        elif self.note_state == IDLE:
            self.start_note()

    def start_note(self):
        if getattr(self, "_update_handoff_active", False):
            return
        if self.note_state != IDLE or self.state == RECORDING or self.meeting_state == M_RECORDING:
            return
        self.note_operation.begin()
        if self._note_live_engine():
            self._start_note_live()
            return
        self.overlay.show_busy(t("Preparing…"))
        max_sec = int(self.conf.get("note_max_seconds", 600) or 600)
        self.note_recorder.start(self.conf["mic_target"], max_sec)
        if not self.note_recorder.active:
            self.overlay.dismiss()
            if self.note_operation.state == operation.State.RECORDING:
                self.note_operation.transition(operation.State.FAILED)
                self.note_operation.transition(operation.State.IDLE)
            return
        self.note_elapsed.restart()
        self.note_ticker.start()
        self.overlay.show_note()
        self._duck_start()
        self._set_note_state(RECORDING)

    def _start_note_live(self):
        self._note_live_generation += 1
        self.overlay.show_busy(t("Preparing…"))
        keys = self.conf.gemini_keys()
        start = self.conf.claim_api_slot(len(keys))
        ordered = keys[start:] + keys[:start] if keys else []
        self.note_live_keys = list(keys)
        self.note_live_start_slot = start
        mode = self.conf.get("live_transcription_mode", "smart") or "smart"
        live_model = self.conf.get("live_stt_model", "") or ""
        language = (self.conf.note_language() if hasattr(self.conf, "note_language")
                    else self.conf.get("language", "")) or ""
        prompt = self.conf.get("transcribe_prompt", "") or ""
        self._note_live_opener = _LiveOpener(
            ordered, mode,
            generation=self._note_live_generation,
            model=live_model,
            language=language,
            prompt=prompt,
        )
        self._note_live_opener.opened.connect(self._on_note_live_opened)
        gen = self._note_live_generation
        self._note_live_opener.failed.connect(
            lambda message: self._on_note_live_open_failed(message, gen))
        self._set_note_state(RECORDING)
        threading.Thread(target=self._note_live_opener.run, daemon=True).start()

    def _on_note_live_opened(self, session):
        if self.note_state != RECORDING or getattr(session, "generation", None) != self._note_live_generation:
            session.cancel()
            return
        self.note_live_session = session
        max_sec = int(self.conf.get("note_max_seconds", 600) or 600)
        self.note_live_streamer.start(self.conf["mic_target"], max_sec)
        if not self.note_live_streamer.active:
            session.cancel()
            self.note_live_session = None
            return
        self._duck_start()
        self.note_elapsed.restart()
        self.note_ticker.start()
        self.note_live_timer.start()
        self.overlay.show_note()

    def _on_note_live_open_failed(self, message, generation=None):
        if generation is not None and generation != self._note_live_generation:
            return
        self._note_live_opener = None
        self.note_ticker.stop()
        self._on_note_failed(message, self.note_operation.operation_id)

    def _on_note_live_chunk(self, pcm):
        session = self.note_live_session
        if session is not None:
            session.push(pcm)

    def _on_note_live_stream_error(self, message):
        rescued = self._interrupt_capture(self.note_live_streamer, "note")
        session, self.note_live_session = self.note_live_session, None
        if session is not None:
            session.cancel()
        self.note_live_timer.stop()
        self.note_ticker.stop()
        if rescued:
            message = f"{message}\n{self._rescue_note(rescued)}"
        self._on_note_failed(message, self.note_operation.operation_id)

    def _note_live_poll(self):
        session = self.note_live_session
        if session is None or self.note_state != RECORDING:
            return
        if session.error or session.limit_hit.is_set():
            self.stop_note()

    def _note_live_slot(self, session):
        total = len(self.note_live_keys)
        if total <= 0:
            return 0, 0
        index = getattr(session, "key_index", 0) or 0
        return (self.note_live_start_slot + index) % total, total

    def stop_note(self):
        if self.note_state != RECORDING:
            return
        self._duck_stop()
        self.note_ticker.stop()
        self.note_live_timer.stop()
        self.note_operation.transition(operation.State.PROCESSING)
        self._set_note_state(BUSY)
        if self.note_live_session is not None or self._note_live_opener is not None:
            self._note_live_generation += 1
            self.overlay.show_busy(t("Finishing note…"))
            session, self.note_live_session = self.note_live_session, None
            self._note_live_opener = None
            if session is None:
                self.note_operation.transition(operation.State.CANCELLED)
                self.note_operation.transition(operation.State.IDLE)
                self.overlay.dismiss()
                self._set_note_state(IDLE)
                return
            result = self.note_live_streamer.stop()
            wav_path = self.note_live_streamer.wav_path or ""
            self.note_live_streamer.wav_path = ""
            if result is None:
                session.cancel()
                slot, total = self._note_live_slot(session)
                if total:
                    self.conf.record_api_attempt(slot, total)
                self.note_operation.transition(operation.State.CANCELLED)
                self.note_operation.transition(operation.State.IDLE)
                self.overlay.dismiss()
                self._set_note_state(IDLE)
                return
            duration, rms_values, tail = result
            if tail:
                session.push(tail)
            self._note_finishing_session = session
            self._note_live_finisher = _LiveFinisher(
                session, duration, rms_values, self.note_operation.operation_id, wav_path)
            self._note_live_finisher.ready.connect(self._on_note_live_ready)
            self._note_live_finisher.failed.connect(self._on_note_live_failed)
            threading.Thread(target=self._note_live_finisher.run, daemon=True).start()
            return
        self.overlay.show_busy(t("Transcribing note…"))
        self.note_recorder.stop()

    def _on_note_live_ready(self, text, duration, rms_values, operation_id, wav_path=""):
        if not self.note_operation.accepts(operation_id):
            self._keep_interrupted(wav_path, "note", cancelled=True)
            return
        self._note_live_finisher = None
        session, self._note_finishing_session = self._note_finishing_session, None
        slot, total = self._note_live_slot(session)
        if total:
            self.conf.record_api_success(slot, total)
        self.note_pipeline.run_transcript(
            text, duration, rms_values, operation_id,
            start_slot=self.note_live_start_slot,
            wav_path=wav_path or None,
        )

    def _on_note_live_failed(self, message, operation_id, wav_path=""):
        if not self.note_operation.accepts(operation_id):
            self._keep_interrupted(wav_path, "note")
            return
        self._note_live_finisher = None
        session, self._note_finishing_session = self._note_finishing_session, None
        rescued = self._keep_interrupted(wav_path, "note")
        slot, total = self._note_live_slot(session)
        if total:
            self.conf.record_api_attempt(slot, total)
        if rescued:
            message = f"{message}\n{self._rescue_note(rescued)}"
        self._on_note_failed(message, operation_id)

    def cancel_note(self):
        if self.note_state != RECORDING:
            return
        self._duck_stop()
        self.note_ticker.stop()
        self.note_live_timer.stop()
        self._note_live_generation += 1
        self._note_live_opener = None
        self._note_live_finisher = None
        session, self.note_live_session = self.note_live_session, None
        if session is not None:
            session.cancel()
            self._interrupt_capture(self.note_live_streamer, "note", cancelled=True)
        else:
            self._interrupt_capture(self.note_recorder, "note", cancelled=True)
        self._note_finishing_session = None
        self.note_operation.transition(operation.State.CANCELLED)
        self.note_operation.transition(operation.State.IDLE)
        if self.overlay.state == "note":
            self.overlay.dismiss()
        self._set_note_state(IDLE)

    def _on_note_level(self, level):
        if self.note_state == RECORDING:
            self.overlay.push_level(level)

    def _note_tick(self):
        capture = self.note_live_streamer if self.note_live_session is not None else self.note_recorder
        capture.check_input()
        if self.note_state != RECORDING:
            return
        seconds = self.note_elapsed.elapsed() / 1000.0
        self.overlay.set_seconds(seconds)
        if self.note_live_session is not None and self.note_live_session.limit_hit.is_set():
            self.stop_note()
            return
        max_sec = int(self.conf.get("note_max_seconds", 600) or 600)
        if seconds >= max_sec:
            self.stop_note()

    def _on_note_recorded(self, path, duration, rms_values):
        self.note_pipeline.run(path, duration, rms_values, self.note_operation.operation_id)

    def _on_note_recorder_error(self, message):
        self._duck_stop()
        self.note_ticker.stop()
        self._on_note_failed(message, self.note_operation.operation_id)

    def _on_note_stage(self, message, _operation_id):
        self.overlay.show_busy(message)

    def _on_note_finished(self, note, warning, _operation_id):
        if self.note_operation.state in (operation.State.RECORDING, operation.State.PROCESSING):
            self.note_operation.transition(operation.State.COMPLETED)
            self.note_operation.transition(operation.State.IDLE)
        self._set_note_state(IDLE)
        title = note.get("title") or t("Untitled note")
        if warning:
            self.overlay.show_warning(t("Note saved (raw): {title}", title=title), 6000)
        else:
            self.overlay.show_done(t("Note saved: {title}", title=title), 3500)

        window = getattr(self, "settings_window", None)
        if window is not None and hasattr(window, "refresh_notes"):
            window.refresh_notes(select_id=note.get("id"))

        def _open_note():
            self.open_settings()
            if getattr(self, "settings_window", None) is not None:
                self.settings_window.open_note(note.get("id"))

        def _copy_note():
            paste.copy(notes.format_note_text(note))

        body_preview = warning or ((note.get("body") or "").strip()[:140])
        display = f"{title}\n{body_preview}".strip() if body_preview else title
        self.tray.notify(
            t("Notes"),
            display,
            key=f"note-{note.get('id', '')}",
            warning=bool(warning),
            timeout=10000,
            actions=[(t("Open"), _open_note), (t("Copy"), _copy_note)],
        )

    def _on_note_failed(self, message, _operation_id):
        if self.note_operation.state in (operation.State.RECORDING, operation.State.PROCESSING):
            self.note_operation.transition(operation.State.FAILED)
            self.note_operation.transition(operation.State.IDLE)
        self._set_note_state(IDLE)
        self.overlay.show_error(message, 6000)
        self.tray.notify(t("Notes"), message, warning=True, timeout=10000)

    def _on_note_recovered(self, _path, _operation_id):
        pass

    def _on_note_cancelled(self, _operation_id):
        if self.note_operation.state in (operation.State.RECORDING, operation.State.PROCESSING):
            self.note_operation.transition(operation.State.CANCELLED)
            self.note_operation.transition(operation.State.IDLE)
        self._set_note_state(IDLE)
        self.overlay.dismiss()

    def _reprocess_note(self, note_id):
        if self.note_pipeline.busy:
            self.tray.notify(t("Notes"), t("A note is already being processed."), warning=True, timeout=5000)
            return
        note = self.note_store.get(note_id)
        if note is None:
            return
        self.note_operation.begin()
        self.note_operation.transition(operation.State.PROCESSING)
        self._set_note_state(BUSY)
        self.overlay.show_busy(t("Organising note…"))
        self.note_pipeline.reprocess(
            note_id,
            note.get("raw_transcript") or note.get("body") or "",
            self.note_operation.operation_id,
        )

    def stop_meeting(self):
        if self.meeting_state != M_RECORDING:
            return
        self.meeting_ticker.stop()
        self.meeting_operation.transition(operation.State.PROCESSING)
        self._set_meeting_state(M_WORKING)
        self.overlay.show_busy(t("Ending the meeting…"))
        self.meeting_recorder.stop()

    def cancel_meeting(self):
        if self.meeting_state != M_RECORDING:
            return
        self.meeting_ticker.stop()
        self.meeting_recorder.cancel()
        self.meeting_operation.transition(operation.State.CANCELLED)
        self.meeting_operation.transition(operation.State.IDLE)
        if self.overlay.state == "meeting":
            self.overlay.dismiss()
        self._set_meeting_state(M_IDLE)

    def _on_meeting_levels(self, mine, theirs):
        self.overlay.push_levels(mine, theirs)

    def _meeting_tick(self):
        seconds = self.meeting_elapsed.elapsed() / 1000.0
        if self.overlay.state == "meeting":
            self.overlay.set_seconds(seconds)
        if self.state == IDLE:
            self.tray.setToolTip(
                t("WordArc: in a meeting ({time})", time=_clock(seconds))
            )
        if seconds >= self.conf["meeting_max_seconds"]:
            self.stop_meeting()

    def _on_meeting_recorded(self, path, duration):
        entry = meeting.new_entry(self.meeting_base, duration)
        # The writer thread closed the WAV before this signal: prove the file
        # the stop left behind really opens and reads. A half-written take is
        # never filed as a finished recording; the error names where it is.
        try:
            meeting.check_recording(path)
        except OSError as exc:
            self._on_meeting_failed(entry["base"], str(exc))
            return
        try:
            cfg.save_meeting(entry)
        except OSError as exc:
            self._on_meeting_failed(
                entry["base"],
                t("Could not list the recording ({error}). Audio kept: {path}",
                  error=exc, path=path))
            return
        # On the way out there is no time to write anything up; the recording is
        # on disk and listed, and the Meeting tab can pick it up next time.
        if self._quitting:
            return
        if not self.meetings.run(entry):
            self.meeting_operation.transition(operation.State.FAILED)
            self.meeting_operation.transition(operation.State.IDLE)
            self._set_meeting_state(M_IDLE)
            self.tray.showMessage(
                t("Meeting"),
                t("Recording saved. The previous meeting is still being written "
                  "up, so start this one from Settings → Meeting when it is done."),
                QSystemTrayIcon.MessageIcon.Information, 10000,
            )
            return
        self.overlay.show_done(t("Meeting recorded, writing it up…"), 4000)

    def _on_meeting_progress(self, _base, message):
        if (self.meeting_operation.state in (operation.State.RECORDING,
                                              operation.State.PROCESSING)
                and _base != self.meeting_base):
            return
        self.meeting_message = message
        self._sync_workspace()
        if self.state == IDLE and self.meeting_state == M_WORKING:
            self.tray.setToolTip(message)

    def _on_meeting_finished(self, base, title):
        if (self.meeting_operation.state in (operation.State.RECORDING,
                                              operation.State.PROCESSING)
                and base != self.meeting_base):
            return
        if self.meeting_operation.state == operation.State.PROCESSING:
            self.meeting_operation.transition(operation.State.COMPLETED)
            self.meeting_operation.transition(operation.State.IDLE)
        self._set_meeting_state(M_IDLE)
        doc_path, _ = cfg.meeting_paths(base)
        doc_file = Path(doc_path).absolute()
        self.overlay.show_done(t("Meeting written up: {title}", title=title), 5000)

        def _delete_meeting(meeting_base=base):
            try:
                cfg.delete_meetings([meeting_base])
            except OSError as exc:
                self.tray.notify(t("Meeting"), t("Failed: {error}", error=exc),
                                 warning=True, timeout=7000)
                return
            window = getattr(self, "settings_window", None)
            if window is not None and hasattr(window, "_load_meetings"):
                window._load_meetings()

        self._notify_saved_file(
            t("Meeting"),
            f"{title}\n{doc_file.name}",
            doc_file,
            delete_action=_delete_meeting,
        )

    def _on_meeting_failed(self, base, error):
        if (self.meeting_operation.state in (operation.State.RECORDING,
                                              operation.State.PROCESSING)
                and base != self.meeting_base):
            return
        if self.meeting_operation.state == operation.State.PROCESSING:
            self.meeting_operation.transition(operation.State.FAILED)
            self.meeting_operation.transition(operation.State.IDLE)
        self._set_meeting_state(M_IDLE)
        if self.settings_window is not None:
            self.settings_window.set_recording_state("meeting", M_IDLE, error)
        first_line = error.strip().splitlines()[0]
        self.overlay.show_error(t("Meeting failed: {error}", error=first_line))
        _doc, wav_path = cfg.meeting_paths(base)
        wav_file = Path(wav_path).absolute()
        self.tray.notify(
            t("Meeting"),
            t("{error}\n\nThe recording has been kept at {path}. Settings → "
              "Meeting can try again.",
              error=error, path=wav_path),
            warning=True,
            timeout=20000,
            actions=[
                (t("Open the folder"), lambda p=wav_file.parent: self._open_saved_path(p, t("Meeting"))),
                (t("Open content"), lambda p=wav_file: self._open_saved_path(p, t("Meeting"))),
            ],
        )

    def _on_meeting_cancelled(self, base):
        if (self.meeting_operation.state in (operation.State.RECORDING,
                                              operation.State.PROCESSING)
                and base != self.meeting_base):
            return
        if self.meeting_operation.state == operation.State.PROCESSING:
            self.meeting_operation.transition(operation.State.CANCELLED)
            self.meeting_operation.transition(operation.State.IDLE)
        self._set_meeting_state(M_IDLE)

    def _on_meeting_error(self, message):
        """The recorder itself could not run."""
        if self.meeting_operation.state in (operation.State.RECORDING,
                                             operation.State.PROCESSING):
            self.meeting_operation.transition(operation.State.FAILED)
            self.meeting_operation.transition(operation.State.IDLE)
        self.meeting_ticker.stop()
        if self.overlay.state == "meeting":
            self.overlay.dismiss()
        self._set_meeting_state(M_IDLE)
        self._report(message, self.overlay)

    def _on_meeting_died(self):
        if self.meeting_state != M_RECORDING:
            return
        self.tray.showMessage(
            t("Meeting"),
            t("The recording stopped on its own; the sound device may have gone "
              "away. Keeping what was captured."),
            QSystemTrayIcon.MessageIcon.Warning, 10000,
        )
        self.stop_meeting()

    def _on_recorded(self, wav_path, duration, rms_values):
        self.pipeline.run(
            wav_path, duration, rms_values,
            operation_id=self.dictation_operation.operation_id)

    def _on_dictation_stage(self, message, operation_id):
        if self.dictation_operation.accepts(operation_id):
            self.overlay.show_busy(message)
            if self.settings_window is not None:
                self.settings_window.set_recording_state("dictation", self.state, message)

    def _on_finished(self, _raw, text, warning, operation_id):
        if (self.dictation_operation.state != operation.State.PROCESSING
                or not self.dictation_operation.accepts(operation_id)):
            return
        self._last_dictation = text
        if self.settings_window is not None:
            self.settings_window.set_dictation_result(text)
        self.dictation_operation.transition(operation.State.COMPLETED)
        self.dictation_operation.transition(operation.State.IDLE)
        if warning:
            # The text was still pasted, but cleanup did not run. Say so loudly:
            # a rejected key otherwise looks exactly like working dictation.
            message = t("Copied raw, cleanup failed: {error}", error=warning.splitlines()[0]) if not self.conf["auto_paste"] else t("Pasted raw, cleanup failed: {error}", error=warning.splitlines()[0])
            self.overlay.show_warning(message)
            path = self._take_recovery(operation_id)
            if path:
                self._notify_dictation(warning, path)
            else:
                self.tray.showMessage(t("Dictation"), warning,
                                      QSystemTrayIcon.MessageIcon.Warning, 10000)
        else:
            action = t("Pasted") if self.conf["auto_paste"] else t("Copied")
            self.overlay.show_done(
                t("{action}: {preview}", action=action, preview=_preview(text))
            )
        self._set_state(IDLE)

    def _on_recorder_error(self, message):
        """Report a microphone failure through the dictation operation."""
        self.ticker.stop()
        path = self._interrupt_capture(self.recorder, "dictation")
        self._on_error(message, path=path)

    def _on_error(self, message, operation_id="", path=None):
        if operation_id and not self.dictation_operation.accepts(operation_id):
            return
        # Recorder/connection failures end dictation too: bring the volume
        # back here as well (stop()/cancel() already restore on their paths).
        self._duck_stop()
        if self.dictation_operation.state in (operation.State.RECORDING,
                                               operation.State.PROCESSING):
            self.dictation_operation.transition(operation.State.FAILED)
            self.dictation_operation.transition(operation.State.IDLE)
        path = path or self._take_recovery(operation_id)
        if path:
            self.overlay.show_error(message.splitlines()[0] if message else t("Dictation"))
            self._notify_dictation(message, path)
        else:
            self._report(message, self.overlay)
        self._set_state(IDLE)
        if self.settings_window is not None:
            self.settings_window.set_recording_state("dictation", IDLE, message)

    def _report(self, message, overlay):
        logging.getLogger("wordarc.ui").warning("operation error: %s", message)
        first_line = message.strip().splitlines()[0]
        overlay.show_error(first_line)
        if len(message) > len(first_line):
            self.tray.showMessage(BRAND.name, message, QSystemTrayIcon.MessageIcon.Warning, 8000)

    # ---- settings ---------------------------------------------------------

    def _sync_workspace(self):
        window = getattr(self, "settings_window", None)
        if window is not None:
            window.set_recording_state("dictation", self.state)
            window.set_recording_state("meeting", self.meeting_state,
                                       getattr(self, "meeting_message", ""))
            ar = getattr(self, "audio_recorder", None)
            if ar is not None and hasattr(window, "set_audio_recording_state"):
                ar_state = "paused" if ar.paused else ("recording" if ar.active else "idle")
                window.set_audio_recording_state(ar_state, paused=ar.paused)
            sr = getattr(self, "screen_recorder", None)
            if sr is not None and hasattr(window, "set_screen_recording_state"):
                window.set_screen_recording_state(sr.state, paused=sr.paused)

    # ---- standalone audio & screen recording -----------------------------

    def _toggle_audio_record(self, *_):
        ar = getattr(self, "audio_recorder", None)
        if ar is None:
            return
        if ar.active:
            self._stop_audio_record()
        else:
            self._start_audio_record({
                "source": self.conf.get("audio_record_source", "mic"),
                "format": self.conf.get("audio_record_format", "wav"),
                "mic_target": self.conf.get("audio_record_mic_target", ""),
                "system_target": self.conf.get("audio_record_system_target", ""),
                "output_dir": self.conf.get("audio_record_directory", ""),
            })

    def _start_audio_record(self, opts):
        ar = getattr(self, "audio_recorder", None)
        if ar is None:
            return
        ok = ar.start(
            source=opts.get("source", "mic"),
            mic_target=opts.get("mic_target", ""),
            system_target=opts.get("system_target", ""),
            output_format=opts.get("format", "wav"),
            output_dir=opts.get("output_dir") or None,
        )
        if ok:
            self.audio_hud.show_recording(t("Sound"), show_level=True)
            if self.settings_window is not None:
                self.settings_window.set_audio_recording_state("recording", t("Recording…"), paused=False)
            self._refresh_tray()

    def _on_audio_rec_levels(self, mic_peak, sys_peak):
        hud = getattr(self, "audio_hud", None)
        if hud is not None and hud.isVisible():
            hud.set_level(max(mic_peak, sys_peak))

    def _pause_audio_record(self):
        ar = getattr(self, "audio_recorder", None)
        if ar is not None:
            ar.toggle_pause()

    def _stop_audio_record(self):
        self.audio_hud.hide()
        ar = getattr(self, "audio_recorder", None)
        if ar is not None:
            ar.stop()

    def _cancel_audio_record(self):
        self.audio_hud.hide()
        ar = getattr(self, "audio_recorder", None)
        if ar is not None:
            ar.cancel()
        if self.settings_window is not None:
            self.settings_window.set_audio_recording_state("idle", t("Cancelled."), paused=False)
        self._refresh_tray()

    def _on_audio_rec_elapsed(self, seconds):
        self.audio_hud.set_seconds(seconds)
        if self.settings_window is not None:
            ar = self.audio_recorder
            state = "paused" if ar.paused else "recording"
            self.settings_window.set_audio_recording_state(
                state,
                f"{t('Paused') if ar.paused else t('Recording…')} ({_clock(seconds)})",
                paused=ar.paused,
            )

    def _on_audio_rec_paused(self, paused):
        self.audio_hud.set_paused(paused)
        if self.settings_window is not None:
            self.settings_window.set_audio_recording_state(
                "paused" if paused else "recording",
                t("Paused") if paused else t("Recording…"),
                paused=paused,
            )
        self._refresh_tray()

    def _on_audio_rec_stopped(self, path, duration):
        self.audio_hud.hide()
        audio_file = Path(path).absolute()
        if self.settings_window is not None:
            self.settings_window.set_audio_recording_state(
                "idle", t("Saved: {path}", path=path), paused=False)
        msg = t("Audio recording saved: {name}", name=audio_file.name)
        meta = media_tools.file_meta_line(audio_file, duration=duration)
        if meta:
            msg = f"{msg}\n{meta}"
        self._notify_saved_file(
            t("Audio recording"),
            msg,
            audio_file,
            on_deleted=self._refresh_audio_recordings_ui,
        )
        self._refresh_tray()

    def _on_audio_rec_failed(self, message):
        if getattr(self, "audio_hud", None) is not None:
            self.audio_hud.hide()
        if self.settings_window is not None:
            self.settings_window.set_audio_recording_state("idle", message, paused=False)
        if self.tray.isVisible():
            self.tray.showMessage(t("Audio recording"), message, QSystemTrayIcon.MessageIcon.Warning, 5000)
        recorder = getattr(self, "audio_recorder", None)
        if recorder is not None and recorder.active:
            recorder.stop()
        self._refresh_tray()

    def _toggle_screen_record(self, *_):
        sr = getattr(self, "screen_recorder", None)
        if sr is None:
            return
        if sr.active:
            sr.stop()
        else:
            self._tray_start_screen_mode(self.conf.get("screen_record_mode", "screen"))

    def _tray_start_screen_mode(self, mode):
        if mode == "region":
            self._pick_screen_record_region()
            return
        if mode in ("window", "tab"):
            self.open_settings()
            self.settings_window.show_screen_record_target_picker(mode)
            return
        self._start_screen_record({
            "mode": mode,
            "monitor_index": 0,
            "dual_layout": self.conf.get("screen_record_dual_layout", "side_by_side"),
            "fps": int(self.conf.get("screen_record_fps", 30) or 30),
            "output_format": self.conf.get("screen_record_format", "mp4"),
            "draw_cursor": bool(self.conf.get("screen_record_cursor", True)),
            "countdown": bool(self.conf.get("screen_record_countdown", False)),
            "include_mic": bool(self.conf.get("screen_record_include_mic", True)),
            "include_system": bool(self.conf.get("screen_record_include_system", True)),
            "mic_target": self.conf.get("mic_target", ""),
            "system_target": self.conf.get("meeting_system_target", ""),
            "output_dir": self.conf.get("screen_record_directory", ""),
        })

    def _pick_screen_record_region(self):
        self.screenshot_controller.start("region", self.settings_window)

    def _start_region_screen_recording(self, rect):
        if self.settings_window is not None and hasattr(self.settings_window, "set_screen_record_region"):
            self.settings_window.set_screen_record_region(rect)
        self._start_screen_record({
            "mode": "region",
            "region_rect": rect,
            "fps": int(self.conf.get("screen_record_fps", 30) or 30),
            "output_format": self.conf.get("screen_record_format", "mp4"),
            "draw_cursor": bool(self.conf.get("screen_record_cursor", True)),
            "countdown": bool(self.conf.get("screen_record_countdown", False)),
            "include_mic": bool(self.conf.get("screen_record_include_mic", True)),
            "include_system": bool(self.conf.get("screen_record_include_system", True)),
            "mic_target": self.conf.get("mic_target", ""),
            "system_target": self.conf.get("meeting_system_target", ""),
            "output_dir": self.conf.get("screen_record_directory", ""),
        })

    def _start_screen_record(self, opts):
        sr = getattr(self, "screen_recorder", None)
        if sr is None or sr.active:
            return
        old = getattr(self, "_screen_countdown", None)
        if old is not None:
            old.cancel()
            self._screen_countdown = None
        if opts.get("countdown"):
            countdown = screen_recorder.ScreenRecordCountdown(3)
            self._screen_countdown = countdown
            pending = dict(opts)

            def _go():
                if self._screen_countdown is countdown:
                    self._screen_countdown = None
                self._launch_screen_record(pending)

            def _cancel():
                if self._screen_countdown is countdown:
                    self._screen_countdown = None

            countdown.finished.connect(_go)
            countdown.cancelled.connect(_cancel)
            countdown.start()
            return
        self._launch_screen_record(opts)

    def _launch_screen_record(self, opts):
        sr = getattr(self, "screen_recorder", None)
        if sr is None:
            return
        mode = opts.get("mode", "screen")
        mode_labels = {
            "screen": t("Single screen"),
            "dual_screen": t("Dual screen"),
            "window": t("Window"),
            "tab": t("Browser tab"),
            "region": t("Custom area"),
        }
        ok = sr.start(
            mode=mode,
            monitor_index=int(opts.get("monitor_index", 0) or 0),
            dual_layout=opts.get("dual_layout", "side_by_side"),
            hwnd=int(opts.get("hwnd", 0) or 0),
            tab_title=opts.get("tab_title", ""),
            crop_tab=bool(opts.get("crop_tab", True)),
            region_rect=opts.get("region_rect"),
            fps=int(opts.get("fps", 30) or 30),
            output_format=opts.get("output_format", "mp4"),
            draw_cursor=bool(opts.get("draw_cursor", True)),
            include_mic=bool(opts.get("include_mic", False)),
            include_system=bool(opts.get("include_system", False)),
            mic_target=opts.get("mic_target", ""),
            system_target=opts.get("system_target", ""),
            output_dir=opts.get("output_dir") or None,
        )
        if ok and getattr(self, "screen_hud", None) is not None:
            self.screen_hud.setToolTip(mode_labels.get(mode, t("Screen recording")))
            self.screen_hud.show_recording(t("Video"))
            self._refresh_tray()

    def _pause_screen_record(self):
        sr = getattr(self, "screen_recorder", None)
        if sr is not None:
            sr.toggle_pause()

    def _stop_screen_record(self):
        sr = getattr(self, "screen_recorder", None)
        if sr is not None:
            sr.stop()

    def _cancel_screen_record(self):
        countdown = getattr(self, "_screen_countdown", None)
        if countdown is not None:
            self._screen_countdown = None
            countdown.cancel()
        sr = getattr(self, "screen_recorder", None)
        if sr is not None:
            sr.cancel()
        if getattr(self, "screen_hud", None) is not None:
            self.screen_hud.hide()
        self._refresh_tray()

    def _on_screen_rec_state(self, state):
        if state == "idle" and getattr(self, "screen_hud", None) is not None:
            self.screen_hud.hide()
        if self.settings_window is not None and hasattr(self.settings_window, "set_screen_recording_state"):
            self.settings_window.set_screen_recording_state(state, paused=self.screen_recorder.paused)
        self._refresh_tray()

    def _on_screen_rec_elapsed(self, seconds):
        if getattr(self, "screen_hud", None) is not None and self.screen_hud.isVisible():
            self.screen_hud.set_seconds(seconds)
        if self.settings_window is not None and hasattr(self.settings_window, "set_screen_recording_state"):
            sr = self.screen_recorder
            self.settings_window.set_screen_recording_state(
                sr.state,
                f"{t('Paused') if sr.paused else t('Recording…')} ({_clock(seconds)})",
                paused=sr.paused,
            )

    def _on_screen_rec_paused(self, paused):
        if getattr(self, "screen_hud", None) is not None:
            self.screen_hud.set_paused(paused)
        self._refresh_tray()

    def _on_screen_rec_stopped(self, paths, duration):
        if getattr(self, "screen_hud", None) is not None:
            self.screen_hud.hide()
        joined = ", ".join(os.path.basename(p) for p in paths)
        if self.settings_window is not None and hasattr(self.settings_window, "set_screen_recording_state"):
            self.settings_window.set_screen_recording_state(
                "idle", t("Saved: {path}", path=joined), paused=False)
        for path in paths:
            video = Path(path).absolute()
            msg = t("Screen recording saved: {name}", name=video.name)
            meta = media_tools.file_meta_line(video, duration=duration)
            if meta:
                msg = f"{msg}\n{meta}"
            self._notify_saved_file(
                t("Screen recording"),
                msg,
                video,
                on_deleted=self._refresh_screen_recordings_ui,
            )
        self._refresh_tray()

    def _export_screen_recording(self, path, kind):
        if getattr(self, "_video_export_worker", None) is not None:
            return
        worker_obj = _VideoExportWorker(path, kind)
        self._video_export_worker = worker_obj
        worker_obj.finished.connect(self._on_video_export_finished)
        worker_obj.failed.connect(self._on_video_export_failed)
        self.tray.notify(t("Screen recording"), t("Exporting…"), key="video_export", pending=True)
        threading.Thread(target=worker_obj.run, daemon=True, name="wordarc-vid-export").start()

    def _on_video_export_finished(self, out_path, kind):
        self._video_export_worker = None
        self.tray.cancel("video_export")
        target = Path(out_path).absolute()
        self._refresh_screen_recordings_ui()
        key = "GIF saved: {name}" if kind == "gif" else "Compressed video saved: {name}"
        msg = t(key, name=target.name)
        meta = media_tools.file_meta_line(target)
        if meta:
            msg = f"{msg}\n{meta}"
        self._notify_saved_file(
            t("Screen recording"),
            msg,
            target,
            on_deleted=self._refresh_screen_recordings_ui,
        )

    def _on_video_export_failed(self, error):
        self._video_export_worker = None
        self.tray.notify(
            t("Screen recording"),
            t("Failed: {error}", error=error),
            key="video_export",
            warning=True,
            timeout=7000,
        )

    def _refresh_screenshots_ui(self):
        window = getattr(self, "settings_window", None)
        if window is not None and hasattr(window, "_load_screenshots"):
            window._load_screenshots()

    def _refresh_audio_recordings_ui(self):
        window = getattr(self, "settings_window", None)
        if window is not None and hasattr(window, "_load_audio_recordings"):
            window._load_audio_recordings()

    def _refresh_screen_recordings_ui(self):
        window = getattr(self, "settings_window", None)
        if window is not None and hasattr(window, "_load_screen_recordings"):
            window._load_screen_recordings()

    def _open_recording_path(self, path, title=None):
        self._open_saved_path(path, title=title)

    def _open_saved_path(self, path, title=None):
        from PyQt6.QtCore import QUrl
        from PyQt6.QtGui import QDesktopServices
        target = Path(path)
        if not target.exists() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))):
            self.tray.notify(title or t("Screen recording"), t("Failed: {error}", error=str(target)),
                             warning=True, timeout=7000)

    def _delete_saved_file(self, path, title, *, on_deleted=None):
        target = Path(path)
        try:
            media_tools.trash_file(target)
        except OSError as exc:
            self.tray.notify(title, t("Failed: {error}", error=exc),
                             warning=True, timeout=7000)
            return
        if on_deleted is not None:
            on_deleted()

    def _notify_saved_file(self, title, message, path, *, timeout=15000,
                           on_deleted=None, delete_action=None):
        target = Path(path).absolute()
        delete_cb = delete_action or (
            lambda p=target, ttl=title, cb=on_deleted: self._delete_saved_file(p, ttl, on_deleted=cb)
        )
        self.tray.notify(
            title,
            message,
            actions=[
                (t("Open the folder"), lambda p=target.parent, ttl=title: self._open_saved_path(p, ttl)),
                (t("Open content"), lambda p=target, ttl=title: self._open_saved_path(p, ttl)),
                (t("Delete"), delete_cb, "danger"),
            ],
            timeout=timeout,
        )

    def _on_screen_rec_failed(self, message):
        if getattr(self, "screen_hud", None) is not None:
            self.screen_hud.hide()
        if self.settings_window is not None and hasattr(self.settings_window, "set_screen_recording_state"):
            self.settings_window.set_screen_recording_state("idle", message, paused=False)
        if self.tray.isVisible():
            self.tray.showMessage(t("Screen recording"), message, QSystemTrayIcon.MessageIcon.Warning, 5000)
        self._refresh_tray()

    def _window_record(self, kind):
        if kind == "dictation":
            if self.state == IDLE:
                self.start()
            elif self.state == RECORDING:
                self.stop()
        else:
            self._toggle_meeting()

    def _window_cancel(self, kind):
        if kind == "dictation":
            self.cancel()
        elif kind == "note":
            self.cancel_note()
        else:
            self.cancel_meeting()

    # ---- updates ---------------------------------------------------------

    def _updates_possible(self):
        """Update flow needs a real installed exe, not a source checkout."""
        from brand import installation_root
        return cfg.PORTABLE_ROOT is None and installation_root() is not None

    def _schedule_startup_update_check(self):
        if cfg.PORTABLE_ROOT is not None:
            return
        # Run once per launch, after the event loop has had time to paint.
        self._update_timer = QTimer()
        self._update_timer.setSingleShot(True)
        self._update_timer.timeout.connect(self._update_startup_check)
        self._update_timer.start(2500)

    def _update_startup_check(self):
        if cfg.PORTABLE_ROOT is None and not getattr(self, "_quitting", False):
            self._run_update_check(tray=True)

    def _open_updates(self):
        if not self._updates_possible():
            from PyQt6.QtCore import QUrl
            from PyQt6.QtGui import QDesktopServices
            from update import RELEASE_REPO
            QDesktopServices.openUrl(QUrl(f"https://github.com/{RELEASE_REPO}/releases/latest"))
            return
        self.open_settings()
        window = self.settings_window
        window.navigate_to("application")
        info = getattr(self, "_available_update", None)
        if info is not None:
            window.show_update_available(info)
        from PyQt6.QtWidgets import QScrollArea
        target = window.update_status
        scroll = target.parentWidget()
        while scroll is not None and not isinstance(scroll, QScrollArea):
            scroll = scroll.parentWidget()
        if scroll is None:
            return
        # Let navigation lay out the page first. The timer dies with the label.
        timer = QTimer(target)
        timer.setSingleShot(True)

        def reveal_update_status():
            if self.settings_window is window and target.isVisible():
                scroll.ensureWidgetVisible(target, 20, 80)

        timer.timeout.connect(reveal_update_status)
        timer.timeout.connect(timer.deleteLater)
        timer.start(0)

    def _update_check(self):
        if cfg.PORTABLE_ROOT is not None:
            self._open_updates()
            return
        self._run_update_check(tray=False)

    def _run_update_check(self, tray):
        if cfg.PORTABLE_ROOT is not None:
            return
        if getattr(self, "_pending_install_info", None) is not None:
            return
        if getattr(self, "_active_update_check", None) is not None:
            return
        if self._update_thread is not None and self._update_thread.is_alive():
            return
        if not tray and not self._updates_possible():
            if self.settings_window is not None:
                self.settings_window.show_update_error(
                    t("Updates are only available in the installed program."))
            return
        if not tray and hasattr(self, "_update_timer"):
            self._update_timer.stop()
        if not tray and hasattr(self, "tray"):
            self.tray.cancel("update")
        self._update_manual = not tray
        if not tray and self.settings_window is not None:
            self.settings_window.show_update_checking()
        worker = _UpdateWorker(BRAND.version)
        token = getattr(self, "_update_check_sequence", 0) + 1
        self._update_check_sequence = token
        self._active_update_check = token
        worker.checked.connect(lambda info: self._finish_update_check(token, info=info))
        worker.failed.connect(lambda error: self._finish_update_check(token, error=error))
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self._finish_update_check(
            token, error="Update check timed out. Please try again."))
        self._update_check_deadline = timer
        timer.start(30_000)
        self._update_worker = worker
        self._update_thread = threading.Thread(target=worker.run, daemon=True)
        self._update_thread.start()

    def _finish_update_check(self, token, info=None, error=None):
        """Every attempt terminates; ignore late replies from expired checks."""
        if token != getattr(self, "_active_update_check", None):
            return
        self._active_update_check = None
        self._update_check_deadline.stop()
        self._update_thread = None
        if error is not None:
            self._update_failed(error)
        else:
            self._update_checked(info)

    def _update_checked(self, info):
        import update as update_mod
        self._available_update = info if self._updates_possible() else None
        # A recent timestamp is displayed as "up to date" in Settings.
        self.conf["update_last_check"] = "" if info else update_mod.now_stamp()
        try:
            self.conf.save()
        except OSError:
            pass
        window = self.settings_window
        if window is not None:
            if info is None:
                window.show_update_latest()
            elif self._updates_possible():
                window.show_update_available(info)
            else:
                window.show_update_current()
        if not getattr(self, "_update_manual", False) or window is None:
            if info is None:
                self.tray.notify(t("Updates"), t("You are on the newest version ({version}).",
                                 version=BRAND.version), timeout=5000)
            else:
                actions = [(t("Updates"), self._open_updates)]
                if self._updates_possible():
                    actions.append((t("Download and install"), self._update_install))
                self.tray.notify(t("Update available"),
                                 t("New version {version} is ready to download ({size} MB).",
                                   version=info.version, size=max(1, round(info.size / 1048576))),
                                 actions=actions, key="update", pending=True,
                                 timeout=20000)

    def _update_failed(self, message):
        self._update_handoff_active = False
        installing = getattr(self, "_pending_install_info", None) is not None
        self._pending_install_info = None
        window = self.settings_window
        translated = t(message)
        if window is not None:
            window.show_update_error(translated)
        if installing or window is None or not getattr(self, "_update_manual", False):
            self.tray.notify(t("Update failed"), translated, key="update",
                             warning=True, timeout=8000)

    def _update_install(self):
        if (getattr(self, "_update_handoff_active", False)
                or getattr(self, "_pending_install_info", None) is not None
                or getattr(self, "_active_update_check", None) is not None):
            return False
        window = self.settings_window
        info = getattr(self, "_available_update", None) or getattr(window, "_update_info", None)
        if info is None or not self._updates_possible():
            return
        self._update_manual = True
        self._available_update = None
        self._pending_install_info = info
        self._update_bytes = (0, info.size)
        worker = _UpdateWorker(BRAND.version)
        worker.progress.connect(self._update_progress)
        worker.failed.connect(self._update_failed)
        worker.cancelled.connect(self._download_cancelled)
        worker.installed.connect(self._update_installed)
        self._update_worker = worker
        self._update_thread = threading.Thread(target=worker.install,
                                               args=(info,), daemon=True)
        self.tray.notify(t("Update"), self._download_text(0, info.size),
                         actions=[(t("Cancel"), self._update_cancel_download)],
                         key="update", pending=True, progress=0)
        if window is not None:
            window.show_update_progress(0, info.size)
        self._update_thread.start()
        return False  # keep the progress card open

    def _update_cancel_download(self):
        if getattr(self, "_update_handoff_active", False):
            return
        if getattr(self, "_pending_install_info", None) is not None:
            self._update_worker.cancel()
        else:
            self._available_update = None
            self.tray.cancel("update")
            if self.settings_window is not None:
                self.settings_window.show_update_current()

    def _download_cancelled(self):
        info = self._pending_install_info
        self._pending_install_info = None
        self._available_update = info
        if self.settings_window is not None:
            self.settings_window.show_update_available(info)
        self.tray.notify(t("Update"), t("Cancelled."), key="update", timeout=4000)

    @staticmethod
    def _download_text(done, total):
        percent = min(100, int(done * 100 / total)) if total else 0
        return f"{percent}%  ·  " + t("Downloading update… {done} / {total} MB",
                                    done=round(done / 1048576), total=round(total / 1048576))

    def _update_progress(self, done, total):
        self._update_bytes = (done, total)
        card = self.tray.pending.get("update")
        if card is not None:
            if total and done == total:
                text = t("Verifying the download…")
            else:
                text = self._download_text(done, total)
            if hasattr(card, "refresh_body"):
                card.refresh_body(text)
            else:
                card.body.setPlainText(text)
            card.progress.setValue(min(100, int(done * 100 / total)) if total else 0)
        if self.settings_window is not None:
            self.settings_window.show_update_progress(done, total)

    def _update_installed(self, version, new_exe):
        # Cancel may have crossed the queued completion signal during hashing.
        worker = getattr(self, "_update_worker", None)
        if isinstance(worker, _UpdateWorker) and worker._cancel.is_set():
            try:
                Path(new_exe).unlink(missing_ok=True)
            except OSError:
                logging.getLogger("wordarc.update").warning(
                    "cancelled update could not remove downloaded installer")
            self._download_cancelled()
            return
        self._update_handoff_active = True
        window = self.settings_window
        if window is not None:
            window.show_update_handoff()
        info = getattr(self, "_pending_install_info", None)
        if info is None or info.version != version:
            self._update_failed(t("Update failed"))
            return
        if hasattr(self, "tray"):
            self.tray.notify(t("Update"), t("Preparing installation. Approve the Windows permission request; this window stays open until setup is ready."),
                             key="update", pending=True)
        worker = _SetupWorker(new_exe, info)
        worker.ready.connect(self._quit_for_update)
        worker.failed.connect(self._update_failed)
        self._update_worker = worker
        self._update_thread = threading.Thread(target=worker.run, daemon=True)
        self._update_thread.start()

    def _quit_for_update(self):
        """Quit so the setup installer can overwrite the install.

        Nothing is relaunched here: setup runs elevated after this process
        exits and starts the fresh version itself when it finishes.
        """
        if self.settings_window is not None:
            self.settings_window.close()
        self.shutdown()
        for name in SERVER_NAMES:
            QLocalServer.removeServer(name)
        _release_instance_mutex()
        self.app.quit()

    def _session_end(self, _manager=None):
        """RestartManager / OS session end asked us to go: a real quit.

        A tray-hide here leaves the exe locked, so silent updates abort with
        "could not be shut down". The manager argument is unused; not
        cancelling lets the session proceed once we are gone.
        """
        self._quit_for_update()

    def open_settings(self):
        if self.settings_window is None:
            self.settings_window = SettingsWindow(
                self.conf, launch_command(), meeting_command(), self.meetings,
                tts=getattr(self, "tts", None),
            )
            if getattr(self, "_update_handoff_active", False):
                self.settings_window.show_update_handoff()
            elif getattr(self, "_pending_install_info", None) is not None:
                self.settings_window.show_update_progress(*self._update_bytes)
            elif getattr(self, "_available_update", None) is not None:
                self.settings_window.show_update_available(self._available_update)
            self.settings_window.recording_requested.connect(self._window_record)
            self.settings_window.screenshot_requested.connect(
                lambda mode: self.screenshot_controller.start(
                    mode, self.settings_window))
            self.settings_window.screenshot_speak_requested.connect(
                lambda mode: self.screenshot_controller.start(
                    mode, self.settings_window, speak=True))
            self.settings_window.screenshot_target_requested.connect(
                lambda kind, val: self.screenshot_controller.start_for_target(
                    kind, val, self.settings_window))
            self.settings_window.screenshot_ocr_file_requested.connect(
                self.screenshot_controller.ocr_file)
            self.settings_window.screenshot_translate_file_requested.connect(
                self.screenshot_controller.translate_file)
            self.settings_window.video_export_requested.connect(
                self._export_screen_recording)
            self.settings_window.audio_record_requested.connect(
                self._start_audio_record)
            self.settings_window.audio_record_pause_requested.connect(
                self._pause_audio_record)
            self.settings_window.audio_record_stop_requested.connect(
                self._stop_audio_record)
            self.settings_window.audio_record_cancel_requested.connect(
                self._cancel_audio_record)
            self.settings_window.screen_record_requested.connect(
                self._start_screen_record)
            self.settings_window.screen_record_pause_requested.connect(
                self._pause_screen_record)
            self.settings_window.screen_record_stop_requested.connect(
                self._stop_screen_record)
            self.settings_window.screen_record_cancel_requested.connect(
                self._cancel_screen_record)
            self.settings_window.screen_record_region_pick_requested.connect(
                self._pick_screen_record_region)
            self.screenshot_controller.failed.connect(
                self.settings_window.screenshot_failed)
            self.settings_window.cancel_requested.connect(self._window_cancel)
            self.settings_window.shortcut_capture.connect(
                self._on_shortcut_capture)
            self.settings_window.set_dictation_result(self._last_dictation)
            self._sync_workspace()
            self.settings_window.note_record_requested.connect(
                self._toggle_note)
            self.settings_window.note_reprocess_requested.connect(
                self._reprocess_note)
            self.settings_window.note_speak_requested.connect(
                self._read_text)
            if hasattr(self.settings_window, "set_note_store") and getattr(self, "note_store", None) is not None:
                self.settings_window.set_note_store(self.note_store)
            self.settings_window.applied.connect(self._apply_settings)
            self.settings_window.language_changed.connect(self._reopen_settings)
            self.settings_window.finished.connect(self._settings_closed)
            self.settings_window.update_check_requested.connect(
                self._update_check)
            self.settings_window.update_install_requested.connect(
                self._update_install)
            self.settings_window.update_cancel_requested.connect(
                self._update_cancel_download)
        # The language change rebuilds the window and hands over where the old
        # one was; it is applied before show(), so the window never appears at
        # its opening size first. It travels on the instance rather than in the
        # signature because the tray action hands this method its own
        # `checked` flag.
        view, self._settings_view = getattr(self, "_settings_view", None), None
        if view is not None:
            view.apply(self.settings_window)
        self.settings_window.show()
        self.settings_window.raise_()
        self.settings_window.activateWindow()

    def _reopen_settings(self):
        """Rebuild the settings window so the new language applies at once.

        The replacement is built before the old window goes away. Building one
        reaches PortAudio, and a build that fails — a device rescan in a bad
        library state, for one — used to leave a closed window and no new one:
        nothing on screen at all. When the rebuild does fail, the window the
        user already had stays up, and the new language arrives with the next
        open.
        """
        # Qt's own strings — the context menus of text fields, the buttons of
        # standard dialogs — come from its translator, which only the header
        # button used to install: a language saved from the Settings tab left
        # them in the old language. Every path goes through here.
        install_qt_translator(self.app, i18n.language())
        # The tray menu is drawn from the same string table, and nothing else
        # rebuilds it: without this it kept speaking the old language until the
        # next save.
        self._build_tray()
        self._refresh_tray()
        old = self.settings_window
        if old is None:
            # A language saved from the Settings tab arrives here a turn later,
            # and by then the window may already be closed: there is nothing to
            # rebuild, and opening one here would put back on screen a window
            # the user has just dismissed.
            return
        try:
            view = WindowView(old)
        except Exception:
            logging.getLogger("wordarc.ui").exception(
                "could not read the settings window state")
            view = None
        self._settings_view = view
        self.settings_window = None
        try:
            self.open_settings()
        except Exception:
            logging.getLogger("wordarc.ui").exception(
                "could not rebuild the settings window for the language change")
            self._settings_view = None
            self.settings_window = old
            self._sync_workspace()
            old.show()
            old.raise_()
            old.activateWindow()
            return
        # Blocked so close() does not trip _settings_closed (which would drop
        # the fresh window and could quit the app); closeEvent still stops a
        # running file transcription directly. The old window is freed a turn
        # later, because this runs inside its own signal.
        old.blockSignals(True)
        sc = getattr(self, "screenshot_controller", None)
        if sc is not None:
            try:
                sc.failed.disconnect(old.screenshot_failed)
            except (TypeError, RuntimeError):
                pass
        old.close()
        QTimer.singleShot(0, old.deleteLater)

    def _settings_closed(self, *_):
        # Don't drop the object while its own signal is still being delivered.
        window = self.settings_window

        def finish_close():
            # A window opened in between — a language change, the tray — is not
            # the one that closed: dropping the reference would lose it, and
            # the quit below would take the app down from under it.
            if self.settings_window is not window:
                return
            self.settings_window = None
            if window is not None:
                sc = getattr(self, "screenshot_controller", None)
                if sc is not None:
                    try:
                        sc.failed.disconnect(window.screenshot_failed)
                    except (TypeError, RuntimeError):
                        pass
                if hasattr(window, "deleteLater"):
                    window.deleteLater()
            if not self._quitting:
                self._apply_hotkeys()
            if (not self._quitting
                    and (not self.conf["close_to_tray"]
                         or not QSystemTrayIcon.isSystemTrayAvailable())):
                self.app.quit()
        QTimer.singleShot(0, finish_close)

    def _on_shortcut_capture(self, active):
        """Park the global shortcuts while a shortcut field listens for keys.

        RegisterHotKey swallows its combinations everywhere, our own settings
        window included: without this, a field could never capture a
        combination that already belongs to an action. The shortcuts come
        back as soon as the field stops listening.
        """
        evdev = getattr(self, "evdev", None)
        if evdev is None:
            return
        if active:
            evdev.stop()
            cancel_hotkey = getattr(self, "cancel_hotkey", None)
            if cancel_hotkey is not None:
                cancel_hotkey.stop()
        else:
            self._apply_hotkeys()
            if getattr(self, "cancel_hotkey", None) is not None:
                self._refresh_cancel_hotkey()

    def _apply_hotkeys(self):
        evdev = getattr(self, "evdev", None)
        if evdev is None:
            return
        evdev.stop()
        bindings = {
            "toggle": self.conf["shortcut"],
            "meeting": self.conf["meeting_shortcut"],
            "screenshot": self.conf.get("screenshot_shortcut", ""),
            "speak": self.conf.get("tts_shortcut", ""),
            "speak_stop": self.conf.get("tts_stop_shortcut", ""),
        }
        if self.conf.get("note_shortcut"):
            bindings["note"] = self.conf["note_shortcut"]
        if self.conf.get("audio_record_shortcut"):
            bindings["audio_record"] = self.conf["audio_record_shortcut"]
        if self.conf.get("screen_record_shortcut"):
            bindings["screen_record"] = self.conf["screen_record_shortcut"]
        if self.conf.get("all_screens_shortcut"):
            bindings["all_screens"] = self.conf["all_screens_shortcut"]
        evdev.start(bindings)

    def _apply_settings(self):
        theme.ThemeManager.apply(self.conf["theme_mode"], self.app)
        if hasattr(self.tray, "restyle"):
            self.tray.restyle()
        self.overlay.corner = self.conf["overlay_corner"]
        for hud in (self.audio_hud, self.screen_hud):
            hud.set_corner(self.overlay.corner)
            hud._apply_theme()
        overlay.set_meter(self.conf.get("overlay_meter") or "spectrum")
        selection = getattr(self, "selection_controller", None)
        if selection is not None:
            selection.set_enabled(
                bool(self.conf.get("selection_bar_enabled", False)))
        self._build_tray()
        self._refresh_tray()
        self._apply_hotkeys()

    def restart(self):
        """Replace this process with a fresh one, picking up code and settings.

        The child boots with no launch command: replaying the parent's
        (e.g. "restart" itself) made the replacement hand the command to the
        still-quitting old instance and exit, so the restart closed the app
        instead of reloading it.
        """
        if self.settings_window is not None:
            self.settings_window.close()
        self.shutdown()
        for name in SERVER_NAMES:
            QLocalServer.removeServer(name)
        # Hand the instance over before the replacement starts.
        _release_instance_mutex()
        child_args = _restart_args(sys.argv)
        if getattr(sys, "frozen", False):
            # In a packaged onefile exe __file__ points at the temporary _MEI
            # folder; the new process must be started with the exe + user args only.
            subprocess.Popen([sys.executable] + child_args)
        else:
            subprocess.Popen([sys.executable, os.path.realpath(__file__)]
                             + child_args)
        self.app.quit()

    def shutdown(self):
        self._quitting = True
        # Quitting mid-dictation must not leave the output lowered.
        self._duck_stop()
        self.screenshot_controller.shutdown()
        selection = getattr(self, "selection_controller", None)
        if selection is not None:
            selection.shutdown()
        self.evdev.stop()
        self.cancel_hotkey.stop()
        self.pipeline.cancel()
        self.meetings.stop()
        tts = getattr(self, "tts", None)
        if tts is not None:
            tts.stop()
        ar = getattr(self, "audio_recorder", None)
        if ar is not None:
            ar.stop(wait=True)
        countdown = getattr(self, "_screen_countdown", None)
        if countdown is not None:
            self._screen_countdown = None
            countdown.cancel()
        sr = getattr(self, "screen_recorder", None)
        if sr is not None:
            sr.stop(wait=True)
        for hud in (getattr(self, "audio_hud", None), getattr(self, "screen_hud", None)):
            if hud is not None:
                hud.hide()
        had_tail = getattr(self, "_stop_tail_job", None) is not None
        self._disarm_stop_tail()
        if self.recording or had_tail:
            recorder = getattr(self, "recorder", None)
            if recorder is not None:
                self._interrupt_capture(recorder, "dictation", cancelled=True)
            live_streamer = getattr(self, "live_streamer", None)
            if (getattr(self, "_live_opener", None) is not None
                    or getattr(self, "live_session", None) is not None
                    or (live_streamer is not None and live_streamer.active)):
                self._live_opener = None
                session, self.live_session = self.live_session, None
                if session is not None:
                    session.cancel()
                if live_streamer is not None:
                    self._interrupt_capture(live_streamer, "live", cancelled=True)
                live_timer = getattr(self, "live_timer", None)
                if live_timer is not None:
                    live_timer.stop()
        # A meeting in progress is closed properly rather than thrown away: the
        # WAV ends up valid and listed, ready to be written up after the restart.
        if self.meeting_state in (M_RECORDING, M_WORKING):
            self.meeting_ticker.stop()
            self.meeting_recorder.stop(wait=True)
        self.overlay.dismiss()
        if hasattr(self.tray, "close_all"):
            self.tray.close_all()
        self.tray.hide()


def _preview(text):
    line = text.replace("\n", " ")
    return line[:48] + ("…" if len(line) > 48 else "")


def _clock(seconds):
    minutes, secs = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return (f"{hours}:{minutes:02d}:{secs:02d}" if hours
            else f"{minutes}:{secs:02d}")


def launch_command():
    """The command the global shortcut would run (kept for settings display)."""
    return f'"{sys.executable}" "{os.path.realpath(__file__)}" toggle'


def meeting_command():
    return f'"{sys.executable}" "{os.path.realpath(__file__)}" meeting'


SPLASH_WIDTH, SPLASH_HEIGHT = 460, 268


def _splash_pixmap(dpr):
    """Modern launch card painted from vector assets, HiDPI-crisp.

    Everything is drawn in logical pixels on a dpr-scaled pixmap, so a
    125/150% display gets a sharp card instead of an upscaled 256 px icon.
    Raises on missing assets; the caller degrades to no splash.
    """
    width, height = SPLASH_WIDTH, SPLASH_HEIGHT
    pixmap = QPixmap(round(width * dpr), round(height * dpr))
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.GlobalColor.transparent)
    paint = QPainter(pixmap)
    try:
        paint.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.TextAntialiasing
            | QPainter.RenderHint.SmoothPixmapTransform)
        _paint_splash_card(paint, width, height)
    finally:
        paint.end()
    return pixmap


def _paint_splash_card(paint, width, height):
    from PyQt6.QtSvg import QSvgRenderer

    card = QPainterPath()
    card.addRoundedRect(QRectF(1, 1, width - 2, height - 2), 24, 24)
    paint.setClipPath(card)
    background = QLinearGradient(22, height - 28, width - 20, 20)
    background.setColorAt(0, QColor("#161C2E"))
    background.setColorAt(1, QColor("#090C12"))
    paint.setPen(QPen(QColor(255, 255, 255, 33), 1))
    paint.setBrush(QBrush(background))
    paint.drawRoundedRect(1, 1, width - 2, height - 2, 24, 24)
    glow = QRadialGradient(width - 90, 20, 150)
    glow.setColorAt(0, QColor(139, 92, 246, 89))
    glow.setColorAt(0.45, QColor(34, 211, 238, 31))
    glow.setColorAt(1, QColor(34, 211, 238, 0))
    paint.setPen(Qt.PenStyle.NoPen)
    paint.setBrush(QBrush(glow))
    paint.drawRect(0, 0, width, height)
    mark = QSvgRenderer(str(brand_asset("wordarc-mark.svg")))
    mark.render(paint, QRectF(36, (height - 104) / 2, 104, 104))
    name_font = QFont("Segoe UI")
    name_font.setWeight(QFont.Weight.Bold)
    name_font.setPixelSize(42)
    paint.setFont(name_font)
    paint.setPen(QColor("#F3F6FC"))
    paint.drawText(QRectF(164, 92, 270, 64),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "WordArc")
    version_font = QFont("Segoe UI")
    version_font.setPixelSize(13)
    paint.setFont(version_font)
    paint.setPen(QColor("#8B93A7"))
    paint.drawText(QRectF(164, 158, 270, 24),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                   BRAND.version)


def _startup_splash(app):
    """A first pixel while the windowed app finishes starting.

    The onefile bundle spends most of its start unpacking before any Python
    runs, so this only covers the tail: imports are done, the tray and the
    settings window are not yet up. It still answers the question a second
    double-click asks — did the first one land? — next to the launcher guard
    that keeps that click from unpacking the bundle all over again. The card
    is painted from vector assets at the screen's native pixel ratio, so it
    stays sharp on scaled displays; any failure degrades to no splash.
    """
    try:
        screen = app.primaryScreen()
        dpr = screen.devicePixelRatio() if screen is not None else 1.0
        pixmap = _splash_pixmap(dpr)
    except Exception:
        return None
    splash = QSplashScreen(pixmap, Qt.WindowType.WindowStaysOnTopHint)
    splash.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    splash.showMessage(
        t("Starting WordArc…"),
        Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter,
        QColor("white"))
    splash.show()
    app.processEvents()
    return splash


def send_command(command, timeout=800):
    """Hand a command to the running instance; False when there is none."""
    for name in SERVER_NAMES:
        socket = QLocalSocket()
        socket.connectToServer(name)
        if not socket.waitForConnected(timeout):
            continue
        socket.write(command.encode("utf-8"))
        socket.flush()
        socket.waitForBytesWritten(timeout)
        socket.disconnectFromServer()
        return True
    return False


def _should_open_settings(command, has_api_keys, tray_available):
    return (command in ("", "settings") or not has_api_keys
            or not tray_available)


SETUP_LANGUAGE_FLAG = "--setup-language"

# What the installer wizard calls its languages; only the hyphen-less pair
# was mapped before, so "turkish" fell through and the choice was dropped.
SETUP_LANGUAGE_ALIASES = {
    "ptBR": "pt-BR", "zhCN": "zh-CN",
    "english": "en", "turkish": "tr", "german": "de", "french": "fr",
    "spanish": "es", "italian": "it", "portuguese": "pt-BR",
    "russian": "ru", "polish": "pl", "dutch": "nl",
    "chinesesimplified": "zh-CN", "japanese": "ja", "korean": "ko",
}


def _setup_language_arg(argv):
    """The language code picked in the installer wizard, or '' when invalid.
    """
    if SETUP_LANGUAGE_FLAG in argv:
        index = argv.index(SETUP_LANGUAGE_FLAG)
        if index + 1 < len(argv):
            code = SETUP_LANGUAGE_ALIASES.get(argv[index + 1], argv[index + 1])
            if code in i18n.CODES:
                return code
    return ""


def _launch_command(argv):
    """The user's launch command: the setup-language pair is not one.

    The installer starts the app as `--setup-language turkish`; the bare
    value used to be read as a command, rejected as unknown, and the fresh
    install silently exited at the Finish page.
    """
    rest = list(argv)
    if SETUP_LANGUAGE_FLAG in rest:
        index = rest.index(SETUP_LANGUAGE_FLAG)
        del rest[index:index + 2]
    args = [a for a in rest if not a.startswith("-")]
    return args[0] if args else ""


def _ask_first_run_language():
    """On a fresh install, ask when the installer language could not be carried
    over: a code or '' (cancelled)."""
    from PyQt6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox,
                                 QLabel, QVBoxLayout)
    dialog = QDialog()
    dialog.setWindowTitle("WordArc")
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel("Choose your language / Dilinizi seçin"))
    combo = QComboBox(dialog)
    for code, label in i18n.LANGUAGES:
        combo.addItem(label, code)
    layout.addWidget(combo)
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return ""
    return combo.currentData() or ""


def _apply_first_run_language(conf, setup_lang):
    """Choose a language only for a profile with no saved settings."""
    if not conf.fresh:
        return
    chosen = setup_lang or _ask_first_run_language()
    if not chosen:
        return
    conf["ui_language"] = chosen
    conf["ui_language_explicit"] = True
    i18n.set_language(chosen)
    try:
        conf.save()
    except OSError:
        logging.getLogger("wordarc.startup").warning(
            "first-run language could not be persisted")


def ensure_startup_registration(conf):
    """Create the Windows Run entry once when the setting says 'on'.

    Use the saved choice when it could be read. An existing entry is left
    untouched, and a damaged profile must not apply the default to Windows.
    """
    if getattr(conf, "settings_write_blocked", False) is True or not conf["start_with_windows"]:
        return False
    try:
        if startup.is_enabled():
            return False
        startup.set_enabled(True)
    except startup.StartupError as exc:
        logging.getLogger("wordarc.startup").warning(
            "Windows startup registration failed: %s", exc)
        return False
    return True


def _schedule_update_cleanup():
    from brand import installation_root
    root = installation_root()
    if root is None:
        return
    from update_session_cleanup import (
        LEGACY_RELEASE_DIGESTS, prune_completed_session_helpers, prune_legacy_supervisor_cache,
    )

    def cleanup():
        logger = logging.getLogger("wordarc.startup")
        try:
            removed = prune_completed_session_helpers(cfg.DATA_DIR, legacy_digests=LEGACY_RELEASE_DIGESTS)
            if removed:
                logger.info("Removed %d obsolete update supervisors", removed)
            if prune_legacy_supervisor_cache(cfg.DATA_DIR, root / "helpers"):
                logger.info("Removed the obsolete update supervisor cache")
        except OSError:
            logger.warning("Could not prune old update supervisors", exc_info=True)

    threading.Thread(target=cleanup, name="wordarc-update-cleanup", daemon=True).start()


def main():
    if "--engine-scan-check" in sys.argv:
        from engine_scan_diagnostic import run
        return run(sys.argv[sys.argv.index("--engine-scan-check") + 1:])
    if "--update-check" in sys.argv:
        from update_diagnostic import run
        return run(sys.argv[sys.argv.index("--update-check") + 1:])
    if "--local-stt-check" in sys.argv:
        from local_stt_diagnostic import run
        return run(sys.argv[sys.argv.index("--local-stt-check") + 1:])
    startup_timer = QElapsedTimer()
    startup_timer.start()
    # Windows otherwise labels source-mode launches as pythonw.exe and shows
    # Python's icon in the taskbar even though Qt has a WordArc window icon.
    set_windows_app_id()
    try:
        migration = brand_migration.MigrationResult()
        if cfg.PORTABLE_ROOT is None:
            migration = brand_migration.migrate(
                cfg.LEGACY_CONFIG_DIR, cfg.CONFIG_DIR,
                cfg.LEGACY_DATA_DIR, cfg.DATA_DIR,
            )
    except Exception as exc:
        # This runs before diagnostics.setup(), so anything that gets past the
        # migration leaves a start with no window and no log to say why. The
        # warning travels with the result and is logged below.
        migration = brand_migration.MigrationResult(
            warnings=(f"migration failed: {type(exc).__name__}",))
    diagnostics.setup()
    logging.getLogger("wordarc.startup").info(
        "starting WordArc v%s (%s) argv=%r", BRAND.version,
        "frozen" if getattr(sys, "frozen", False) else "source",
        sys.argv[1:])
    try:
        startup.ensure_current_command()
    except startup.StartupError as exc:
        logging.getLogger("wordarc.startup").warning("%s", exc)
    migration_log = logging.getLogger("wordarc.migration")
    if migration.copied_files or migration.credential_migrated:
        migration_log.info("legacy migration completed: files=%d credential=%s",
                           migration.copied_files, migration.credential_migrated)
    for warning in migration.warnings:
        migration_log.warning("legacy migration: %s", warning)
    # Support quick version check
    if "--version" in sys.argv:
        print(f"WordArc version {BRAND.version}")
        return 0
    command = _launch_command(sys.argv[1:])
    restarted = RESTART_FLAG in sys.argv
    if restarted:
        # A replacement booting while the old instance quits: never hand a
        # command to it, and never replay a stale launch command — boot
        # normally instead.
        command = ""


    if command and command not in ("toggle", "cancel", "settings", "restart",
                                   "quit", "start", "stop", "background",
                                   "ask", "ask-reset",
                                   "ask-cancel", "meeting", "meeting-cancel"):
        print(__doc__)
        return 2

    app = QApplication(sys.argv)
    app.setApplicationName(BRAND.name)
    app.setApplicationDisplayName(BRAND.name)
    app.setOrganizationName(BRAND.name)
    app.setDesktopFileName(BRAND.slug)
    app.setWindowIcon(brand_icon())
    app.setQuitOnLastWindowClosed(False)

    # No command and an instance already running: bring its settings forward.
    # A restarted replacement skips this: the old instance is still quitting,
    # and handing it a command would make the child exit instead of booting.
    if not restarted and send_command(command or "settings"):
        return 0

    if command in ("cancel", "quit", "stop", "restart", "meeting-cancel",
                   "ask", "ask-reset", "ask-cancel"):
        return 0

    # Losing the mutex means another launch got here first, so stand down.
    if not _acquire_instance_mutex():
        return 0

    splash = _startup_splash(app)
    if getattr(sys, "frozen", False) and cfg.PORTABLE_ROOT is None:
        from update import prime_supervisor_cache
        prime_supervisor_cache()

    tray_available = QSystemTrayIcon.isSystemTrayAvailable()
    if not tray_available:
        print("wordarc: no system tray found, running anyway")

    conf = cfg.Config()
    conf.ensure_backup()
    _apply_first_run_language(conf, _setup_language_arg(sys.argv))
    ensure_startup_registration(conf)
    # Device discovery can wait on a GPU driver for tens of seconds. Settings
    # resolves it in a worker; startup must not probe on the GUI thread.
    logging.getLogger("wordarc.startup").info(
        "speech engine=%s device preference=%s (discovery deferred)",
        conf.get("transcribe_engine"), conf.get("local_stt_device") or "auto")
    install_qt_translator(app, i18n.language())
    theme.ThemeManager.apply(conf["theme_mode"], app)
    wordarc = WordArc(app, conf)
    # RestartManager (silent updates) and OS shutdown ask through the session
    # manager: answer with a real quit, never a tray-hide, or the exe stays
    # locked and the update aborts.
    app.commitDataRequest.connect(wordarc._session_end)

    servers = []
    for server_name in SERVER_NAMES:
        server = QLocalServer()
        server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        QLocalServer.removeServer(server_name)
        if server.listen(server_name):
            servers.append(server)
        else:
            print(f"wordarc: could not open the IPC socket: {server.errorString()}")

    def on_connection(server):
        conn = server.nextPendingConnection()
        if conn is None:
            return

        def read():
            payload = bytes(conn.readAll()).decode("utf-8", "replace").strip()
            handler = {
                "toggle": wordarc.toggle,
                "start": wordarc.start,
                "stop": wordarc.stop,
                "cancel": wordarc.cancel,
                "meeting": wordarc.toggle_meeting,
                "meeting-cancel": wordarc.cancel_meeting,
                "settings": wordarc.open_settings,
                "restart": wordarc.restart,
                "quit": app.quit,
            }.get(payload)
            if handler:
                handler()
            conn.disconnectFromServer()

        conn.readyRead.connect(read)
        conn.disconnected.connect(conn.deleteLater)

    for server in servers:
        server.newConnection.connect(lambda server=server: on_connection(server))
    app.aboutToQuit.connect(wordarc.shutdown)

    # No key for the chosen transcription provider means nothing can work yet,
    # so the settings window is the only useful thing to open.
    if _should_open_settings(command, bool(wordarc.conf.gemini_keys()),
                             tray_available):
        wordarc.open_settings()
    elif command == "toggle":
        QTimer.singleShot(0, wordarc.toggle)
    elif command == "meeting":
        QTimer.singleShot(0, wordarc.toggle_meeting)

    if splash is not None:
        splash.close()
    logging.getLogger("wordarc.startup").info(
        "UI ready in %d ms (excludes bundle extraction and imports)",
        startup_timer.elapsed())
    for argument in sys.argv[1:]:
        if argument.startswith("--update-session="):
            import update_protocol
            update_protocol.confirm_startup(argument.split("=", 1)[1], BRAND.version,
                                            sys.executable, cfg.DATA_DIR)
    _schedule_update_cleanup()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())


# Import compatibility for integrations that still reference verbatim.Verbatim.
Verbatim = WordArc
