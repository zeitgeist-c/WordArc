"""Meeting engine choice, recording safety and the Live replay path.

Synthetic audio only: no microphone, no real loopback device, no network.
The Live sessions below are fakes standing in for the server; a run against
the real API needs a permitted key and is reported separately, never here.
"""
import array
import os
import pathlib
import shutil
import tempfile
import unittest
import wave
from unittest import mock

import api
import livespeech
import meeting
import operation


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


class _FakeConf(dict):
    def meeting_hint(self):
        return ""

    def speaker_names(self):
        return ("Me", "Them")

    def gemini_keys(self):
        return ["k1"]

    # --- rotation doubles (mirror Config.claim/record semantics) ---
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


class TestResolveEngine(unittest.TestCase):
    def test_follow_cloud_by_default(self):
        engine, fell_back = meeting.resolve_stt_engine(_conf())
        self.assertEqual((engine, fell_back), ("cloud", False))

    def test_follow_local(self):
        engine, fell_back = meeting.resolve_stt_engine(
            _conf(transcribe_engine="local"))
        self.assertEqual((engine, fell_back), ("local", False))

    def test_follow_live_falls_back_to_batch_and_says_so(self):
        engine, fell_back = meeting.resolve_stt_engine(
            _conf(transcribe_engine="live"))
        self.assertEqual((engine, fell_back), ("cloud", True))

    def test_explicit_local_wins_over_dictation_live(self):
        engine, fell_back = meeting.resolve_stt_engine(
            _conf(transcribe_engine="live", meeting_stt_engine="local"))
        self.assertEqual((engine, fell_back), ("local", False))

    def test_explicit_cloud_pins_engine(self):
        engine, fell_back = meeting.resolve_stt_engine(
            _conf(transcribe_engine="local", meeting_stt_engine="cloud"))
        self.assertEqual((engine, fell_back), ("cloud", False))


class TestForcedEngineView(unittest.TestCase):
    def test_view_forces_engine_without_touching_settings(self):
        conf = _conf(transcribe_engine="cloud")
        view = meeting._MeetingEngineConf(conf, "local")
        self.assertEqual(view.get("transcribe_engine"), "local")
        self.assertEqual(conf.get("transcribe_engine"), "cloud")
        self.assertEqual(view["language"], "tr")
        view["meeting_stt_engine"] = "local"
        self.assertEqual(conf["meeting_stt_engine"], "local")
        conf._cuda_failure = "boom"
        self.assertEqual(view._cuda_failure, "boom")

    def test_transcribe_uses_the_meeting_engine(self):
        seen = []

        def _fake_transcribe_for(conf, chunk_path, **kwargs):
            seen.append(conf.get("transcribe_engine"))
            name = os.path.basename(chunk_path)
            tag = "mine" if name.startswith("mine") else "theirs"
            return [(0.0, 0.0, f"{tag} words")]

        workdir = tempfile.mkdtemp(prefix="wordarc-test-engine-")
        self.addCleanup(shutil.rmtree, workdir, True)
        wav_path = os.path.join(workdir, "rec.wav")
        _write_stereo(wav_path)
        pipe = meeting.MeetingPipeline(_conf(meeting_stt_engine="local"))
        with mock.patch.object(meeting.localspeech, "transcribe_for",
                               side_effect=_fake_transcribe_for):
            out = pipe._transcribe(mock.Mock(), wav_path, workdir)
        self.assertTrue(seen)
        self.assertTrue(all(engine == "local" for engine in seen),
                        f"engines used: {seen}")
        self.assertIn("Me", out)

    def test_dictation_live_announces_the_batch_fallback(self):
        said = []
        workdir = tempfile.mkdtemp(prefix="wordarc-test-engine-")
        self.addCleanup(shutil.rmtree, workdir, True)
        wav_path = os.path.join(workdir, "rec.wav")
        _write_stereo(wav_path)
        pipe = meeting.MeetingPipeline(_conf(transcribe_engine="live"))
        pipe._say = said.append
        with mock.patch.object(
                meeting.localspeech, "transcribe_for",
                return_value=[(0.0, 0.0, "words")]):
            pipe._transcribe(mock.Mock(), wav_path, workdir)
        self.assertTrue(any("Batch" in line for line in said),
                        f"no fallback note in {said}")

    def test_local_failure_never_uploads(self):
        """A local engine failure surfaces; the cloud is not called instead."""
        import localspeech
        workdir = tempfile.mkdtemp(prefix="wordarc-test-engine-")
        self.addCleanup(shutil.rmtree, workdir, True)
        wav_path = os.path.join(workdir, "rec.wav")
        _write_stereo(wav_path)
        pipe = meeting.MeetingPipeline(_conf(meeting_stt_engine="local"))
        with mock.patch.object(
                meeting.localspeech, "transcribe",
                side_effect=localspeech.LocalSpeechError("gpu gone")), \
             mock.patch.object(meeting.localspeech, "_cloud") as cloud:
            with self.assertRaises(localspeech.LocalSpeechError):
                pipe._transcribe(mock.Mock(), wav_path, workdir)
        cloud.assert_not_called()


class _FakeSession:
    def __init__(self, texts, fail_at=None, calls=None):
        self._texts = list(texts)
        self._fail_at = fail_at
        self.calls = calls if calls is not None else []
        self.pushed = bytearray()

    def push(self, pcm):
        self.pushed.extend(pcm)
        self.calls.append(bytes(pcm))

    def finish(self):
        if self._fail_at == len(self.calls):
            raise livespeech.LiveError("server refused the slice")
        if self._texts:
            return self._texts.pop(0)
        return ""

    def cancel(self):
        pass


class TestLiveReplay(unittest.TestCase):
    def test_slices_stay_ordered_per_channel_with_tail(self):
        workdir = tempfile.mkdtemp(prefix="wordarc-test-live-")
        self.addCleanup(shutil.rmtree, workdir, True)
        mine = os.path.join(workdir, "mine.wav")
        theirs = os.path.join(workdir, "theirs.wav")
        _write_mono(mine, seconds=3.0)
        _write_mono(theirs, seconds=3.0)
        calls = []

        def factory(keys, mode):
            return _FakeSession([f"text-{len(calls)}"], calls=calls)

        mine_segs = meeting.transcribe_live_wav(
            mine, 0.0, ["k1"], chunk_seconds=1.0, session_factory=factory)
        theirs_segs = meeting.transcribe_live_wav(
            theirs, 100.0, ["k1"], chunk_seconds=1.0, session_factory=factory)
        # Three slices per channel (5-minute cap scaled to 1 s here), each
        # pushed in full — including the last one.
        self.assertEqual(len(mine_segs), 3)
        self.assertEqual(len(theirs_segs), 3)
        self.assertEqual(len(calls), 6)
        total_pushed = sum(len(blob) for blob in calls)
        self.assertEqual(total_pushed, 2 * 3 * 16000 * 2)
        starts = [start for start, _stop, _text in mine_segs]
        self.assertEqual(starts, [0.0, 1.0, 2.0])
        self.assertTrue(all(start >= 100.0
                            for start, _stop, _text in theirs_segs))
        self.assertIn("text-2", [text for _s, _e, text in mine_segs])

    def test_failed_slice_names_its_number(self):
        workdir = tempfile.mkdtemp(prefix="wordarc-test-live-")
        self.addCleanup(shutil.rmtree, workdir, True)
        path = os.path.join(workdir, "mine.wav")
        _write_mono(path, seconds=3.0)
        calls = []

        def factory(keys, mode):
            session = _FakeSession(["ok"], fail_at=2, calls=calls)
            return session

        with self.assertRaises(api.ApiError) as ctx:
            meeting.transcribe_live_wav(path, 0.0, ["k1"], chunk_seconds=1.0,
                                        session_factory=factory)
        self.assertIn("2/3", str(ctx.exception))

    def test_all_silent_slices_leave_nothing_to_merge(self):
        workdir = tempfile.mkdtemp(prefix="wordarc-test-live-")
        self.addCleanup(shutil.rmtree, workdir, True)
        path = os.path.join(workdir, "mine.wav")
        _write_mono(path, seconds=2.0)
        out = meeting.transcribe_live_wav(
            path, 0.0, ["k1"], chunk_seconds=1.0,
            session_factory=lambda keys, mode: _FakeSession(["  "]))
        self.assertEqual(out, [])


class TestCheckRecording(unittest.TestCase):
    def test_valid_stereo_passes(self):
        workdir = tempfile.mkdtemp(prefix="wordarc-test-check-")
        self.addCleanup(shutil.rmtree, workdir, True)
        path = os.path.join(workdir, "rec.wav")
        _write_stereo(path)
        channels, frames, rate = meeting.check_recording(path)
        self.assertEqual((channels, rate), (2, 16000))
        self.assertGreater(frames, 0)

    def test_garbage_and_missing_name_the_path(self):
        workdir = tempfile.mkdtemp(prefix="wordarc-test-check-")
        self.addCleanup(shutil.rmtree, workdir, True)
        bad = os.path.join(workdir, "bad.wav")
        pathlib.Path(bad).write_bytes(b"RIFF....")
        with self.assertRaises(OSError) as ctx:
            meeting.check_recording(bad)
        self.assertIn(bad, str(ctx.exception))
        missing = os.path.join(workdir, "no.wav")
        with self.assertRaises(OSError) as ctx:
            meeting.check_recording(missing)
        self.assertIn(missing, str(ctx.exception))


class TestKeepAudio(unittest.TestCase):
    def _pipeline(self, updates, client):
        conf = _conf()
        conf.meeting_prompt = lambda: ""
        pipe = meeting.MeetingPipeline(conf)
        self._patches = [
            mock.patch.object(meeting.api, "GeminiClient", return_value=client),
            mock.patch.object(meeting.cfg, "update_meeting",
                              side_effect=lambda base, **kw: updates.append(kw)),
        ]
        return pipe

    def test_success_keeps_the_wav_and_records_the_engine(self):
        workdir = tempfile.mkdtemp(prefix="wordarc-test-keep-")
        self.addCleanup(shutil.rmtree, workdir, True)
        updates = []
        client = mock.Mock()
        client.active_slot = 0
        client.cleanup.return_value = "# Title\nminutes body"
        pipe = self._pipeline(updates, client)
        wav = pathlib.Path(workdir) / "rec.wav"
        _write_stereo(str(wav))
        paths = (pathlib.Path(workdir) / "doc.md", wav)
        for patch in self._patches:
            patch.start()
            self.addCleanup(patch.stop)
        with mock.patch.object(meeting.cfg, "meeting_paths", return_value=paths), \
             mock.patch.object(meeting.MeetingPipeline, "_transcribe",
                               return_value="fresh transcript"):
            pipe._work({"base": "2026-01-01-1200", "status": ""})
        self.assertTrue(wav.exists(), "the stopped recording must be kept")
        self.assertEqual(updates[-1].get("status"), "done")
        self.assertIn("stt_engine", updates[-1])

    def test_transcript_resume_survives_an_engine_change(self):
        """A stored transcript is reused after the engine setting changed."""
        workdir = tempfile.mkdtemp(prefix="wordarc-test-resume-")
        self.addCleanup(shutil.rmtree, workdir, True)
        doc = pathlib.Path(workdir) / "doc.md"
        wav = pathlib.Path(workdir) / "rec.wav"
        _write_stereo(str(wav))
        doc.write_text(
            "# Old\n\n---\n\n" + meeting.TRANSCRIPT_MARKER +
            "\n## Transcript\n\n[00:00] Me: old words\n", encoding="utf-8")
        paths = (doc, wav)
        updates = []
        client = mock.Mock()
        client.active_slot = 0
        client.cleanup.return_value = "# New\nminutes body"
        pipe = self._pipeline(updates, client)
        for patch in self._patches:
            patch.start()
            self.addCleanup(patch.stop)
        with mock.patch.object(meeting.cfg, "meeting_paths", return_value=paths), \
             mock.patch.object(meeting.MeetingPipeline, "_transcribe") as tr:
            pipe._work({"base": "2026-01-01-1200", "status": "transcribed"})
        tr.assert_not_called()
        self.assertEqual(updates[-1].get("status"), "done")
        self.assertTrue(wav.exists())


class TestRecordedHandler(unittest.TestCase):
    def _controller(self):
        import wordarc
        controller = wordarc.WordArc.__new__(wordarc.WordArc)
        controller.meeting_base = "20260101-100000"
        controller.meetings = mock.Mock()
        controller.meetings.busy = False
        controller.meetings.run.return_value = True
        controller.meeting_operation = operation.OperationController()
        controller.overlay = mock.Mock()
        controller.tray = mock.Mock()
        controller.settings_window = None
        controller._quitting = False
        return controller

    def test_garbage_wav_is_never_listed_but_kept_with_its_path(self):
        import wordarc
        controller = self._controller()
        workdir = tempfile.mkdtemp(prefix="wordarc-test-recorded-")
        self.addCleanup(shutil.rmtree, workdir, True)
        bad = os.path.join(workdir, "bad.wav")
        pathlib.Path(bad).write_bytes(b"RIFF....")
        failed = []
        with mock.patch.object(wordarc.WordArc, "_set_meeting_state"), \
             mock.patch.object(wordarc.WordArc, "_on_meeting_failed",
                               side_effect=lambda b, e: failed.append((b, e))), \
             mock.patch.object(wordarc.cfg, "save_meeting") as save:
            controller._on_meeting_recorded(bad, 1.0)
        save.assert_not_called()
        controller.meetings.run.assert_not_called()
        self.assertEqual(len(failed), 1)
        self.assertIn(bad, failed[0][1])
        self.assertTrue(os.path.exists(bad))

    def test_index_failure_keeps_the_file_and_names_it(self):
        import wordarc
        controller = self._controller()
        workdir = tempfile.mkdtemp(prefix="wordarc-test-recorded-")
        self.addCleanup(shutil.rmtree, workdir, True)
        path = os.path.join(workdir, "rec.wav")
        _write_stereo(path)
        failed = []
        with mock.patch.object(wordarc.WordArc, "_set_meeting_state"), \
             mock.patch.object(wordarc.WordArc, "_on_meeting_failed",
                               side_effect=lambda b, e: failed.append((b, e))), \
             mock.patch.object(wordarc.cfg, "save_meeting",
                               side_effect=OSError("disk full")):
            controller._on_meeting_recorded(path, 1.0)
        controller.meetings.run.assert_not_called()
        self.assertEqual(len(failed), 1)
        self.assertIn(path, failed[0][1])
        self.assertTrue(os.path.exists(path))


if __name__ == "__main__":
    unittest.main()
