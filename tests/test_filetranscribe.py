from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import wave
import api
import config as cfg
import filetranscribe


class TestConvertToWav(unittest.TestCase):
    def test_ffmpeg_converts_a_unicode_filename(self):
        try:
            filetranscribe.ffmpeg_path.ffmpeg()
        except FileNotFoundError:
            self.skipTest("FFmpeg is not available")

        with tempfile.TemporaryDirectory() as workdir:
            source = Path(workdir) / "Görüşme kaydı.wav"
            with wave.open(str(source), "wb") as wav:
                wav.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                wav.writeframes(b"\0" * 1600)

            with wave.open(filetranscribe._to_wav(str(source), workdir), "rb") as wav:
                self.assertEqual((wav.getnchannels(), wav.getsampwidth(), wav.getframerate()),
                                 (1, 2, 16000))
                self.assertEqual(wav.getnframes(), 1600)

    def test_ffmpeg_reports_unicode_and_replaces_invalid_diagnostic_bytes(self):
        diagnostic = "Kayıt okunamadı".encode("utf-8") + b"\xff"
        child = [sys.executable, "-c",
                 f"import sys; sys.stderr.buffer.write({diagnostic!r}); sys.exit(1)"]
        run_child = subprocess.run

        def fake_ffmpeg(_command, **kwargs):
            return run_child(child, **kwargs)

        with tempfile.TemporaryDirectory() as workdir, \
             mock.patch.object(filetranscribe.ffmpeg_path, "ffmpeg", return_value="ffmpeg"), \
             mock.patch.object(subprocess, "run", side_effect=fake_ffmpeg):
            with self.assertRaisesRegex(api.ApiError, "Kayıt okunamadı\ufffd"):
                filetranscribe._to_wav("Kayıt.mp4", workdir)


class TestTimestamps(unittest.TestCase):
    def test_format_timestamp_under_hour(self):
        self.assertEqual(filetranscribe.format_timestamp(75), "01:15")
    def test_format_timestamp_over_hour(self):
        self.assertEqual(filetranscribe.format_timestamp(3661), "1:01:01")
    def test_srt_timestamp(self):
        self.assertEqual(filetranscribe.srt_timestamp(3661.234),
                         "01:01:01,234")

class TestToSrt(unittest.TestCase):
    def test_to_srt_basic(self):
        text = "[00:00] Hello\n[00:03] World\n"
        segs = [(0.0, 3.0, "Hello"), (3.0, 6.0, "World")]
        srt = filetranscribe.to_srt(text, segs)
        self.assertIn("1\n00:00:00,000 --> 00:00:03,000\nHello", srt)
        self.assertIn("2\n00:00:03,000 --> 00:00:06,000\nWorld", srt)
    def test_to_srt_empty(self):
        self.assertEqual(filetranscribe.to_srt("", []), "")

    def test_cues_with_same_second_keep_distinct_timings_after_cleanup(self):
        text = "[00:01] First edited\n[00:01] Second edited\n"
        segs = [(1.05, 1.30, "First"), (1.65, 1.90, "Second")]
        srt = filetranscribe.to_srt(text, segs)
        self.assertEqual(srt, "1\n00:00:01,050 --> 00:00:01,300\nFirst edited\n\n"
                              "2\n00:00:01,650 --> 00:00:01,900\nSecond edited\n")

    def test_deleted_cue_does_not_shift_surviving_same_second_cue(self):
        segs = [(1.05, 1.30, "Removed"), (1.65, 1.90, "Kept")]
        srt = filetranscribe.to_srt("[00:01] Kept\n", segs)
        self.assertEqual(srt, "1\n00:00:01,650 --> 00:00:01,900\nKept\n")

class TestSplitText(unittest.TestCase):
    def test_short_text_single_block(self):
        self.assertEqual(filetranscribe.split_text("short", False), ["short"])
    def test_long_text_splits(self):
        text = "a" * 100 + "\n" + "b" * 100 + "\n" + "c" * 100
        blocks = filetranscribe.split_text(text, True)
        self.assertIsInstance(blocks, list)
        self.assertTrue(all(blocks))

class TestApiRotation(unittest.TestCase):
    def _run_file(self, conf, keys, client, do_cleanup=False):
        worker = filetranscribe.FileTranscriber(conf)
        finished, failures = [], []
        worker.finished.connect(lambda *args: finished.append(args))
        worker.failed.connect(lambda message: failures.append(message))
        created = {}
        def factory(api_keys, **kwargs):
            created.update(keys=list(api_keys), kwargs=kwargs)
            client.active_slot = kwargs.get("start_slot", 0)
            return client
        with mock.patch.object(filetranscribe, "_to_wav",
                               return_value="x.wav"), \
             mock.patch.object(filetranscribe, "split_wav",
                               return_value=[("c.wav", 0.0)]), \
             mock.patch.object(filetranscribe.localspeech, "transcribe_for",
                               return_value=[(0.0, 0.0, "hello")]), \
             mock.patch.object(filetranscribe, "wav_duration",
                               return_value=5.0), \
             mock.patch.object(filetranscribe.api, "GeminiClient",
                               side_effect=factory), \
             mock.patch.object(cfg.Config, "gemini_keys",
                               return_value=list(keys)), \
             mock.patch.object(cfg.Config, "save"):
            worker._work("input.mp3", False, do_cleanup)
        return created, finished, failures

    def _rotation_conf(self):
        conf = cfg.Config()
        conf.data.update({"language": "tr", "transcribe_prompt": "",
                          "transcribe_engine": "cloud",
                          "gemini_next_slot": 1, "gemini_last_used": []})
        return conf

    def test_file_run_starts_at_claimed_slot_and_records_success(self):
        client = mock.Mock()
        conf = self._rotation_conf()
        created, finished, failures = self._run_file(
            conf, ["k1", "k2"], client)
        self.assertEqual(created["kwargs"]["start_slot"], 1)
        self.assertEqual(len(finished), 1)
        self.assertEqual(failures, [])
        self.assertEqual(conf["gemini_next_slot"], 0)
        self.assertEqual(len(conf["gemini_last_used"]), 2)
        self.assertEqual(conf["gemini_last_used"][0], "")
        self.assertRegex(conf["gemini_last_used"][1], r"^\d{4}-\d{2}-\d{2}T")

    def test_local_file_run_without_cleanup_leaves_rotation_alone(self):
        client = mock.Mock()
        conf = self._rotation_conf()
        conf.data["transcribe_engine"] = "local"
        created, finished, failures = self._run_file(
            conf, ["k1", "k2"], client)
        self.assertEqual(len(finished), 1)
        self.assertEqual(failures, [])
        self.assertEqual(created["kwargs"]["start_slot"], 0)
        self.assertEqual(conf["gemini_next_slot"], 1)
        self.assertEqual(conf["gemini_last_used"], [])

    def test_failure_before_the_client_is_reported_not_raised(self):
        """ffmpeg or a broken WAV failed before ``client``/``uses_cloud`` existed.

        The handler read both, so the real error turned into UnboundLocalError
        on the worker thread: the window stayed on "Working…" with no message.
        """
        worker = filetranscribe.FileTranscriber(self._rotation_conf())
        failures, finished = [], []
        worker.failed.connect(failures.append)
        worker.finished.connect(lambda *args: finished.append(args))
        with mock.patch.object(filetranscribe, "_to_wav",
                               side_effect=api.ApiError("ffmpeg not found")):
            worker._work("input.mp3", False, False)
        self.assertEqual(failures, ["ffmpeg not found"])
        self.assertEqual(finished, [])

    def test_stop_while_last_chunk_returns_does_not_publish(self):
        conf = self._rotation_conf()
        worker = filetranscribe.FileTranscriber(conf)
        finished, progress = [], []
        worker.finished.connect(lambda *args: finished.append(args))
        worker.progress.connect(progress.append)

        def finish_chunk(*args, **kwargs):
            worker.stop()
            return [(0.0, 1.0, "late transcript")]

        with mock.patch.object(filetranscribe, "_to_wav", return_value="audio.wav"), \
             mock.patch.object(filetranscribe, "split_wav", return_value=[("audio.wav", 0.0)]), \
             mock.patch.object(filetranscribe, "wav_duration", return_value=1.0), \
             mock.patch.object(filetranscribe.localspeech, "transcribe_for",
                               side_effect=finish_chunk), \
             mock.patch.object(conf, "gemini_keys", return_value=["mock-key"]), \
             mock.patch.object(conf, "record_api_success") as record:
            worker._work("input.wav", False, False)

        self.assertEqual(finished, [])
        self.assertEqual(progress[-1], filetranscribe.t("Stopped."))
        record.assert_not_called()

if __name__ == "__main__":
    unittest.main()
