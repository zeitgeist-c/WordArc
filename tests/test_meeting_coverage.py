"""Long-meeting chunk coverage with synthetic stereo audio.

30/60/120-minute takes are generated as real two-channel WAVs, split into
per-channel 10-minute chunks exactly like a stopped recording, and walked
through the meeting timeline code with a stubbed transcription. No
microphone, no loopback device, no network, no user recording.
"""
import array
import os
import shutil
import tempfile
import time
import unittest
import wave
from unittest import mock

import filetranscribe
import meeting

RATE = 16000
BLOCK_SECONDS = 60  # one streaming write per minute of audio


def _write_long_stereo(path, minutes, last_level=1500):
    """Synthetic stereo WAV: silence, then a distinct last block per channel.

    The last block proves the tail of a long take survives the split: its
    bytes must come back out of the final chunk unchanged and interleaved.
    """
    total_frames = minutes * 60 * RATE
    block_frames = BLOCK_SECONDS * RATE
    last_frames = min(block_frames, total_frames)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        remaining = total_frames - last_frames
        quiet = (array.array("h", [0]) * (block_frames * 2)).tobytes()
        while remaining:
            step = min(block_frames, remaining)
            wav.writeframes(quiet if step >= block_frames
                            else quiet[:step * 4])
            remaining -= step
        tail = (array.array("h", [last_level]) * last_frames).tobytes()
        # Both channels carry the same marker level; interleave into stereo.
        mono = array.array("h")
        mono.frombytes(tail)
        stereo = array.array("h", bytes(len(mono) * 4))
        stereo[0::2] = mono
        stereo[1::2] = mono
        wav.writeframes(stereo.tobytes())


class _FakeConf(dict):
    def meeting_hint(self):
        return ""

    def speaker_names(self):
        return ("Me", "Them")


class TestLongMeetingCoverage(unittest.TestCase):
    def _run_minutes(self, minutes):
        started = time.monotonic()
        workdir = tempfile.mkdtemp(prefix="wordarc-test-long-")
        self.addCleanup(shutil.rmtree, workdir, True)
        path = os.path.join(workdir, "rec.wav")
        _write_long_stereo(path, minutes)
        self.assertAlmostEqual(meeting.wav_duration(path), minutes * 60,
                               places=1)
        channels, frames, rate = meeting.check_recording(path)
        self.assertEqual((channels, rate), (2, RATE))
        chunks_dir = os.path.join(workdir, "split")
        os.makedirs(chunks_dir, exist_ok=True)
        mine, theirs = meeting.split_channels(path, chunks_dir)
        expected = minutes // 10
        for side, tag in ((mine, "mine"), (theirs, "theirs")):
            chunk_dir = os.path.join(workdir, tag)
            os.makedirs(chunk_dir, exist_ok=True)
            chunks = filetranscribe.split_wav(side, chunk_dir)
            self.assertEqual(len(chunks), expected,
                             f"{minutes} min should split into {expected} chunks")
            offsets = [offset for _path, offset in chunks]
            self.assertEqual(offsets,
                             [index * 600.0 for index in range(expected)])
            # The last fed block is still the last block on disk.
            with wave.open(chunks[-1][0], "rb") as last:
                tail = last.readframes(last.getnframes())
            probe = array.array("h")
            probe.frombytes(tail[-RATE * 2 * 2:])
            self.assertTrue(all(sample == 1500 for sample in probe),
                            "the tail of the take must survive the split")
        # The whole timeline transcribes: one turn per chunk per side, the
        # last chunk's words present, in time order.
        conf = _FakeConf({"meeting_language": "", "language": "tr",
                          "skip_silent": False, "transcribe_engine": "cloud",
                          "meeting_stt_engine": "cloud"})
        pipe = meeting.MeetingPipeline(conf)

        def _fake_transcribe_for(conf, chunk_path, **kwargs):
            tag = os.path.basename(os.path.dirname(chunk_path))
            return [(0.0, 0.0, f"{tag}-words")]

        with mock.patch.object(meeting.localspeech, "transcribe_for",
                               side_effect=_fake_transcribe_for):
            out = pipe._transcribe(mock.Mock(), path, workdir)
        lines = out.splitlines()
        self.assertEqual(len(lines), 2 * expected)
        self.assertTrue(lines[0].startswith("[00:00]"))
        last_stamp = filetranscribe.format_timestamp((expected - 1) * 600.0)
        self.assertTrue(lines[-1].startswith(f"[{last_stamp}]"),
                        f"last line: {lines[-1]!r}")
        elapsed = time.monotonic() - started
        print(f"\n{minutes}-minute synthetic meeting coverage: "
              f"{len(lines)} turns, {elapsed:.1f}s wall", flush=True)

    def test_thirty_minute_coverage(self):
        self._run_minutes(30)

    def test_sixty_minute_coverage(self):
        self._run_minutes(60)

    def test_one_hundred_twenty_minute_coverage(self):
        self._run_minutes(120)


if __name__ == "__main__":
    unittest.main()
