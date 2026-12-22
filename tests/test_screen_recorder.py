"""Unit tests for multi-mode ScreenRecorder, FFmpeg command builder, and HUD."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import io
import pathlib
import tempfile
import unittest
from unittest import mock

from PyQt6.QtCore import QRect
from PyQt6.QtWidgets import QApplication

import screen_recorder
import window_targets


def _sample_monitors():
    return [
        window_targets.MonitorTarget(0, "DISPLAY1", 0, 0, 1920, 1080, 1.0, True, QRect(0, 0, 1920, 1080)),
        window_targets.MonitorTarget(1, "DISPLAY2", 1920, 0, 2560, 1440, 1.0, False, QRect(1920, 0, 2560, 1440)),
    ]


class TestScreenRecorder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_even_dim_rounds_down_to_even_and_clamps_minimum_two(self):
        self.assertEqual(screen_recorder.even_dim(0), 2)
        self.assertEqual(screen_recorder.even_dim(1), 2)
        self.assertEqual(screen_recorder.even_dim(1919), 1918)
        self.assertEqual(screen_recorder.even_dim(1080), 1080)

    def test_build_ffmpeg_commands_single_screen_ddagrab_and_gdigrab(self):
        mons = _sample_monitors()
        dda_cmds = screen_recorder.build_ffmpeg_commands(
            "ffmpeg", "screen", ["out.mp4"],
            fps=60, output_format="mp4", draw_cursor=True,
            monitors=mons, monitor_index=1, use_ddagrab=True,
        )
        self.assertEqual(len(dda_cmds), 1)
        self.assertIn("ddagrab=output_idx=1:framerate=60:draw_mouse=1", " ".join(dda_cmds[0]))

        gdi_cmds = screen_recorder.build_ffmpeg_commands(
            "ffmpeg", "screen", ["out.mp4"],
            fps=30, output_format="mkv", draw_cursor=False,
            monitors=mons, monitor_index=1, use_ddagrab=False,
        )
        joined = " ".join(gdi_cmds[0])
        self.assertIn("-offset_x 1920 -offset_y 0", joined)
        self.assertIn("-video_size 2560x1440", joined)
        self.assertIn("-draw_mouse 0", joined)

    def test_build_ffmpeg_commands_dual_screen_layouts(self):
        mons = _sample_monitors()
        sbs = screen_recorder.build_ffmpeg_commands(
            "ffmpeg", "dual_screen", ["sbs.mp4"],
            monitors=mons, dual_layout="side_by_side",
        )
        self.assertEqual(len(sbs), 1)
        self.assertIn("hstack=inputs=2", " ".join(sbs[0]))

        pip = screen_recorder.build_ffmpeg_commands(
            "ffmpeg", "dual_screen", ["pip.mp4"],
            monitors=mons, dual_layout="pip",
        )
        self.assertEqual(len(pip), 1)
        self.assertIn("overlay=W-w-20:H-h-20", " ".join(pip[0]))

        sep = screen_recorder.build_ffmpeg_commands(
            "ffmpeg", "dual_screen", ["left.mp4", "right.mp4"],
            monitors=mons, dual_layout="separate",
        )
        self.assertEqual(len(sep), 2)
        self.assertTrue(sep[0][-1].endswith("left.mp4"))
        self.assertTrue(sep[1][-1].endswith("right.mp4"))

    def test_build_ffmpeg_commands_window_tab_and_region(self):
        win_cmds = screen_recorder.build_ffmpeg_commands(
            "ffmpeg", "window", ["win.mp4"], hwnd=0x1234,
        )
        self.assertIn("hwnd=0x1234", " ".join(win_cmds[0]))

        tab_cmds = screen_recorder.build_ffmpeg_commands(
            "ffmpeg", "tab", ["tab.webm"], output_format="webm",
            region_rect=QRect(50, 121, 901, 603),
        )
        joined = " ".join(tab_cmds[0])
        self.assertIn("-offset_x 50 -offset_y 121 -video_size 900x602", joined)
        self.assertIn("libvpx", joined)

        reg_cmds = screen_recorder.build_ffmpeg_commands(
            "ffmpeg", "region", ["reg.mp4"], region_rect=QRect(10, 20, 301, 201),
        )
        self.assertIn("-video_size 300x200", " ".join(reg_cmds[0]))

    def test_explicit_capture_mode_does_not_fall_back_to_desktop(self):
        for mode in ("window", "tab", "region"):
            with self.subTest(mode=mode):
                with self.assertRaises(ValueError):
                    screen_recorder.build_ffmpeg_commands(
                        "ffmpeg", mode, ["out.mp4"], region_rect=QRect(0, 0, 1, 1),
                    )

    def test_start_rejects_closed_browser_before_using_cached_viewport(self):
        recorder = screen_recorder.ScreenRecorder()
        errors = []
        recorder.failed.connect(errors.append)
        with tempfile.TemporaryDirectory() as tmpdir, \
             mock.patch.object(screen_recorder.ffmpeg_path, "ffmpeg", return_value="ffmpeg"), \
             mock.patch.object(screen_recorder.window_targets, "focus_browser_tab", return_value=None), \
             mock.patch.object(recorder, "_launch_segment", return_value=False) as launch:
            self.assertFalse(recorder.start(
                mode="tab", hwnd=42, tab_title="Closed tab", monitors=[],
                region_rect=QRect(10, 20, 301, 201), output_dir=tmpdir,
            ))
        launch.assert_not_called()
        self.assertEqual(len(errors), 1)
        self.assertEqual(recorder.state, "idle")

    @staticmethod
    def _synchronous_thread(*, target, args, **_kwargs):
        return mock.Mock(start=lambda: target(*args))

    def _recording_with_completed_segment(self, root):
        recorder = screen_recorder.ScreenRecorder()
        workdir = root / "scratch"
        workdir.mkdir()
        segment = workdir / "seg_000_s0.mp4"
        segment.write_bytes(b"partial footage")
        recorder._workdir = str(workdir)
        recorder._segments_by_stream = [[str(segment)]]
        recorder._dest_paths = [str(root / "final.mp4")]
        recorder._params = {"exe": "ffmpeg", "output_format": "mp4"}
        recorder._set_state("recording")
        return recorder, segment

    def test_runtime_failure_keeps_prior_segments_and_reports_their_folder(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            recorder, segment = self._recording_with_completed_segment(pathlib.Path(tmpdir))
            recorder._procs = [mock.Mock(returncode=1, stderr=io.BytesIO(b"capture failed"))]
            errors = []
            recorder.failed.connect(errors.append)
            with mock.patch.object(screen_recorder.threading, "Thread", self._synchronous_thread):
                recorder._tick()
            self.assertEqual(recorder.state, "idle")
            self.assertEqual(segment.read_bytes(), b"partial footage")
            self.assertIn("capture failed", errors[0])
            self.assertIn(str(segment.parent), errors[0])

    def test_save_failure_keeps_segments_and_reports_their_folder(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            recorder, segment = self._recording_with_completed_segment(pathlib.Path(tmpdir))
            errors = []
            recorder.failed.connect(errors.append)
            with mock.patch.object(screen_recorder.threading, "Thread", self._synchronous_thread), \
                 mock.patch.object(screen_recorder, "_finalize_stream", side_effect=OSError("disk full")):
                recorder.stop()
            self.assertEqual(recorder.state, "idle")
            self.assertEqual(segment.read_bytes(), b"partial footage")
            self.assertIn("disk full", errors[0])
            self.assertIn(str(segment.parent), errors[0])

    def test_stop_wait_saves_video_without_overwriting_an_existing_capture(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = pathlib.Path(tmpdir)
            recorder, segment = self._recording_with_completed_segment(root)
            destination = root / "final.mp4"
            destination.write_bytes(b"previous capture")
            recorder.stop(wait=True)
            self.assertEqual(recorder.state, "idle")
            self.assertEqual(destination.read_bytes(), b"previous capture")
            self.assertEqual((root / "final_2.mp4").read_bytes(), b"partial footage")
            self.assertFalse(segment.parent.exists())

    def test_companion_audio_stops_on_calling_thread_before_video_waits(self):
        import threading

        with tempfile.TemporaryDirectory() as tmpdir:
            recorder, _segment = self._recording_with_completed_segment(pathlib.Path(tmpdir))
            sound = mock.Mock()
            sequence = []
            sound.stop.side_effect = lambda: sequence.append(("stop", threading.get_ident()))
            sound.wait_for_stop.side_effect = lambda **_: sequence.append(
                ("wait", threading.get_ident())) or True
            recorder._audio_rec = sound
            recorder.stop(wait=True)
            self.assertEqual([event for event, _thread in sequence], ["stop", "wait"])
            self.assertEqual(sequence[0][1], threading.get_ident())
            self.assertNotEqual(sequence[1][1], threading.get_ident())

    def test_failed_resume_still_saves_completed_video(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = pathlib.Path(tmpdir)
            recorder, _segment = self._recording_with_completed_segment(root)
            recorder._set_state("paused")
            with mock.patch.object(recorder, "_launch_segment", return_value=False):
                recorder.resume()
            recorder.stop(wait=True)
            self.assertEqual(recorder.state, "idle")
            self.assertEqual((root / "final.mp4").read_bytes(), b"partial footage")

    def test_visible_window_capture_does_not_require_foreground_permission(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            recorder = screen_recorder.ScreenRecorder()
            self.addCleanup(recorder.cancel)
            with mock.patch.object(screen_recorder.ffmpeg_path, "ffmpeg", return_value="ffmpeg"), \
                 mock.patch.object(screen_recorder.window_targets, "focus_window", return_value=False), \
                 mock.patch.object(screen_recorder.window_targets, "visible_window_rect",
                                   return_value=QRect(0, 0, 640, 480)), \
                 mock.patch.object(recorder, "_launch_segment", return_value=True):
                self.assertTrue(recorder.start(mode="window", hwnd=123, output_dir=tmpdir))
            self.assertEqual(recorder._params["hwnd"], 123)

    def test_audio_mux_failure_preserves_both_tracks_and_no_final_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            recorder, segment = self._recording_with_completed_segment(pathlib.Path(tmpdir))
            wav = segment.parent / "audio.wav"
            wav.write_bytes(b"0" * 100)
            recorder._audio_wav = str(wav)
            errors = []
            recorder.failed.connect(errors.append)
            with mock.patch.object(screen_recorder.threading, "Thread", self._synchronous_thread), \
                 mock.patch.object(screen_recorder.subprocess, "run", return_value=mock.Mock(
                     returncode=1, stderr="cannot mux audio", stdout="")):
                recorder.stop()
            self.assertEqual(segment.read_bytes(), b"partial footage")
            self.assertEqual(wav.read_bytes(), b"0" * 100)
            self.assertFalse((pathlib.Path(tmpdir) / "final.mp4").exists())
            self.assertIn("cannot mux audio", errors[0])
            self.assertIn(str(segment.parent), errors[0])

    def test_explicit_cancel_discards_segments(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            recorder, segment = self._recording_with_completed_segment(pathlib.Path(tmpdir))
            recorder.cancel()
            self.assertEqual(recorder.state, "idle")
            self.assertFalse(segment.parent.exists())

    def test_finalize_stream_concats_segments_and_muxes_audio(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = pathlib.Path(tmpdir)
            s1 = root / "seg_000.mp4"
            s2 = root / "seg_001.mp4"
            s1.write_bytes(b"v1")
            s2.write_bytes(b"v2")
            wav = root / "audio.wav"
            wav.write_bytes(b"0" * 100)
            dest = root / "final.mp4"

            calls = []

            def fake_run(cmd, **_kwargs):
                calls.append(cmd)
                pathlib.Path(cmd[-1]).write_bytes(b"muxed")
                return mock.Mock(returncode=0, stdout="", stderr="")

            with mock.patch.object(screen_recorder.subprocess, "run", side_effect=fake_run):
                out = screen_recorder._finalize_stream(
                    "ffmpeg", [str(s1), str(s2)], str(wav), str(dest), "mp4", tmpdir,
                )

            self.assertEqual(out, str(dest))
            self.assertEqual(len(calls), 2)
            self.assertIn("-f concat", " ".join(calls[0]))
            self.assertIn("aac", calls[1])
            self.assertIn("apad", calls[1])

    def test_recording_controls_share_corners_without_overlapping(self):
        from overlay import MARGIN
        audio = screen_recorder.ScreenRecordHud()
        video = screen_recorder.ScreenRecordHud()
        self.addCleanup(audio.close)
        self.addCleanup(video.close)
        video.stack_after(audio)
        video.show_recording("Video")
        default_position = video.pos()
        audio.show_recording("Sound")
        self.assertFalse(audio.geometry().intersects(video.geometry()))
        audio.hide()
        self.assertEqual(video.pos(), default_position)
        for corner in ("bottom-left", "top-left", "top-right", "bottom-right"):
            video.set_corner(corner)
            screen = video.screen()
            assert screen is not None
            area = screen.availableGeometry()
            self.assertEqual(video.x(), area.left() + MARGIN if "left" in corner else area.right() - video.width() - MARGIN)
            self.assertEqual(video.y(), area.top() + MARGIN if "top" in corner else area.bottom() - video.height() - MARGIN)
        events = []
        video.pause_requested.connect(lambda: events.append("pause"))
        video.stop_requested.connect(lambda: events.append("stop"))
        video._pause_btn.click()
        video._stop_btn.click()
        self.assertEqual(events, ["pause", "stop"])

    def test_screen_record_hud_formats_timer_pause_and_capture_exclusion(self):
        hud = screen_recorder.ScreenRecordHud()
        self.addCleanup(hud.deleteLater)
        with mock.patch.object(hud, "show"), \
             mock.patch.object(hud, "_exclude_from_capture") as excl:
            hud.show_recording("Dual screen")
        excl.assert_called_once()
        self.assertEqual(hud._mode_label.text(), "Dual screen")
        self.assertEqual(hud._timer_label.text(), "00:00")
        hud.set_seconds(75)
        self.assertEqual(hud._timer_label.text(), "01:15")
        hud.set_seconds(3665)
        self.assertEqual(hud._timer_label.text(), "1:01:05")
        hud.set_paused(True)
        self.assertTrue(hud._paused)

    def test_hud_buttons_render_visible_icons_under_app_theme(self):
        import theme
        from PyQt6.QtGui import QColor
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance()
        assert app is not None
        prev_mode = theme.ThemeManager.selected_mode
        try:
            for mode in (theme.ThemeMode.DARK, theme.ThemeMode.LIGHT):
                theme.ThemeManager.apply(mode, app)
                hud = screen_recorder.ScreenRecordHud()
                hud._apply_theme()
                hud.show_recording("Sound")
                app.processEvents()
                bg = QColor(theme.palette(mode).surface_alt)
                for paused in (False, True):
                    hud.set_paused(paused)
                    app.processEvents()
                    for btn in (hud._pause_btn, hud._stop_btn, hud._cancel_btn):
                        self.assertFalse(btn.icon().isNull())
                        img = btn.grab().toImage()
                        distinct = 0
                        for x in range(img.width()):
                            for y in range(img.height()):
                                c = img.pixelColor(x, y)
                                if (abs(c.red() - bg.red())
                                        + abs(c.green() - bg.green())
                                        + abs(c.blue() - bg.blue())) > 40:
                                    distinct += 1
                        self.assertGreater(distinct, 10, f"button {btn.objectName()} icon clipped in {mode} paused={paused}")
                hud.close()
                hud.deleteLater()
                app.processEvents()
        finally:
            theme.ThemeManager.apply(prev_mode, app)

    def test_hud_cancel_level_bar_and_countdown(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest

        hud = screen_recorder.ScreenRecordHud()
        self.addCleanup(hud.close)
        hud.show_recording("Sound", show_level=True)
        self.assertFalse(hud._level_bar.isHidden())
        hud.set_level(0.75)
        self.assertGreater(hud._level_bar._level, 0.5)
        hud.set_paused(True)
        hud.set_level(0.9)
        self.assertLess(hud._level_bar._level, 0.7)

        events = []
        hud.cancel_requested.connect(lambda: events.append("cancel"))
        hud._cancel_btn.click()
        self.assertEqual(events, ["cancel"])

        hud.show_recording("Video", show_level=False)
        self.assertTrue(hud._level_bar.isHidden())

        done = []
        cd = screen_recorder.ScreenRecordCountdown(2)
        cd.finished.connect(lambda: done.append("finished"))
        cd.cancelled.connect(lambda: done.append("cancelled"))
        cd._tick()
        self.assertEqual(cd._remaining, 1)
        cd._tick()
        self.assertEqual(done, ["finished"])

        cancelled = []
        cd2 = screen_recorder.ScreenRecordCountdown(3)
        cd2.cancelled.connect(lambda: cancelled.append("cancelled"))
        QTest.keyClick(cd2, Qt.Key.Key_Escape)
        self.assertEqual(cancelled, ["cancelled"])


if __name__ == "__main__":
    unittest.main()
