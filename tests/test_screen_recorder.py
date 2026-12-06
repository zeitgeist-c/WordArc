"""Unit tests for multi-mode ScreenRecorder, FFmpeg command builder, and HUD."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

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


if __name__ == "__main__":
    unittest.main()
