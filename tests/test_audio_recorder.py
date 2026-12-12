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

    def test_device_error_keeps_audio_already_captured(self):
        rec = audio_recorder.AudioRecorder()
        saved, errors = [], []
        rec.stopped.connect(lambda path, _duration: saved.append(path))
        rec.failed.connect(errors.append)
        with tempfile.TemporaryDirectory() as tmpdir, \
             mock.patch.object(audio_recorder.audio, "_match_input_device", return_value=None), \
             mock.patch.object(audio_recorder.audio, "_open_portaudio_stream",
                               side_effect=lambda **kw: _FakeStream(kw["callback"])):
            self.assertTrue(rec.start(output_dir=tmpdir))
            stream = rec._mic_stream
            pcm = np.full((320, 1), 1000, dtype=np.int16)
            stream.cb(pcm, 320, None, None)
            stream.cb(pcm, 320, None, True)
            rec.stop(wait=True)
            self.assertEqual(len(errors), 1)
            self.assertEqual(len(saved), 1)
            with wave.open(saved[0], "rb") as original:
                self.assertEqual(original.getnframes(), 320)

    def test_failed_conversion_leaves_existing_audio_and_keeps_original_wav(self):
        rec = audio_recorder.AudioRecorder()
        saved = []
        rec.stopped.connect(lambda path, _duration: saved.append(path))

        def partial_conversion(cmd, **_kwargs):
            pathlib.Path(cmd[-1]).write_bytes(b"partial mp3")
            return mock.Mock(returncode=1, stdout="", stderr="forced conversion failure")

        with tempfile.TemporaryDirectory() as tmpdir, \
             mock.patch.object(audio_recorder.audio, "_match_input_device", return_value=None), \
             mock.patch.object(audio_recorder.audio, "_open_portaudio_stream",
                               side_effect=lambda **kw: _FakeStream(kw["callback"])), \
             mock.patch.object(audio_recorder.ffmpeg_path, "ffmpeg", return_value="ffmpeg"), \
             mock.patch.object(audio_recorder.subprocess, "run", side_effect=partial_conversion):
            folder = pathlib.Path(tmpdir)
            mp3, original_wav = folder / "take.mp3", folder / "take.wav"
            mp3.write_bytes(b"original mp3")
            original_wav.write_bytes(b"original WAV")
            self.assertTrue(rec.start(target_path=str(mp3), output_format="mp3"))
            pcm = np.full((320, 1), 1000, dtype=np.int16)
            rec._mic_stream.cb(pcm, 320, None, None)
            rec.stop(wait=True)

            self.assertEqual(mp3.read_bytes(), b"original mp3")
            self.assertEqual(original_wav.read_bytes(), b"original WAV")
            recovered = folder / "take_2.wav"
            self.assertEqual(saved, [str(recovered)])
            self.assertEqual(set(folder.iterdir()), {mp3, original_wav, recovered})
            with wave.open(str(recovered), "rb") as result:
                self.assertEqual(result.getnframes(), 320)

    def test_generated_name_does_not_replace_existing_recording(self):
        rec = audio_recorder.AudioRecorder()
        saved = []
        rec.stopped.connect(lambda path, _duration: saved.append(path))
        with tempfile.TemporaryDirectory() as tmpdir, \
             mock.patch.object(audio_recorder.audio, "_match_input_device", return_value=None), \
             mock.patch.object(audio_recorder.audio, "_open_portaudio_stream",
                               side_effect=lambda **kw: _FakeStream(kw["callback"])), \
             mock.patch.object(audio_recorder, "datetime") as clock:
            clock.now.return_value.strftime.return_value = "fixed"
            existing = pathlib.Path(tmpdir) / "audio_fixed.wav"
            existing.write_bytes(b"previous recording")
            self.assertTrue(rec.start(output_dir=tmpdir))
            pcm = np.full((320, 1), 1000, dtype=np.int16)
            rec._mic_stream.cb(pcm, 320, None, None)
            rec.stop(wait=True)

            self.assertEqual(saved, [str(existing.with_name("audio_fixed_2.wav"))])
            self.assertEqual(existing.read_bytes(), b"previous recording")

    def test_invalid_save_folder_reports_start_error(self):
        rec = audio_recorder.AudioRecorder()
        errors = []
        rec.failed.connect(errors.append)
        with tempfile.TemporaryDirectory() as tmpdir:
            file = pathlib.Path(tmpdir) / "not-a-folder"
            file.touch()
            self.assertFalse(rec.start(output_dir=file))
            self.assertFalse(rec.active)
            self.assertEqual(len(errors), 1)
            self.assertIn(file.name, errors[0])

    def test_unavailable_destination_reports_recovery_path(self):
        rec = audio_recorder.AudioRecorder()
        errors = []
        rec.failed.connect(errors.append)
        with tempfile.TemporaryDirectory() as tmpdir, \
             mock.patch.object(audio_recorder.audio, "_match_input_device", return_value=None), \
             mock.patch.object(audio_recorder.audio, "_open_portaudio_stream",
                               side_effect=lambda **kw: _FakeStream(kw["callback"])), \
             mock.patch.object(audio_recorder, "publish_recording",
                               side_effect=PermissionError("destination denied")):
            self.assertTrue(rec.start(output_dir=tmpdir))
            pcm = np.full((320, 1), 1000, dtype=np.int16)
            rec._mic_stream.cb(pcm, 320, None, None)
            rec.stop(wait=True)

            recovered, = pathlib.Path(tmpdir).iterdir()
            self.assertEqual(len(errors), 1)
            self.assertIn(str(recovered), errors[0])
            self.assertIn("destination denied", errors[0])
            with wave.open(str(recovered), "rb") as result:
                self.assertEqual(result.getnframes(), 320)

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
