"""Unit tests for standalone AudioRecorder (mic, system, both, transcode)."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import array
import pathlib
import tempfile
import unittest
from unittest import mock
import wave

import numpy as np
from PyQt6.QtWidgets import QApplication

import audio_recorder


class _FakeStream:
    def __init__(self, cb):
        self.cb = cb
        self.started = False
        self.closed = False

    def start(self):
        self.started = True

    def stop(self):
        pass

    def close(self):
        self.closed = True


class TestAudioRecorder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_record_mic_pause_resume_and_save_wav(self):
        rec = audio_recorder.AudioRecorder()
        self.addCleanup(rec.deleteLater)
        stopped = []
        failed = []
        rec.stopped.connect(lambda p, d: stopped.append((p, d)))
        rec.failed.connect(failed.append)

        streams = []

        def open_stream(**kwargs):
            s = _FakeStream(kwargs["callback"])
            streams.append(s)
            return s

        with tempfile.TemporaryDirectory() as tmpdir, \
             mock.patch.object(audio_recorder.audio, "_match_input_device", return_value=None), \
             mock.patch.object(audio_recorder.audio, "_open_portaudio_stream", side_effect=open_stream):
            target = os.path.join(tmpdir, "take.wav")
            ok = rec.start(source="mic", output_format="wav", output_dir=tmpdir, target_path=target)
            self.assertTrue(ok)
            self.assertTrue(rec.active)

            chunk = np.full((320, 1), 1000, dtype=np.int16)
            streams[0].cb(chunk, 320, None, None)
            rec.pause()
            self.assertTrue(rec.paused)
            streams[0].cb(chunk, 320, None, None)  # ignored while paused
            rec.resume()
            self.assertFalse(rec.paused)
            streams[0].cb(chunk, 320, None, None)

            rec.stop(wait=True)
            self.app.processEvents()

            self.assertEqual(failed, [])
            self.assertEqual(len(stopped), 1)
            out_path, duration = stopped[0]
            self.assertEqual(out_path, target)
            self.assertAlmostEqual(duration, 640 / audio_recorder.audio.RATE, places=3)
            with wave.open(out_path, "rb") as w:
                self.assertEqual(w.getnchannels(), 1)
                self.assertEqual(w.getnframes(), 640)

    def test_record_both_channels_mixes_stereo_and_cancels_cleanly(self):
        rec = audio_recorder.AudioRecorder()
        self.addCleanup(rec.deleteLater)
        stopped = []
        rec.stopped.connect(lambda p, d: stopped.append((p, d)))
        streams = []

        def open_stream(**kwargs):
            s = _FakeStream(kwargs["callback"])
            streams.append(s)
            return s

        with tempfile.TemporaryDirectory() as tmpdir, \
             mock.patch.object(audio_recorder.audio, "_match_input_device", return_value=1), \
             mock.patch.object(audio_recorder.audio, "_match_loopback_device", return_value=2), \
             mock.patch.object(audio_recorder.audio, "_open_portaudio_stream", side_effect=open_stream):
            target = os.path.join(tmpdir, "stereo.wav")
            self.assertTrue(rec.start(source="both", system_target="loopback-1", output_format="wav", output_dir=tmpdir, target_path=target))
            left = np.full((160, 1), 500, dtype=np.int16)
            right = np.full((160, 1), -500, dtype=np.int16)
            streams[0].cb(left, 160, None, None)
            streams[1].cb(right, 160, None, None)
            rec.stop(wait=True)
            self.app.processEvents()

            with wave.open(target, "rb") as w:
                self.assertEqual(w.getnchannels(), 2)
                self.assertEqual(w.getnframes(), 160)
                pcm = array.array("h")
                pcm.frombytes(w.readframes(160))
                self.assertEqual(pcm[0], 500)
                self.assertEqual(pcm[1], -500)

            cancel_target = os.path.join(tmpdir, "cancelled.wav")
            self.assertTrue(rec.start(source="both", system_target="loopback-1", output_format="wav", output_dir=tmpdir, target_path=cancel_target))
            rec.cancel()
            rec.stop(wait=True)
            self.app.processEvents()
            self.assertFalse(os.path.exists(cancel_target))

    def test_transcode_wav_mp3_and_opus_invokes_ffmpeg(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src = pathlib.Path(tmpdir) / "in.wav"
            src.write_bytes(b"RIFFdemo")
            mp3 = pathlib.Path(tmpdir) / "out.mp3"
            opus = pathlib.Path(tmpdir) / "out.opus"

            def fake_run(cmd, **_kwargs):
                out_file = pathlib.Path(cmd[-1])
                out_file.write_bytes(b"encoded")
                return mock.Mock(returncode=0, stdout="", stderr="")

            with mock.patch.object(audio_recorder.ffmpeg_path, "ffmpeg", return_value="ffmpeg"), \
                 mock.patch.object(audio_recorder.subprocess, "run", side_effect=fake_run) as run_mock:
                audio_recorder.transcode_wav(str(src), str(mp3), "mp3")
                audio_recorder.transcode_wav(str(src), str(opus), "opus")

            self.assertEqual(run_mock.call_count, 2)
            self.assertIn("libmp3lame", run_mock.call_args_list[0].args[0])
            self.assertIn("libopus", run_mock.call_args_list[1].args[0])

    def test_list_recordings_sorts_newest_first(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = pathlib.Path(tmpdir)
            old_f = root / "audio_1.wav"
            new_f = root / "audio_2.mp3"
            other = root / "notes.txt"
            old_f.write_bytes(b"a")
            new_f.write_bytes(b"bb")
            other.write_text("ignore", encoding="utf-8")
            os.utime(old_f, (1000, 1000))
            os.utime(new_f, (2000, 2000))
            rows = audio_recorder.list_recordings(root)
            self.assertEqual([r["name"] for r in rows], ["audio_2.mp3", "audio_1.wav"])


if __name__ == "__main__":
    unittest.main()
