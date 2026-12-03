"""Release gates: the three behaviours that must never regress.

1. Live: a slice with no speech is skipped; a real connection or transfer
   error stays visible and names its slice.
2. A cut-off WAV is kept on disk but never listed as a complete recording.
3. The raw transcript is written before the optional cleanup runs, and a
   retry after a cleanup failure reuses it instead of transcribing again.

Synthetic audio only: no microphone, no loopback device, no network.
"""
import array
import os
import pathlib
import shutil
import struct
import tempfile
import unittest
import wave
from unittest import mock

import api
import livespeech
import meeting


def _write_stereo(path, seconds=1.0, rate=16000):
    frames = int(seconds * rate)
    samples = array.array("h")
    for _ in range(frames):
        samples.append(0)
        samples.append(0)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(samples.tobytes())


def _write_mono(path, seconds=1.0, rate=16000, level=1000):
    frames = int(seconds * rate)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes((array.array("h", [level]) * frames).tobytes())


def _truncate_wav(path, claimed_seconds, rate=16000):
    """Rewrite the header to promise claimed_seconds of audio.

    The data on disk stays as it was, so the file is exactly what a stop
    cut off mid-write leaves behind.
    """
    data_bytes = int(claimed_seconds * rate) * 2 * 2
    with open(str(path), "r+b") as handle:
        blob = bytearray(handle.read())
    struct.pack_into("<I", blob, 4, 36 + data_bytes)
    struct.pack_into("<I", blob, 40, data_bytes)
    with open(str(path), "wb") as handle:
        handle.write(bytes(blob))


class _FakeConf(dict):
    def meeting_hint(self):
        return ""

    def speaker_names(self):
        return ("Me", "Them")

    def gemini_keys(self):
        return ["k1"]

    def claim_api_slot(self, n_keys):
        return 0

    def record_api_success(self, used_slot, n_keys):
        pass

    def record_api_attempt(self, used_slot, n_keys):
        pass

    def meeting_prompt(self):
        return ""


def _conf(**overrides):
    base = {
        "meeting_model": "test-model", "meeting_reasoning": "",
        "meeting_cleanup": False, "meeting_keep_audio": False,
        "meeting_language": "", "language": "tr",
        "skip_silent": False, "transcribe_engine": "cloud",
        "live_transcription_mode": "smart",
    }
    base.update(overrides)
    return _FakeConf(base)


class _ScriptedSession:
    """A fake Live session: either answers, stays silent, or breaks."""

    def __init__(self, answer=None, error=None):
        self._answer = answer
        self._error = error

    def push(self, pcm):
        pass

    def finish(self):
        if isinstance(self._error, Exception):
            raise self._error
        if self._error is not None:
            raise livespeech.SilenceError(self._error or "No speech detected")
        return self._answer or ""

    def cancel(self):
        pass


class TestLiveSliceGates(unittest.TestCase):
    def test_silent_slice_skipped_speech_kept(self):
        workdir = tempfile.mkdtemp(prefix="wordarc-test-gate-")
        self.addCleanup(shutil.rmtree, workdir, True)
        path = os.path.join(workdir, "mine.wav")
        _write_mono(path, seconds=2.0)
        calls = []

        def factory(keys, mode):
            calls.append(True)
            if len(calls) == 1:
                return _ScriptedSession(error="")
            return _ScriptedSession(answer="hello there")

        out = meeting.transcribe_live_wav(
            path, 0.0, ["k1"], chunk_seconds=1.0, session_factory=factory)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0][0], 1.0)
        self.assertIn("hello", out[0][2])

    def test_connection_error_names_its_slice(self):
        workdir = tempfile.mkdtemp(prefix="wordarc-test-gate-")
        self.addCleanup(shutil.rmtree, workdir, True)
        path = os.path.join(workdir, "mine.wav")
        _write_mono(path, seconds=2.0)
        calls = []

        def factory(keys, mode):
            calls.append(True)
            if len(calls) == 2:
                return _ScriptedSession(
                    error=livespeech.LiveError("connection reset by peer"))
            return _ScriptedSession(answer="hello there")

        with self.assertRaises(api.ApiError) as ctx:
            meeting.transcribe_live_wav(
                path, 0.0, ["k1"], chunk_seconds=1.0, session_factory=factory)
        self.assertIn("2/2", str(ctx.exception))
        self.assertIn("connection reset", str(ctx.exception))

    def test_silence_is_a_silence_error_not_a_failure(self):
        quiet = livespeech.LiveSession(api_key="k")
        quiet.text = ""
        quiet.error = "No speech detected"
        quiet.silent = True
        with self.assertRaises(livespeech.SilenceError):
            quiet.finish()

        broken = livespeech.LiveSession(api_key="k")
        broken.text = ""
        broken.error = "connection reset by peer"
        broken.silent = False
        with self.assertRaises(livespeech.LiveError) as ctx:
            broken.finish()
        self.assertNotIsInstance(ctx.exception, livespeech.SilenceError)


class TestTruncatedRecordingGate(unittest.TestCase):
    def test_cut_off_wav_names_its_path(self):
        workdir = tempfile.mkdtemp(prefix="wordarc-test-gate-")
        self.addCleanup(shutil.rmtree, workdir, True)
        path = os.path.join(workdir, "rec.wav")
        _write_stereo(path, seconds=2.0)
        _truncate_wav(path, claimed_seconds=10.0)
        with self.assertRaises(OSError) as ctx:
            meeting.check_recording(path)
        self.assertIn(path, str(ctx.exception))
        self.assertTrue(os.path.exists(path))

    def test_whole_wav_still_passes(self):
        workdir = tempfile.mkdtemp(prefix="wordarc-test-gate-")
        self.addCleanup(shutil.rmtree, workdir, True)
        path = os.path.join(workdir, "rec.wav")
        _write_stereo(path, seconds=2.0)
        channels, frames, rate = meeting.check_recording(path)
        self.assertEqual((channels, rate), (2, 16000))
        self.assertGreater(frames, 0)

    def test_cut_off_recording_is_kept_but_never_listed(self):
        import wordarc
        controller = wordarc.WordArc.__new__(wordarc.WordArc)
        controller.meeting_base = "20260101-100000"
        controller.meetings = mock.Mock()
        controller.meetings.busy = False
        controller.meetings.run.return_value = True
        from operation import OperationController
        controller.meeting_operation = OperationController()
        controller.overlay = mock.Mock()
        controller.tray = mock.Mock()
        controller.settings_window = None
        controller._quitting = False
        workdir = tempfile.mkdtemp(prefix="wordarc-test-gate-")
        self.addCleanup(shutil.rmtree, workdir, True)
        path = os.path.join(workdir, "rec.wav")
        _write_stereo(path, seconds=2.0)
        _truncate_wav(path, claimed_seconds=10.0)
        failed = []
        with mock.patch.object(wordarc.WordArc, "_set_meeting_state"), \
             mock.patch.object(wordarc.WordArc, "_on_meeting_failed",
                               side_effect=lambda b, e: failed.append((b, e))), \
             mock.patch.object(wordarc.cfg, "save_meeting") as save:
            controller._on_meeting_recorded(path, 2.0)
        save.assert_not_called()
        controller.meetings.run.assert_not_called()
        self.assertEqual(len(failed), 1)
        self.assertIn(path, failed[0][1])
        self.assertTrue(os.path.exists(path))


class TestTranscriptBeforeCleanupGate(unittest.TestCase):
    def _pipeline(self, updates, client, **conf_overrides):
        conf = _conf(meeting_cleanup=True, **conf_overrides)
        conf.meeting_prompt = lambda: ""
        pipe = meeting.MeetingPipeline(conf)
        self._patches = [
            mock.patch.object(meeting.api, "GeminiClient", return_value=client),
            mock.patch.object(meeting.cfg, "update_meeting",
                              side_effect=lambda base, **kw: updates.append(kw)),
        ]
        return pipe

    def test_cleanup_failure_keeps_the_raw_transcript(self):
        workdir = tempfile.mkdtemp(prefix="wordarc-test-gate-")
        self.addCleanup(shutil.rmtree, workdir, True)
        doc = pathlib.Path(workdir) / "doc.md"
        wav = pathlib.Path(workdir) / "rec.wav"
        _write_stereo(str(wav))
        paths = (doc, wav)
        updates = []
        client = mock.Mock()
        client.active_slot = 0
        pipe = self._pipeline(updates, client)
        raw = "[00:00] Me: raw words before cleanup"
        for patch in self._patches:
            patch.start()
            self.addCleanup(patch.stop)
        with mock.patch.object(meeting.cfg, "meeting_paths", return_value=paths), \
             mock.patch.object(meeting.MeetingPipeline, "_transcribe",
                               return_value=raw), \
             mock.patch.object(meeting.MeetingPipeline, "_cleanup",
                               side_effect=api.ApiError("scrub failed")):
            pipe._work({"base": "2026-01-01-1200", "status": ""})
        on_disk = doc.read_text(encoding="utf-8")
        self.assertIn("raw words before cleanup", on_disk)
        self.assertIn(meeting.TRANSCRIPT_MARKER, on_disk)
        self.assertEqual(updates[-1].get("status"), "transcribed")
        self.assertIn("scrub failed", updates[-1].get("error", ""))
        self.assertTrue(wav.exists())

    def test_retry_after_cleanup_failure_reuses_the_transcript(self):
        workdir = tempfile.mkdtemp(prefix="wordarc-test-gate-")
        self.addCleanup(shutil.rmtree, workdir, True)
        doc = pathlib.Path(workdir) / "doc.md"
        wav = pathlib.Path(workdir) / "rec.wav"
        _write_stereo(str(wav))
        raw = "[00:00] Me: raw words before cleanup"
        doc.write_text(
            "# Meeting\n\n---\n\n" + meeting.TRANSCRIPT_MARKER +
            "\n## Transcript\n\n" + raw + "\n", encoding="utf-8")
        paths = (doc, wav)
        updates = []
        client = mock.Mock()
        client.active_slot = 0
        client.cleanup.return_value = "# Title\nminutes body"
        pipe = self._pipeline(updates, client)
        for patch in self._patches:
            patch.start()
            self.addCleanup(patch.stop)
        with mock.patch.object(meeting.cfg, "meeting_paths", return_value=paths), \
             mock.patch.object(meeting.MeetingPipeline, "_transcribe") as tr, \
             mock.patch.object(meeting.MeetingPipeline, "_cleanup",
                               return_value="[00:00] Me: clean words") as cl:
            pipe._work({"base": "2026-01-01-1200", "status": "transcribed"})
        tr.assert_not_called()
        cl.assert_called_once()
        self.assertEqual(cl.call_args[0][1], raw)
        on_disk = doc.read_text(encoding="utf-8")
        self.assertIn("clean words", on_disk)
        self.assertNotIn("raw words before cleanup", on_disk)
        self.assertEqual(updates[-1].get("status"), "done")
        self.assertTrue(wav.exists())


if __name__ == "__main__":
    unittest.main()


class TestPartialTextThenDropGate(unittest.TestCase):
    """A slice that yields text and then loses the connection is not done."""

    def test_partial_text_with_drop_raises_not_returns(self):
        session = livespeech.LiveSession(api_key="k")
        session.text = "partial words"
        session.error = "connection reset by peer"
        session.broken = True
        session.silent = False
        with self.assertRaises(livespeech.LiveError) as ctx:
            session.finish()
        self.assertNotIsInstance(ctx.exception, livespeech.SilenceError)
        self.assertIn("connection reset", str(ctx.exception))

    def test_orderly_end_with_text_still_returns_text(self):
        session = livespeech.LiveSession(api_key="k")
        session.text = "words up to the limit"
        session.error = "Live transcription stops at 8 minutes."
        session.broken = False
        session.silent = False
        self.assertEqual(session.finish(), "words up to the limit")

    def test_dropped_slice_names_its_number(self):
        workdir = tempfile.mkdtemp(prefix="wordarc-test-gate-")
        self.addCleanup(shutil.rmtree, workdir, True)
        path = os.path.join(workdir, "mine.wav")
        _write_mono(path, seconds=2.0)

        def factory(keys, mode):
            broken = livespeech.LiveSession(api_key="k")
            broken.text = "partial words"
            broken.error = "connection reset by peer"
            broken.broken = True
            return broken

        with self.assertRaises(api.ApiError) as ctx:
            meeting.transcribe_live_wav(
                path, 0.0, ["k1"], chunk_seconds=1.0, session_factory=factory)
        self.assertIn("1/2", str(ctx.exception))
        self.assertIn("connection reset", str(ctx.exception))

    def test_dropped_live_slice_keeps_wav_for_retry(self):
        workdir = tempfile.mkdtemp(prefix="wordarc-test-gate-")
        self.addCleanup(shutil.rmtree, workdir, True)
        doc = pathlib.Path(workdir) / "doc.md"
        wav = pathlib.Path(workdir) / "rec.wav"
        _write_stereo(str(wav))
        paths = (doc, wav)
        updates = []
        conf = _conf(meeting_stt_engine="live")
        conf.meeting_prompt = lambda: ""
        pipe = meeting.MeetingPipeline(conf)
        client = mock.Mock()
        client.active_slot = 0
        patches = [
            mock.patch.object(meeting.api, "GeminiClient", return_value=client),
            mock.patch.object(meeting.cfg, "update_meeting",
                              side_effect=lambda base, **kw: updates.append(kw)),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        with mock.patch.object(meeting.cfg, "meeting_paths", return_value=paths), \
             mock.patch.object(meeting, "transcribe_live_wav",
                               side_effect=api.ApiError(
                                   "Live slice 2/4 failed: connection reset")):
            pipe._work({"base": "2026-01-01-1200", "status": ""})
        self.assertEqual(updates[-1].get("status"), "failed")
        self.assertIn("2/4", updates[-1].get("error", ""))
        self.assertTrue(wav.exists())
