"""Multi-mode screen recorder (screen, dual screen, window, tab, region)."""

from __future__ import annotations

from datetime import datetime
import logging
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from PyQt6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap, QPolygonF
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                             QWidget)

import audio_recorder
import config as cfg
import ffmpeg_path
import theme
import window_targets
from i18n import t

_log = logging.getLogger("wordarc.screen_recorder")

SCREEN_MODES = ("screen", "dual_screen", "window", "tab", "region")
DUAL_LAYOUTS = ("side_by_side", "separate", "pip")
VIDEO_FORMATS = ("mp4", "mkv", "webm")
FPS_OPTIONS = (24, 30, 60)

_WDA_EXCLUDEFROMCAPTURE = 0x00000011


def default_video_dir(conf=None) -> pathlib.Path:
    custom = str((conf or {}).get("screen_record_directory", "") or "").strip()
    root = pathlib.Path(custom) if custom else pathlib.Path(cfg.SCREEN_RECORDINGS_DIR)
    root.mkdir(parents=True, exist_ok=True)
    return root


def list_recordings(directory: str | os.PathLike | None = None) -> list[dict]:
    """Return recorded video files sorted newest first."""
    folder = pathlib.Path(directory) if directory else pathlib.Path(cfg.SCREEN_RECORDINGS_DIR)
    if not folder.is_dir():
        return []
    rows = []
    for entry in folder.iterdir():
        if not entry.is_file():
            continue
        if entry.suffix.lower() not in (".mp4", ".mkv", ".webm"):
            continue
        try:
            st = entry.stat()
        except OSError:
            continue
        rows.append({
            "path": str(entry),
            "name": entry.name,
            "size": st.st_size,
            "mtime": st.st_mtime,
        })
    rows.sort(key=lambda r: r["mtime"], reverse=True)
    return rows


def even_dim(value: int) -> int:
    """Round down to an even >= 2 integer required by yuv420p encoders."""
    return max(2, int(value) & ~1)


def codec_args(output_format: str) -> list[str]:
    fmt = (output_format or "mp4").lower()
    if fmt == "webm":
        return ["-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "6", "-crf", "30", "-b:v", "0", "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p"]


def audio_codec_args(output_format: str) -> list[str]:
    fmt = (output_format or "mp4").lower()
    if fmt == "webm":
        return ["-c:a", "libopus", "-b:a", "128k"]
    return ["-c:a", "aac", "-b:a", "160k"]


def _gdigrab_region_input(x: int, y: int, width: int, height: int, fps: int, draw_cursor: bool) -> list[str]:
    return [
        "-f", "gdigrab",
        "-framerate", str(fps),
        "-draw_mouse", "1" if draw_cursor else "0",
        "-offset_x", str(int(x)),
        "-offset_y", str(int(y)),
        "-video_size", f"{even_dim(width)}x{even_dim(height)}",
        "-i", "desktop",
    ]


def _usable_region(rect: QRect | None) -> bool:
    return rect is not None and rect.width() >= 2 and rect.height() >= 2


def build_ffmpeg_commands(
    exe: str,
    mode: str,
    output_paths: list[str],
    *,
    fps: int = 30,
    output_format: str = "mp4",
    draw_cursor: bool = True,
    monitors: list[window_targets.MonitorTarget] | None = None,
    monitor_index: int = 0,
    dual_layout: str = "side_by_side",
    dual_indices: tuple[int, int] = (0, 1),
    hwnd: int = 0,
    region_rect: QRect | None = None,
    use_ddagrab: bool = False,
) -> list[list[str]]:
    """Build one or two FFmpeg CLI commands for a recording segment."""
    fps = int(fps) if int(fps) in FPS_OPTIONS else 30
    fmt = (output_format or "mp4").lower()
    if fmt not in VIDEO_FORMATS:
        fmt = "mp4"
    v_codec = codec_args(fmt)
    common_head = [exe, "-y", "-hide_banner", "-loglevel", "error"]
    monitors = list(monitors or [])

    if mode == "screen":
        m = monitors[monitor_index] if 0 <= monitor_index < len(monitors) else (monitors[0] if monitors else None)
        if use_ddagrab and m is not None:
            src = [
                "-filter_complex",
                f"ddagrab=output_idx={m.index}:framerate={fps}:draw_mouse={1 if draw_cursor else 0},"
                "hwdownload,format=bgra,scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p[v]",
                "-map", "[v]",
            ]
            return [[*common_head, *src, *v_codec, output_paths[0]]]
        if m is not None:
            inp = _gdigrab_region_input(m.x, m.y, m.width, m.height, fps, draw_cursor)
        else:
            inp = ["-f", "gdigrab", "-framerate", str(fps), "-draw_mouse", "1" if draw_cursor else "0", "-i", "desktop"]
        return [[*common_head, *inp, "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", *v_codec, output_paths[0]]]

    if mode == "dual_screen":
        if len(monitors) < 2:
            # Fall back cleanly to single screen if only 1 monitor is present.
            return build_ffmpeg_commands(
                exe, "screen", output_paths[:1],
                fps=fps, output_format=fmt, draw_cursor=draw_cursor,
                monitors=monitors, monitor_index=0, use_ddagrab=False,
            )
        i1, i2 = dual_indices
        m1 = monitors[i1] if 0 <= i1 < len(monitors) else monitors[0]
        m2 = monitors[i2] if 0 <= i2 < len(monitors) else monitors[1]
        if dual_layout == "separate":
            cmds = []
            for idx, m in enumerate((m1, m2)):
                out = output_paths[idx] if idx < len(output_paths) else output_paths[0]
                inp = _gdigrab_region_input(m.x, m.y, m.width, m.height, fps, draw_cursor)
                cmds.append([*common_head, *inp, "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", *v_codec, out])
            return cmds
        inp1 = _gdigrab_region_input(m1.x, m1.y, m1.width, m1.height, fps, draw_cursor)
        inp2 = _gdigrab_region_input(m2.x, m2.y, m2.width, m2.height, fps, draw_cursor)
        if dual_layout == "pip":
            pip_w = even_dim(max(160, round(m1.width * 0.25)))
            fg = (
                f"[1:v]scale={pip_w}:-2[pip];"
                f"[0:v][pip]overlay=W-w-20:H-h-20,scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p[v]"
            )
            return [[*common_head, *inp1, *inp2, "-filter_complex", fg, "-map", "[v]", *v_codec, output_paths[0]]]
        # Default: side_by_side
        target_h = even_dim(m1.height)
        fg = (
            f"[0:v]scale=-2:{target_h}[v0];"
            f"[1:v]scale=-2:{target_h}[v1];"
            "[v0][v1]hstack=inputs=2,scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p[v]"
        )
        return [[*common_head, *inp1, *inp2, "-filter_complex", fg, "-map", "[v]", *v_codec, output_paths[0]]]

    if mode == "window":
        if hwnd:
            inp = [
                "-f", "gdigrab",
                "-framerate", str(fps),
                "-draw_mouse", "1" if draw_cursor else "0",
                "-i", f"hwnd=0x{int(hwnd):x}",
            ]
            return [[*common_head, *inp, "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", *v_codec, output_paths[0]]]
        if _usable_region(region_rect):
            inp = _gdigrab_region_input(region_rect.x(), region_rect.y(), region_rect.width(), region_rect.height(), fps, draw_cursor)
            return [[*common_head, *inp, *v_codec, output_paths[0]]]
        raise ValueError(t("No open windows found"))

    if mode in ("tab", "region"):
        if _usable_region(region_rect):
            inp = _gdigrab_region_input(
                region_rect.x(), region_rect.y(),
                region_rect.width(), region_rect.height(),
                fps, draw_cursor,
            )
            return [[*common_head, *inp, *v_codec, output_paths[0]]]
        if mode == "tab" and hwnd:
            inp = [
                "-f", "gdigrab",
                "-framerate", str(fps),
                "-draw_mouse", "1" if draw_cursor else "0",
                "-i", f"hwnd=0x{int(hwnd):x}",
            ]
            return [[*common_head, *inp, "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", *v_codec, output_paths[0]]]
        raise ValueError(t("No browser tabs found") if mode == "tab"
                         else t("No area selected yet."))

    inp = ["-f", "gdigrab", "-framerate", str(fps), "-draw_mouse", "1" if draw_cursor else "0", "-i", "desktop"]
    return [[*common_head, *inp, "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", *v_codec, output_paths[0]]]


def _stop_ffmpeg_process(proc: subprocess.Popen, timeout: float = 6.0) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is None:
            try:
                if proc.stdin is not None:
                    proc.stdin.write(b"q\n")
                    proc.stdin.flush()
            except Exception:
                pass
            try:
                proc.wait(timeout=timeout)
            except Exception:
                try:
                    proc.terminate()
                    proc.wait(timeout=2.0)
                except Exception:
                    try:
                        proc.kill()
                        proc.wait(timeout=1.0)
                    except Exception:
                        pass
    finally:
        for stream_name in ("stdin", "stdout", "stderr"):
            stream = getattr(proc, stream_name, None)
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
        stderr_file = getattr(proc, "_wordarc_stderr", None)
        if stderr_file is not None:
            try:
                stderr_file.close()
            except Exception:
                pass
            try:
                delattr(proc, "_wordarc_stderr")
            except Exception:
                pass


def _finalize_stream(
    exe: str,
    segments: list[str],
    audio_wav: str | None,
    dest_path: str,
    output_format: str,
    workdir: str,
) -> str:
    """Concatenate segments (if paused/resumed) and mux optional audio."""
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    valid_segments = [s for s in segments if os.path.isfile(s) and os.path.getsize(s) > 0]
    if not valid_segments:
        raise OSError(t("No video frames were captured."))

    if len(valid_segments) == 1:
        merged_video = valid_segments[0]
    else:
        concat_txt = os.path.join(workdir, "concat.txt")
        with open(concat_txt, "w", encoding="utf-8") as fh:
            for seg in valid_segments:
                escaped = seg.replace("'", "'\\''")
                fh.write(f"file '{escaped}'\n")
        merged_video = os.path.join(workdir, f"merged.{output_format}")
        proc = subprocess.run(
            [exe, "-y", "-hide_banner", "-loglevel", "error",
             "-f", "concat", "-safe", "0", "-i", concat_txt, "-c", "copy", merged_video],
            capture_output=True, encoding="utf-8", errors="replace",
            timeout=300, creationflags=creationflags,
        )
        if proc.returncode != 0 or not os.path.isfile(merged_video):
            raise OSError((proc.stderr or proc.stdout or f"concat exited {proc.returncode}").strip())

    if audio_wav and os.path.isfile(audio_wav) and os.path.getsize(audio_wav) > 44:
        muxed = os.path.join(workdir, f"muxed.{output_format}")
        cmd = [
            exe, "-y", "-hide_banner", "-loglevel", "error",
            "-i", merged_video, "-i", audio_wav,
            "-c:v", "copy", *audio_codec_args(output_format),
            # Pad shorter audio so the video sets the final duration.
            "-af", "apad", "-shortest", muxed,
        ]
        proc = subprocess.run(
            cmd, capture_output=True, encoding="utf-8", errors="replace",
            timeout=300, creationflags=creationflags,
        )
        if proc.returncode != 0 or not os.path.isfile(muxed) or not os.path.getsize(muxed):
            raise OSError((proc.stderr or proc.stdout or t("Screen recording stopped unexpectedly.")).strip())
        return audio_recorder.publish_recording(muxed, dest_path)
    return audio_recorder.publish_recording(merged_video, dest_path)


class ScreenRecorder(QObject):
    """Manage FFmpeg screen recording across 5 customizable capture modes."""

    state_changed = pyqtSignal(str)     # idle | recording | paused | saving
    elapsed = pyqtSignal(float)
    paused_changed = pyqtSignal(bool)
    stopped = pyqtSignal(list, float)   # saved_paths, duration_seconds
    failed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state = "idle"
        self._procs: list[subprocess.Popen] = []
        self._segments_by_stream: list[list[str]] = []
        self._workdir = ""
        self._dest_paths: list[str] = []
        self._audio_rec: audio_recorder.AudioRecorder | None = None
        self._audio_wav: str = ""
        self._finalizer: threading.Thread | None = None
        self._params: dict = {}
        self._segment_idx = 0
        self._elapsed_base = 0.0
        self._segment_started = 0.0
        self._ticker = QTimer(self)
        self._ticker.setInterval(250)
        self._ticker.timeout.connect(self._tick)

    @property
    def state(self) -> str:
        return self._state

    @property
    def active(self) -> bool:
        return self._state in ("recording", "paused")

    @property
    def paused(self) -> bool:
        return self._state == "paused"

    def elapsed_seconds(self) -> float:
        if self._state == "recording":
            return self._elapsed_base + max(0.0, time.monotonic() - self._segment_started)
        return self._elapsed_base

    def _set_state(self, value: str) -> None:
        self._state = value
        self.state_changed.emit(value)

    def _tick(self) -> None:
        if self._state == "recording":
            self.elapsed.emit(self.elapsed_seconds())
            for proc in list(self._procs):
                if proc.poll() is not None:
                    err = ""
                    stderr_file = getattr(proc, "_wordarc_stderr", None)
                    try:
                        if stderr_file is not None and callable(getattr(stderr_file, "seek", None)) and not isinstance(stderr_file, type(lambda: None)):
                            try:
                                stderr_file.flush()
                                stderr_file.seek(0)
                                err = stderr_file.read().decode("utf-8", "replace").strip()[-2000:]
                            except TypeError:
                                err = proc.stderr.read().decode("utf-8", "replace").strip() if proc.stderr else ""
                        elif proc.stderr:
                            err = proc.stderr.read().decode("utf-8", "replace").strip()
                    except Exception:
                        pass
                    self._begin_finalize(err or t("Screen recording stopped unexpectedly."))
                    return

    def start(
        self,
        *,
        mode: str = "screen",
        monitors: list[window_targets.MonitorTarget] | None = None,
        monitor_index: int = 0,
        dual_layout: str = "side_by_side",
        dual_indices: tuple[int, int] = (0, 1),
        hwnd: int = 0,
        tab_title: str = "",
        crop_tab: bool = True,
        region_rect: QRect | None = None,
        fps: int = 30,
        output_format: str = "mp4",
        draw_cursor: bool = True,
        include_mic: bool = False,
        include_system: bool = False,
        mic_target: str = "",
        system_target: str = "",
        output_dir: str | os.PathLike | None = None,
    ) -> bool:
        if self._state != "idle":
            return False
        try:
            exe = ffmpeg_path.ffmpeg()
        except FileNotFoundError as exc:
            self.failed.emit(str(exc))
            return False

        mode = mode if mode in SCREEN_MODES else "screen"
        fmt = (output_format or "mp4").lower()
        if fmt not in VIDEO_FORMATS:
            fmt = "mp4"
        dual_layout = dual_layout if dual_layout in DUAL_LAYOUTS else "side_by_side"
        monitors = monitors if monitors is not None else window_targets.list_monitors()

        if mode == "window":
            if not hwnd:
                self.failed.emit(t("No open windows found"))
                return False
            window_targets.focus_window(hwnd)
            if not _usable_region(window_targets.visible_window_rect(hwnd)):
                self.failed.emit(t("Selected window is no longer visible."))
                return False
        elif mode == "tab":
            if not hwnd:
                self.failed.emit(t("No browser tabs found"))
                return False
            window_rect = window_targets.focus_browser_tab(hwnd, tab_title)
            if not _usable_region(window_rect):
                self.failed.emit(t("Selected window is no longer visible."))
                return False
            if crop_tab:
                # The browser may have moved since the target list was built.
                region_rect = next((tab.viewport_rect for tab in window_targets.list_browser_tabs()
                                    if tab.hwnd == hwnd and tab.is_selected
                                    and (not tab_title or tab.tab_title == tab_title)), None)
                if region_rect is not None:
                    region_rect = region_rect.intersected(window_rect)
                if not _usable_region(region_rect):
                    self.failed.emit(t("No area selected yet."))
                    return False
            else:
                region_rect = None
        elif mode == "region" and not _usable_region(region_rect):
            self.failed.emit(t("No area selected yet."))
            return False

        try:
            folder = pathlib.Path(output_dir).expanduser().resolve() if output_dir else default_video_dir()
            folder.mkdir(parents=True, exist_ok=True)
            self._workdir = tempfile.mkdtemp(prefix="wordarc-vid-", dir=str(folder))
        except OSError as exc:
            self.failed.emit(t("Could not start screen recording: {error}", error=exc))
            return False
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        mode_tag = {
            "screen": "screen",
            "dual_screen": "dual",
            "window": "window",
            "tab": "tab",
            "region": "region",
        }.get(mode, "screen")

        if mode == "dual_screen" and dual_layout == "separate" and len(monitors) >= 2:
            self._dest_paths = [
                str(folder / f"video_{stamp}_{mode_tag}_1.{fmt}"),
                str(folder / f"video_{stamp}_{mode_tag}_2.{fmt}"),
            ]
            self._segments_by_stream = [[], []]
        else:
            self._dest_paths = [str(folder / f"video_{stamp}_{mode_tag}.{fmt}")]
            self._segments_by_stream = [[]]

        self._segment_idx = 0
        self._elapsed_base = 0.0
        self._params = {
            "exe": exe,
            "mode": mode,
            "monitors": monitors,
            "monitor_index": monitor_index,
            "dual_layout": dual_layout,
            "dual_indices": dual_indices,
            "hwnd": hwnd,
            "region_rect": region_rect,
            "fps": fps,
            "output_format": fmt,
            "draw_cursor": draw_cursor,
        }

        # Companion audio recording
        self._audio_rec = None
        self._audio_wav = ""
        if include_mic or include_system:
            src = "both" if (include_mic and include_system) else ("mic" if include_mic else "system")
            audio_dest = os.path.join(self._workdir, "audio.wav")
            rec = audio_recorder.AudioRecorder()
            rec.stopped.connect(self._on_audio_stopped, Qt.ConnectionType.DirectConnection)
            rec.failed.connect(self._on_audio_failed, Qt.ConnectionType.DirectConnection)
            if rec.start(
                source=src,
                mic_target=mic_target,
                system_target=system_target,
                output_format="wav",
                output_dir=self._workdir,
                target_path=audio_dest,
            ):
                self._audio_rec = rec
                self._audio_wav = audio_dest
            else:
                _log.warning("screen recorder companion audio unavailable; continuing with video only")

        if not self._launch_segment():
            if self._audio_rec is not None:
                self._audio_rec.cancel()
                self._audio_rec.wait_for_stop(timeout=2.0)
                self._audio_rec = None
            self._cleanup_workdir()
            return False

        self._segment_started = time.monotonic()
        self._set_state("recording")
        self.paused_changed.emit(False)
        self._ticker.start()
        return True

    def _on_audio_stopped(self, path: str, _dur: float) -> None:
        self._audio_wav = path

    def _on_audio_failed(self, msg: str) -> None:
        _log.warning("screen recorder audio failed: %s", msg)

    def _launch_segment(self) -> bool:
        p = self._params
        fmt = p["output_format"]
        seg_outputs = [
            os.path.join(self._workdir, f"seg_{self._segment_idx:03d}_s{idx}.{fmt}")
            for idx in range(len(self._segments_by_stream))
        ]
        # Prefer ddagrab for single screen if available, with automatic gdigrab fallback.
        try_dda = (p["mode"] == "screen" and sys.platform == "win32")
        cmds = build_ffmpeg_commands(
            p["exe"],
            p["mode"],
            seg_outputs,
            fps=p["fps"],
            output_format=fmt,
            draw_cursor=p["draw_cursor"],
            monitors=p["monitors"],
            monitor_index=p["monitor_index"],
            dual_layout=p["dual_layout"],
            dual_indices=p["dual_indices"],
            hwnd=p["hwnd"],
            region_rect=p["region_rect"],
            use_ddagrab=try_dda,
        )
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        procs: list[subprocess.Popen] = []

        def _spawn(cmd):
            err_log = tempfile.TemporaryFile()
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=err_log,
                    creationflags=creationflags,
                )
            except Exception:
                err_log.close()
                raise
            proc._wordarc_stderr = err_log
            return proc

        try:
            for cmd in cmds:
                procs.append(_spawn(cmd))
            if try_dda and procs:
                time.sleep(0.25)
                if procs[0].poll() is not None and procs[0].returncode != 0:
                    _log.info("ddagrab exited early; falling back to gdigrab")
                    for old_proc in procs:
                        _stop_ffmpeg_process(old_proc, timeout=1.0)
                    procs = []
                    cmds = build_ffmpeg_commands(
                        p["exe"], p["mode"], seg_outputs,
                        fps=p["fps"], output_format=fmt, draw_cursor=p["draw_cursor"],
                        monitors=p["monitors"], monitor_index=p["monitor_index"],
                        dual_layout=p["dual_layout"], dual_indices=p["dual_indices"],
                        hwnd=p["hwnd"], region_rect=p["region_rect"], use_ddagrab=False,
                    )
                    for cmd in cmds:
                        procs.append(_spawn(cmd))
        except Exception as exc:
            for proc in procs:
                _stop_ffmpeg_process(proc, timeout=1.0)
            self.failed.emit(t("Could not start screen recording: {error}", error=exc))
            return False

        self._procs = procs
        for idx, out in enumerate(seg_outputs):
            self._segments_by_stream[idx].append(out)
        self._segment_idx += 1
        return True

    def pause(self) -> None:
        if self._state != "recording":
            return
        self._elapsed_base += max(0.0, time.monotonic() - self._segment_started)
        self._ticker.stop()
        if self._audio_rec is not None:
            self._audio_rec.pause()
        procs, self._procs = self._procs, []
        for proc in procs:
            _stop_ffmpeg_process(proc)
        self._set_state("paused")
        self.paused_changed.emit(True)

    def resume(self) -> None:
        if self._state != "paused":
            return
        if not self._launch_segment():
            self._begin_finalize()
            return
        if self._audio_rec is not None:
            self._audio_rec.resume()
        self._segment_started = time.monotonic()
        self._set_state("recording")
        self.paused_changed.emit(False)
        self._ticker.start()

    def toggle_pause(self) -> None:
        if self._state == "paused":
            self.resume()
        elif self._state == "recording":
            self.pause()

    def cancel(self) -> None:
        if not self.active:
            return
        self._ticker.stop()
        procs, self._procs = self._procs, []
        for proc in procs:
            _stop_ffmpeg_process(proc, timeout=2.0)
        if self._audio_rec is not None:
            self._audio_rec.cancel()
            self._audio_rec.wait_for_stop(timeout=2.0)
            self._audio_rec = None
        self._cleanup_workdir()
        self._set_state("idle")

    def stop(self, *, wait: bool = False) -> None:
        self._begin_finalize()
        finalizer = self._finalizer
        if wait and finalizer is not None:
            finalizer.join(timeout=15.0)
            if finalizer.is_alive():
                _log.warning("Screen recording still saving on exit. Recovery folder: %s", self._workdir)

    def _begin_finalize(self, interruption: str = "") -> None:
        if not self.active:
            return
        total_dur = self.elapsed_seconds()
        self._ticker.stop()
        self._set_state("saving")
        procs, self._procs = self._procs, []
        audio_rec, self._audio_rec = self._audio_rec, None
        if audio_rec is not None:
            # AudioRecorder owns Qt timers on this thread. The worker only waits.
            audio_rec.stop()
        self._finalizer = threading.Thread(
            target=self._finalize_async,
            args=(procs, audio_rec, total_dur, interruption),
            daemon=True,
            name="wordarc-vid-finalize",
        )
        self._finalizer.start()

    def _finalize_async(
        self,
        procs: list[subprocess.Popen],
        audio_rec: audio_recorder.AudioRecorder | None,
        duration: float,
        interruption: str,
    ) -> None:
        try:
            for proc in procs:
                _stop_ffmpeg_process(proc)
            if audio_rec is not None and not audio_rec.wait_for_stop(timeout=10.0):
                raise OSError(t("Screen recording stopped unexpectedly."))
            if interruption:
                raise OSError(interruption)
            audio_wav = self._audio_wav if (self._audio_wav and os.path.isfile(self._audio_wav)) else None
            exe = self._params["exe"]
            fmt = self._params["output_format"]
            saved: list[str] = []
            for idx, segs in enumerate(self._segments_by_stream):
                dest = self._dest_paths[idx]
                out = _finalize_stream(exe, segs, audio_wav, dest, fmt, self._workdir)
                saved.append(out)
        except Exception as exc:
            message = str(exc)
            recovery_path = self._keep_failed_workdir()
            if recovery_path:
                message = f"{message}\n{t('Saved: {path}', path=recovery_path)}"
            _log.warning("screen recording finalize failed: %s", message)
            self._set_state("idle")
            self.failed.emit(message)
        else:
            self._cleanup_workdir()
            self._set_state("idle")
            self.stopped.emit(saved, duration)

    def _keep_failed_workdir(self) -> str:
        workdir = self._workdir
        if not workdir:
            return ""
        try:
            has_capture = any(file.is_file() and file.stat().st_size > 0
                              for file in pathlib.Path(workdir).iterdir()
                              if file.suffix in (".mp4", ".mkv", ".webm", ".wav"))
        except OSError:
            # Preserve files if their metadata cannot be checked safely.
            has_capture = True
        if has_capture:
            self._workdir = ""
            return workdir
        self._cleanup_workdir()
        return ""

    def _cleanup_workdir(self) -> None:
        wd, self._workdir = self._workdir, ""
        if wd:
            shutil.rmtree(wd, ignore_errors=True)


def _hud_icon(kind: str, color: str, size: int = 14) -> QIcon:
    """Draw crisp vector icons for the floating recording controls."""
    dpr = 2.0
    px = int(round(size * dpr))
    pixmap = QPixmap(px, px)
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    s = float(size)
    if kind == "pause":
        bar_w = s * 0.24
        bar_h = s * 0.72
        y = (s - bar_h) / 2.0
        gap = s * 0.20
        left = (s - (2 * bar_w + gap)) / 2.0
        painter.drawRoundedRect(QRectF(left, y, bar_w, bar_h), 1.2, 1.2)
        painter.drawRoundedRect(QRectF(left + bar_w + gap, y, bar_w, bar_h), 1.2, 1.2)
    elif kind == "resume":
        # Optical center offset slightly right so the triangle feels balanced.
        tri = QPolygonF([
            QPointF(s * 0.26, s * 0.16),
            QPointF(s * 0.84, s * 0.50),
            QPointF(s * 0.26, s * 0.84),
        ])
        painter.drawPolygon(tri)
    elif kind == "stop":
        side = s * 0.62
        off = (s - side) / 2.0
        painter.drawRoundedRect(QRectF(off, off, side, side), 2.0, 2.0)
    elif kind == "cancel":
        pen = QColor(color)
        from PyQt6.QtGui import QPen
        p = QPen(pen, 1.8)
        p.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(p)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        m = s * 0.26
        painter.drawLine(QPointF(m, m), QPointF(s - m, s - m))
        painter.drawLine(QPointF(s - m, m), QPointF(m, s - m))
    painter.end()
    return QIcon(pixmap)


class _HudLevelBar(QWidget):
    """Thin live audio level indicator for the floating audio recording HUD."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._level = 0.0
        self.setFixedSize(36, 6)

    def set_level(self, value: float) -> None:
        clamped = max(0.0, min(1.0, float(value)))
        self._level = max(clamped, self._level * 0.7)
        self.update()

    def reset(self) -> None:
        self._level = 0.0
        self.update()

    def paintEvent(self, _event) -> None:
        pal = theme.palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(0, 0, self.width(), self.height())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(pal.border))
        painter.drawRoundedRect(rect, 3, 3)
        if self._level > 0.02:
            fill_w = max(4.0, rect.width() * min(1.0, self._level ** 0.55))
            painter.setBrush(QColor(pal.violet))
            painter.drawRoundedRect(QRectF(0, 0, fill_w, rect.height()), 3, 3)
        painter.end()


class ScreenRecordCountdown(QWidget):
    """Optional 3-2-1 countdown overlay shown before screen recording begins."""

    finished = pyqtSignal()
    cancelled = pyqtSignal()

    def __init__(self, seconds: int = 3, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setFixedSize(136, 136)
        self._remaining = max(1, int(seconds))
        self._active = True
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

    def start(self) -> None:
        from PyQt6.QtGui import QCursor, QGuiApplication
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            self.move(
                area.center().x() - self.width() // 2,
                area.center().y() - self.height() // 2,
            )
        self.show()
        self.raise_()
        self.activateWindow()
        self._exclude_from_capture()
        self._timer.start()

    def cancel(self) -> None:
        if not self._active:
            return
        self._active = False
        self._timer.stop()
        self.hide()
        self.cancelled.emit()
        self.close()

    def _tick(self) -> None:
        if not self._active:
            return
        self._remaining -= 1
        if self._remaining <= 0:
            self._active = False
            self._timer.stop()
            self.hide()
            self.finished.emit()
            self.close()
        else:
            self.update()

    def _exclude_from_capture(self) -> None:
        if sys.platform != "win32":
            return
        try:
            import ctypes
            ctypes.windll.user32.SetWindowDisplayAffinity(int(self.winId()), _WDA_EXCLUDEFROMCAPTURE)
        except Exception:
            pass

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.cancel()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        self.cancel()
        event.accept()

    def paintEvent(self, _event) -> None:
        pal = theme.palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(4, 4, self.width() - 8, self.height() - 8)
        bg = QColor(pal.surface)
        bg.setAlpha(240)
        painter.setBrush(bg)
        painter.setPen(QColor(pal.violet))
        painter.drawEllipse(rect)
        font = painter.font()
        font.setPointSize(42)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(pal.text))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(self._remaining))
        painter.end()


class ScreenRecordHud(QWidget):
    """Shared audio/video controls, excluded from OS screen capture."""

    pause_requested = pyqtSignal()
    stop_requested = pyqtSignal()
    cancel_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._drag_offset: QPoint | None = None
        self._corner = "bottom-left"
        self._anchors = ()
        self._detached = False
        self._paused = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._pill = QFrame(self)
        self._pill.setObjectName("screenHudPill")
        row = QHBoxLayout(self._pill)
        row.setContentsMargins(14, 6, 7, 6)
        row.setSpacing(9)

        self._dot = QLabel("●")
        self._mode_label = QLabel(t("Screen recording"))
        self._level_bar = _HudLevelBar(self._pill)
        self._level_bar.hide()
        self._timer_label = QLabel("00:00")
        self._pause_btn = QPushButton()
        self._pause_btn.setObjectName("recordPause")
        self._pause_btn.clicked.connect(self.pause_requested.emit)
        self._stop_btn = QPushButton()
        self._stop_btn.setObjectName("recordStop")
        self._cancel_btn = QPushButton()
        self._cancel_btn.setObjectName("recordCancel")
        for button in (self._pause_btn, self._stop_btn, self._cancel_btn):
            button.setFixedSize(28, 28)
            button.setIconSize(QSize(14, 14))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._stop_btn.clicked.connect(self.stop_requested.emit)
        self._cancel_btn.clicked.connect(self.cancel_requested.emit)

        row.addWidget(self._dot)
        row.addWidget(self._mode_label)
        row.addWidget(self._level_bar)
        row.addWidget(self._timer_label)
        row.addWidget(self._pause_btn)
        row.addWidget(self._stop_btn)
        row.addWidget(self._cancel_btn)
        layout.addWidget(self._pill)
        self._apply_theme()

    def _apply_theme(self) -> None:
        pal = theme.palette()
        self._pill.setStyleSheet(
            f"QFrame#screenHudPill {{ background: {pal.surface}; border: 1px solid {pal.border}; border-radius: 20px; }}"
            f"QFrame#screenHudPill QLabel {{ background: transparent; color: {pal.text}; font-size: 14px; font-weight: 600; border: none; }}"
            f"QFrame#screenHudPill QPushButton {{ background: {pal.surface_alt}; color: {pal.text}; border: 1px solid {pal.border}; "
            f"border-radius: 14px; padding: 0; margin: 0; min-width: 0; min-height: 0; }}"
            f"QFrame#screenHudPill QPushButton:hover {{ background: {pal.hover}; border-color: {pal.violet}; }}"
            f"QFrame#screenHudPill QPushButton:pressed {{ background: {pal.selected}; border-color: {pal.primary}; }}"
            f"QFrame#screenHudPill QPushButton#recordStop:hover {{ background: {pal.hover}; border-color: {pal.danger}; }}"
            f"QFrame#screenHudPill QPushButton#recordStop:pressed {{ background: {pal.danger_fill}; border-color: {pal.danger_fill}; }}"
        )
        self._dot.setStyleSheet(f"color: {pal.warning if self._paused else pal.danger}; font-size: 13px; border: none; background: transparent;")
        self._pause_btn.setIcon(_hud_icon("resume" if self._paused else "pause", pal.violet))
        self._stop_btn.setIcon(_hud_icon("stop", pal.danger))
        self._cancel_btn.setIcon(_hud_icon("cancel", pal.muted))
        self._level_bar.update()

    def _exclude_from_capture(self) -> None:
        if sys.platform != "win32":
            return
        try:
            import ctypes
            ctypes.windll.user32.SetWindowDisplayAffinity(int(self.winId()), _WDA_EXCLUDEFROMCAPTURE)
        except Exception:
            pass

    def stack_after(self, *anchors):
        self._anchors = anchors
        for widget in anchors:
            widget.installEventFilter(self)

    def eventFilter(self, obj, event):
        if (obj in self._anchors and self.isVisible() and not self._detached
                and event.type() in (QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.Move, QEvent.Type.Resize)):
            self._place(self.screen())
        return super().eventFilter(obj, event)

    def set_corner(self, corner):
        if corner != self._corner:
            self._corner = corner
            self._detached = False
            if self.isVisible():
                self._place(self.screen())

    def _place(self, screen):
        from overlay import GAP, MARGIN
        if screen is None:
            return
        area = screen.availableGeometry()
        top = "top" in self._corner
        x = area.left() + MARGIN if "left" in self._corner else area.right() - self.width() - MARGIN
        y = area.top() + MARGIN if top else area.bottom() - self.height() - MARGIN
        rect = QRect(QPoint(x, y), self.size())
        for widget in self._anchors:
            if widget.isVisible() and rect.intersects(widget.frameGeometry()):
                edge = widget.frameGeometry()
                rect.moveTop(edge.bottom() + 1 + GAP if top else edge.top() - GAP - self.height())
        self.move(rect.topLeft())

    def show_recording(self, mode_label: str = "", *, show_level: bool = False) -> None:
        self._detached = False
        self.set_paused(False)
        self._mode_label.setText(mode_label or t("Screen recording"))
        self._level_bar.reset()
        self._level_bar.setVisible(bool(show_level))
        self._timer_label.setText("00:00")
        self._stop_btn.setToolTip(t("Stop"))
        self._stop_btn.setAccessibleName(t("Stop"))
        self._cancel_btn.setToolTip(t("Cancel"))
        self._cancel_btn.setAccessibleName(t("Cancel"))
        self.adjustSize()
        from PyQt6.QtGui import QCursor, QGuiApplication
        self._place(QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen())
        self.show()
        self._exclude_from_capture()

    def set_level(self, level: float) -> None:
        if self._level_bar.isVisible():
            self._level_bar.set_level(0.0 if self._paused else level)

    def set_seconds(self, seconds: float) -> None:
        mins, secs = divmod(max(0, int(seconds)), 60)
        hours, mins = divmod(mins, 60)
        if hours:
            self._timer_label.setText(f"{hours}:{mins:02d}:{secs:02d}")
        else:
            self._timer_label.setText(f"{mins:02d}:{secs:02d}")

    def set_paused(self, paused: bool) -> None:
        self._paused = bool(paused)
        label = t("Resume") if self._paused else t("Pause")
        self._pause_btn.setText("")
        self._pause_btn.setToolTip(label)
        self._pause_btn.setAccessibleName(label)
        self._apply_theme()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self._detached = True
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)
