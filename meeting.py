"""From a two-channel meeting recording to a set of minutes.

The recording arrives with your microphone on the left channel and everything
the other participants said on the right, so attribution is settled before any
model sees the audio: each channel is transcribed on its own, and the two are
then interleaved on one timeline. What a model is asked for is only what models
are good at, turning the words into readable prose and then into minutes.

Every stage the run reaches is written to disk, so a failure in the last one
does not cost the transcription of an hour of audio.
"""

import array
import contextlib
import difflib
import math
import os
import logging
import re
import shutil
import subprocess
import tempfile
import threading
import time
import wave

from PyQt6.QtCore import QObject, pyqtSignal

import api
import config as cfg
import filetranscribe
import job_progress
import livespeech
import localspeech
import vad
from filetranscribe import Cancelled, format_timestamp
from i18n import t

_log = logging.getLogger("wordarc.meeting")

# The meeting's own speech-to-text choice. "" follows dictation (a dictation
# "live" falls back to batch, said out loud); "cloud"/"local" pin the engine;
# "live" streams the finished recording through short Live sessions. The
# minutes model ("meeting_model") is a separate setting and never decides
# where the audio is transcribed.
MEETING_STT_FOLLOW = ""
MEETING_STT_LIVE = "live"

# A Live session ends around 8 minutes, so a finished recording is replayed
# through it in slices that stay well clear of the cap.
LIVE_SLICE_SECONDS = 300


def resolve_stt_engine(conf):
    """(engine, fell_back) for this meeting run.

    An explicit meeting choice wins. Otherwise dictation decides, except
    "live": a dictation live session streams the microphone, while an old
    meeting recording was always transcribed in batch — that de-facto
    behaviour is kept, and the run says so instead of staying silent.
    Choosing "live" for the meeting itself replays the recording through
    short Live sessions instead.
    """
    wanted = (conf.get("meeting_stt_engine", "") or "").strip()
    if wanted in ("cloud", "local", "live"):
        return wanted, False
    engine = conf.get("transcribe_engine", "cloud")
    if engine == "live":
        return "cloud", True
    if engine == "local":
        return "local", False
    return "cloud", False


class _MeetingEngineConf:
    """transcribe_for with a forced engine, leaving shared settings alone.

    The run happens on a worker thread while the settings window stays open;
    flipping the real "transcribe_engine" for the run and back would briefly
    lie to every other reader. Only the engine answer is overridden; reads,
    writes and attribute caches (the CUDA failure verdicts) reach the real
    config underneath.
    """

    def __init__(self, conf, engine):
        object.__setattr__(self, "_conf", conf)
        object.__setattr__(self, "_engine", engine)

    def get(self, key, default=None):
        if key == "transcribe_engine":
            return self._engine
        getter = getattr(self._conf, "get", None)
        if callable(getter):
            return getter(key, default)
        try:
            return self._conf[key]
        except (KeyError, TypeError):
            return default

    def __getitem__(self, key):
        if key == "transcribe_engine":
            return self._engine
        return self._conf[key]

    def __setitem__(self, key, value):
        self._conf[key] = value

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_conf"), name)

    def __setattr__(self, name, value):
        setattr(object.__getattribute__(self, "_conf"), name, value)


def check_recording(path):
    """(channels, frames, rate) after proving the stopped WAV opens and reads.

    A stop that raced a dying disk must not be filed as a finished recording:
    this raises with the path in the message instead.
    """
    try:
        with contextlib.closing(wave.open(str(path), "rb")) as wav:
            channels = wav.getnchannels()
            frames = wav.getnframes()
            rate = wav.getframerate()
            sampwidth = wav.getsampwidth()
            wav.readframes(min(frames, wav.getframerate() or 1))
    except (OSError, wave.Error, EOFError) as exc:
        raise OSError(t("The recording cannot be read: {path} ({error})",
                        path=path, error=exc))
    if frames <= 0:
        raise OSError(t("The recording cannot be read: {path} (no audio)",
                        path=path))
    # A stop cut off mid-write leaves a header promising more audio than the
    # disk holds. The file is kept, but it must never be listed as a complete
    # recording: prove the last frame reads instead of trusting the header.
    try:
        with contextlib.closing(wave.open(str(path), "rb")) as wav:
            wav.setpos(max(frames - 1, 0))
            tail = wav.readframes(1)
    except (OSError, wave.Error, EOFError) as exc:
        raise OSError(t("The recording cannot be read: {path} ({error})",
                        path=path, error=exc))
    if len(tail) < channels * sampwidth:
        raise OSError(t("The recording is cut off and is not listed as "
                        "complete: {path}", path=path))
    return channels, frames, rate

# Where the document stops being prose and starts being the transcript. It is a
# comment, so it never shows up in a rendered document, and it is what a retry
# reads the transcript back out of.
TRANSCRIPT_MARKER = "<!-- wordarc:transcript -->"
LEGACY_TRANSCRIPT_MARKER = "<!-- verbatim:transcript -->"

# A microphone that hears the other side through the speakers puts the same
# sentence on both channels. Ours is the copy to drop, and it is a copy when it
# lands on top of theirs in time and says nearly the same thing.
ECHO_OVERLAP = 0.5
ECHO_SIMILARITY = 0.72

# A pause this long inside one person's turn starts a new line instead.
TURN_GAP = 8.0

# How much of a channel is read at a time when levels are measured, matched to
# the block the dictation level meter uses so the silence thresholds mean the
# same thing here.
LEVEL_FRAMES = 1024


class MeetingPipeline(QObject):
    """Transcribe, clean up and summarise a recorded meeting."""

    progress = pyqtSignal(str, str)     # base, message
    detailed_progress = pyqtSignal(str, object)  # base, JobProgress
    finished = pyqtSignal(str, str)     # base, title
    failed = pyqtSignal(str, str)       # base, error
    cancelled = pyqtSignal(str)         # base

    def __init__(self, conf, parent=None):
        super().__init__(parent)
        self.conf = conf
        self._thread = None
        self._stop = threading.Event()
        self._base = ""
        self._engine_used = ""
        self._started_at = 0.0

    def _emit_detail(self, stage, percent=None, done_seconds=0.0, total_seconds=0.0,
                     done_items=0, total_items=0, speed=None, eta_seconds=None,
                     detail="", active=True, failed=False):
        elapsed = max(0.0, time.monotonic() - self._started_at) if self._started_at else None
        self.detailed_progress.emit(self._base, job_progress.JobProgress(
            job_id="meeting",
            title=t("Meeting"),
            stage=stage,
            percent=percent,
            done_seconds=done_seconds,
            total_seconds=total_seconds,
            speed=speed,
            eta_seconds=eta_seconds,
            elapsed_seconds=elapsed,
            done_items=done_items,
            total_items=total_items,
            cancellable=active,
            detail=detail,
            active=active,
            failed=failed,
        ))

    @property
    def busy(self):
        return self._thread is not None and self._thread.is_alive()

    @property
    def running_base(self):
        return self._base if self.busy else ""

    def run(self, entry):
        """Take a meeting row onwards from wherever it stopped."""
        if self.busy:
            return False
        self._stop.clear()
        self._base = entry.get("base", "")
        self._thread = threading.Thread(target=self._work, args=(dict(entry),),
                                        daemon=True)
        self._thread.start()
        return True

    def stop(self):
        self._stop.set()

    def _check(self):
        if self._stop.is_set():
            raise Cancelled

    def _say(self, message):
        self.progress.emit(self._base, message)

    # ---- the chain -------------------------------------------------------

    def _work(self, entry):
        base = entry["base"]
        doc_path, wav_path = cfg.meeting_paths(base)
        workdir = None
        # Whether a transcript is on disk for this meeting: the failure path
        # below has to know, or a summary that fails throws away a stage the run
        # has already paid for.
        have_transcript = False
        self._started_at = time.monotonic()
        try:
            # The minutes are always written with the cloud API, so a meeting
            # takes the order even when its transcription runs locally.
            keys = self.conf.gemini_keys()
            client = api.GeminiClient(
                keys,
                should_stop=self._stop.is_set,
                on_fallback=lambda slot, _exc, failed=0: self._say(t(
                    "API {used} did not respond; trying API {number}...",
                    used=failed, number=slot,
                )),
                start_slot=self.conf.claim_api_slot(len(keys)),
            )
            transcript = self._stored_transcript(entry, doc_path)
            have_transcript = bool(transcript)
            if not transcript:
                if not wav_path.exists():
                    raise api.ApiError(t("The recording is gone: {path}", path=wav_path))
                try:
                    check_recording(wav_path)
                except OSError as exc:
                    raise api.ApiError(str(exc))
                workdir = tempfile.mkdtemp(prefix="wordarc-meeting-")
                self._emit_detail(t("Converting audio…"), percent=3.0, detail=entry.get("title", ""))
                transcript = self._transcribe(client, str(wav_path), workdir)
                # The raw transcript lands on disk before the optional cleanup
                # runs: if cleanup fails, the retry reuses this instead of
                # paying for the transcription again.
                self._write(doc_path, "", transcript, entry)
                cfg.update_meeting(base, status="transcribed", error="",
                                   stt_engine=self._engine_used)
                have_transcript = True
            if transcript and self.conf["meeting_cleanup"]:
                self._check()
                self._say(t("Cleaning up…"))
                self._emit_detail(t("Cleaning up…"), percent=72.0, detail=entry.get("title", ""))
                transcript = self._cleanup(client, transcript)
                self._check()
                self._write(doc_path, "", transcript, entry)

            self._check()
            self._say(t("Writing the minutes…"))
            self._emit_detail(t("Writing the minutes…"), percent=88.0, detail=entry.get("title", ""))
            minutes = client.cleanup(
                transcript,
                self.conf["meeting_model"],
                self.conf.meeting_prompt(),
                reasoning=self.conf["meeting_reasoning"],
                timeout=600,
                allow_empty=True,
            )
            self._check()
            title = self._write(doc_path, minutes, transcript, entry)
            cfg.update_meeting(base, status="done", error="", title=title,
                               model=self.conf["meeting_model"],
                               stt_engine=self._engine_used)
            self._discard_audio(wav_path)
            self.conf.record_api_success(client.active_slot, len(keys))
            self._emit_detail(t("Done: {title}", title=title), percent=100.0, active=False)
            self.finished.emit(base, title)

        except (Cancelled, api.Cancelled, localspeech.Cancelled):
            cfg.update_meeting(base, error=t("Stopped."))
            self._say(t("Stopped."))
            self._emit_detail(t("Stopped."), active=False)
            self.cancelled.emit(base)
        except (api.ApiError, livespeech.LiveError, localspeech.LocalSpeechError,
                OSError, subprocess.SubprocessError, wave.Error) as exc:
            _log.warning("meeting pipeline failed (%s)", type(exc).__name__)
            # Only an API error advances the order; a cancellation is kept in the
            # branch above and never touches the order.
            if isinstance(exc, api.ApiError):
                self.conf.record_api_attempt(client.active_slot, len(keys))
            # The audio stays put no matter what the keep setting says: it is the
            # only copy of the meeting, and the run can be tried again from it.
            # A transcript already on disk keeps the status that says so: marking
            # the row failed made the next try transcribe the whole meeting
            # again, which is exactly what the first write promises it will not.
            if have_transcript:
                keep = "done" if entry.get("status") == "done" else "transcribed"
                cfg.update_meeting(base, status=keep, error=str(exc))
            else:
                cfg.update_meeting(base, status="failed", error=str(exc))
            self._emit_detail(str(exc), active=False, failed=True)
            self.failed.emit(base, str(exc))
        finally:
            if workdir:
                shutil.rmtree(workdir, ignore_errors=True)

    def _stored_transcript(self, entry, doc_path):
        """The transcript an earlier run already paid for, or ''."""
        if entry.get("status") not in ("transcribed", "done"):
            return ""
        try:
            return read_transcript(doc_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            # A document saved in another encoding is no reason to lose the run:
            # the thread would die without a single signal, leaving the window
            # on "Working…" for good.
            return ""

    def _transcribe(self, client, wav_path, workdir):
        conf = self.conf
        engine, fell_back = resolve_stt_engine(conf)
        self._engine_used = engine
        if fell_back:
            # Dictation streams live, but a recording it left behind was
            # always transcribed in batch: keep that behaviour, and say so
            # instead of silently switching engines.
            self._say(t(
                "Dictation is set to Instant transcription; this recording "
                "is transcribed with Batch transcription. To replay meetings "
                "live instead, choose Instant in the meeting's Transcription "
                "setting."))
            _log.info("meeting %s: dictation engine is live, using batch",
                      self._base)
        mine, theirs = split_channels(wav_path, workdir)
        language = conf["meeting_language"] or conf["language"]
        hint = conf.meeting_hint()

        if engine == "live":
            keys = conf.gemini_keys()
            mode = conf.get("live_transcription_mode", "smart") or "smart"
            live_model = conf.get("live_stt_model", "") or ""
            segments = []
            for path, speaker in ((mine, "mine"), (theirs, "theirs")):
                for start, end, body in transcribe_live_wav(
                        path, 0.0, keys, mode=mode,
                        should_stop=self._check, model=live_model,
                        language=language, prompt=hint):
                    segments.append((start, end, body, speaker))
            if not segments:
                raise api.ApiError(t(
                    "The audio held no recognisable speech. The recording is kept."))
            names = conf.speaker_names()
            return render_turns(merge_turns(segments), names[0], names[1])

        view = _MeetingEngineConf(conf, engine)
        sides = []
        for path, speaker in ((mine, "mine"), (theirs, "theirs")):
            chunk_dir = os.path.join(workdir, speaker)
            os.makedirs(chunk_dir, exist_ok=True)
            sides.append((speaker, filetranscribe.split_wav(path, chunk_dir)))
        total = sum(len(chunks) for _, chunks in sides)

        segments = []
        stats = {speaker: {"total": len(chunks), "silent": 0, "empty": 0}
                 for speaker, chunks in sides}
        total_seconds = sum(wav_duration(cp) for _, chs in sides for cp, _ in chs)
        done_seconds = 0.0
        transcribe_started = time.monotonic()
        done = 0
        for speaker, chunks in sides:
            side = t("you") if speaker == "mine" else t("the others")
            for chunk_path, offset in chunks:
                done += 1
                self._check()
                length = wav_duration(chunk_path)
                msg = t("Transcribing {side}: {index}/{count}…",
                        side=side, index=done, count=total)
                self._say(msg)
                elapsed_tr = max(0.0, time.monotonic() - transcribe_started)
                speed_now = (done_seconds / elapsed_tr) if (done_seconds > 0 and elapsed_tr >= 0.5) else None
                eta_now = ((total_seconds - done_seconds) / speed_now) if (speed_now and speed_now > 0 and total_seconds > done_seconds) else None
                pct_before = 5.0 + 65.0 * (done_seconds / total_seconds if total_seconds > 0 else (done - 1) / max(1, total))
                self._emit_detail(
                    msg, percent=min(70.0, pct_before),
                    done_seconds=done_seconds, total_seconds=total_seconds,
                    done_items=done - 1, total_items=total,
                    speed=speed_now, eta_seconds=eta_now,
                )
                if self._silent(chunk_path):
                    stats[speaker]["silent"] += 1
                    done_seconds += length
                    continue
                def _on_chunk(pos, _dur, _base_sec=done_seconds, _msg=msg, _idx=done):
                    cur = min(total_seconds, _base_sec + pos) if total_seconds > 0 else pos
                    el = max(0.0, time.monotonic() - transcribe_started)
                    spd = (cur / el) if (cur > 0 and el >= 0.5) else None
                    eta = ((total_seconds - cur) / spd) if (spd and spd > 0 and total_seconds > cur) else None
                    pct = 5.0 + 65.0 * (cur / total_seconds if total_seconds > 0 else (_idx - 1) / max(1, total))
                    self._emit_detail(
                        _msg, percent=min(70.0, pct),
                        done_seconds=cur, total_seconds=total_seconds,
                        done_items=_idx - 1, total_items=total,
                        speed=spd, eta_seconds=eta,
                    )
                # A ten-minute chunk of one side is read with the meeting's own
                # engine. Attribution never depended on the model — the two
                # channels were split before anything transcribed them — so
                # the local engine is safe here, and an hour of meeting audio
                # stops leaving the computer. A local failure never falls
                # through to the cloud: transcribe_for raises instead of
                # uploading, and the recording stays on disk for a retry.
                try:
                    found = localspeech.transcribe_for(
                        view, chunk_path, language=language, prompt=hint,
                        should_stop=self._check,
                        with_segments=True,
                        client=client,
                        on_progress=_on_chunk,
                    )
                except TypeError:
                    found = localspeech.transcribe_for(
                        view, chunk_path, language=language, prompt=hint,
                        should_stop=self._check,
                        with_segments=True,
                        client=client,
                    )
                done_seconds += length
                elapsed_tr = max(0.0, time.monotonic() - transcribe_started)
                speed_now = (done_seconds / elapsed_tr) if (done_seconds > 0 and elapsed_tr >= 0.25) else None
                eta_now = ((total_seconds - done_seconds) / speed_now) if (speed_now and speed_now > 0 and total_seconds > done_seconds) else None
                pct_after = 5.0 + 65.0 * (done_seconds / total_seconds if total_seconds > 0 else done / max(1, total))
                self._emit_detail(
                    msg, percent=min(70.0, pct_after),
                    done_seconds=done_seconds, total_seconds=total_seconds,
                    done_items=done, total_items=total,
                    speed=speed_now, eta_seconds=eta_now,
                )
                heard = 0
                for start, end, body in found:
                    body = body.strip()
                    if not body:
                        continue
                    heard += 1
                    # Segments inside a chunk start at zero; the chunk's own
                    # offset puts them on the meeting's timeline. An entry the
                    # engine gave no end time for runs to the end of the chunk,
                    # which is what the cloud one needs.
                    at = offset + start
                    stop = offset + end if end > start else offset + length
                    segments.append((at, stop, body, speaker))
                if not heard:
                    stats[speaker]["empty"] += 1
        if not segments:
            raise api.ApiError(self._empty_reason(stats))

        names = conf.speaker_names()
        return render_turns(merge_turns(segments), names[0], names[1])

    def _empty_reason(self, stats):
        """Say which side stayed silent, so the fix is obvious.

        A recording where the meters moved but no minutes came out is
        almost always one silent channel: the microphone muted, or the
        call audio going to a device that was not recorded.
        """
        names = dict(zip(("mine", "theirs"), self.conf.speaker_names()))
        silent = [names[s] for s, st in stats.items()
                  if st["total"] > 0 and st["silent"] >= st["total"]]
        if silent:
            return t("No speech was heard on {sides}. The recording is kept.",
                     sides=", ".join(silent))
        return t("The audio held no recognisable speech. The recording is kept.")

    def _silent(self, path):
        if not self.conf["skip_silent"]:
            return False
        conf = self.conf
        stats = vad.analyse(rms_series(path), LEVEL_FRAMES / wav_rate(path),
                            conf["speech_margin_db"])
        return vad.is_silent(stats, conf["silence_db"], conf["speech_margin_db"],
                             conf["min_voiced_seconds"])

    def _cleanup(self, client, transcript):
        conf = self.conf
        prompt = conf.cleanup_prompt(with_timestamps=True, with_speakers=True)
        out = []
        blocks = filetranscribe.split_text(transcript, True)
        total_blocks = len(blocks)
        cleanup_started = time.monotonic()
        for index, block in enumerate(blocks, start=1):
            self._check()
            msg = t("Cleaning up {index}/{count}…", index=index, count=total_blocks) if total_blocks > 1 else t("Cleaning up…")
            if total_blocks > 1:
                self._say(msg)
            elapsed_cl = max(0.0, time.monotonic() - cleanup_started)
            eta = job_progress.eta_from_fraction(elapsed_cl, (index - 1) / max(1, total_blocks))
            self._emit_detail(
                msg, percent=70.0 + 16.0 * ((index - 1) / max(1, total_blocks)),
                done_items=index - 1, total_items=total_blocks,
                eta_seconds=eta,
            )
            out.append(client.cleanup(
                block,
                conf["cleanup_model"],
                prompt,
                reasoning=conf["cleanup_reasoning"],
                allow_empty=True,
            ))
        return "\n".join(out)

    def _write(self, doc_path, minutes, transcript, entry):
        """Write the document, and hand back the title it ended up with."""
        title, body = split_title(minutes)
        title = title or entry.get("title") or t("Meeting")
        text = build_document(
            title, entry.get("ts", ""), entry.get("duration", 0.0), body, transcript
        )
        doc_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = doc_path.with_suffix(".md.tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(doc_path)
        return title

    def _discard_audio(self, wav_path):
        # Every stopped recording is kept — including a successful one — so a
        # later settings choice can retry the same file with another engine.
        # Only an explicit cancel or delete removes it. The old
        # "meeting_keep_audio" switch stays accepted and ignored.
        _log.info("keeping the meeting recording %s", wav_path)


# --- audio ----------------------------------------------------------------

def split_channels(path, workdir):
    """Pull the stereo recording apart into (mine, theirs) mono files."""
    with contextlib.closing(wave.open(path, "rb")) as src:
        if src.getnchannels() != 2 or src.getsampwidth() != 2:
            raise api.ApiError(t("This recording is not a two-channel meeting."))
        rate = src.getframerate()
        mine = os.path.join(workdir, "mine.wav")
        theirs = os.path.join(workdir, "theirs.wav")
        with contextlib.closing(wave.open(mine, "wb")) as left, \
                contextlib.closing(wave.open(theirs, "wb")) as right:
            for out in (left, right):
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(rate)
            while True:
                frames = src.readframes(rate)  # a second at a time
                if not frames:
                    break
                samples = array.array("h")
                samples.frombytes(frames)
                left.writeframes(samples[0::2].tobytes())
                right.writeframes(samples[1::2].tobytes())
    return mine, theirs


def rms_series(path):
    """Per-block RMS in 0..1, the input vad.analyse expects."""
    import numpy as np
    out = []
    with contextlib.closing(wave.open(path, "rb")) as wav:
        while True:
            frames = wav.readframes(LEVEL_FRAMES)
            if not frames:
                break
            usable = len(frames) - (len(frames) % 2)
            if usable <= 0:
                continue
            # numpy keeps this at 3 ms for a ten-minute chunk; the equivalent
            # sum() over a Python int array took 400 ms, which is dead time in
            # front of every meeting transcription.
            samples = np.frombuffer(frames[:usable], dtype=np.int16).astype(np.float64)
            total = float(np.dot(samples, samples) / samples.size)
            out.append(min(1.0, math.sqrt(total) / 32768.0))
    return out


def wav_rate(path):
    with contextlib.closing(wave.open(path, "rb")) as wav:
        return wav.getframerate()


def wav_duration(path):
    """Length of a WAV file in seconds, for placing chunks on the timeline."""
    with contextlib.closing(wave.open(path, "rb")) as wav:
        rate = wav.getframerate() or 1
        return wav.getnframes() / float(rate)


def transcribe_live_wav(mono_wav_path, offset, keys, mode="SMART",
                        chunk_seconds=LIVE_SLICE_SECONDS, should_stop=None,
                        session_factory=None, model="", language="",
                        prompt="", pace_seconds=None):
    """[(start, end, text)] by replaying a mono WAV through Live sessions.

    One short session per slice (each well under the ~8-minute server cap),
    slices in time order, each channel on its own: attribution was already
    settled when the stereo recording was split. A slice the server refuses
    is an error naming the slice — never a quiet hole in the minutes. Empty
    answers are silence and skipped; when every slice stays silent the caller
    raises its usual empty-audio error.
    """
    if pace_seconds is None:
        pace_seconds = livespeech.DEFAULT_PACE_SECONDS
    if session_factory is None:
        def session_factory(keys, mode):
            return livespeech.LiveSession.open_with_keys(
                keys, mode=mode, should_stop=should_stop, model=model,
                language=language, prompt=prompt,
                pace_seconds=pace_seconds)
    with contextlib.closing(wave.open(str(mono_wav_path), "rb")) as wav:
        if wav.getnchannels() != 1 or wav.getsampwidth() != 2:
            raise api.ApiError(t("This recording is not a two-channel meeting."))
        rate = wav.getframerate()
        if rate != livespeech.RATE:
            raise api.ApiError(t(
                "Live transcription needs {want} Hz audio, the recording "
                "has {have} Hz.", want=livespeech.RATE, have=rate))
        per_slice = int(chunk_seconds * rate)
        slices = []
        index = 0
        while True:
            frames = wav.readframes(per_slice)
            if not frames:
                break
            slices.append((index, frames))
            index += 1
    segments = []
    count = len(slices)
    for number, (index, frames) in enumerate(slices, start=1):
        if should_stop is not None and should_stop():
            raise Cancelled
        try:
            session = session_factory(keys, mode)
            try:
                session.push(frames)
                text = (session.finish() or "").strip()
            finally:
                try:
                    session.cancel()
                except Exception:
                    pass
        except livespeech.SilenceError:
            # A slice with no speech is normal: skip it, not the meeting.
            _log.info("meeting live slice %d/%d held no speech; skipped",
                      number, count)
            continue
        except livespeech.LiveError as exc:
            raise api.ApiError(t("Live slice {index}/{count} failed: {error}",
                                 index=number, count=count, error=exc))
        if text:
            at = offset + index * chunk_seconds
            stop = offset + index * chunk_seconds + (len(frames) / 2.0) / float(rate)
            segments.append((at, stop, text))
    return segments


# --- the timeline ----------------------------------------------------------

def merge_turns(segments, gap=TURN_GAP):
    """[(start, speaker, text)] on one timeline, echo dropped, turns joined."""
    ordered = sorted(segments, key=lambda seg: (seg[0], seg[1]))
    theirs = [seg for seg in ordered if seg[3] == "theirs"]
    kept = [seg for seg in ordered if seg[3] == "mine" and not _is_echo(seg, theirs)]
    kept.extend(theirs)
    kept.sort(key=lambda seg: seg[0])

    turns = []
    for start, end, text, speaker in kept:
        if turns and turns[-1][1] == speaker and start - turns[-1][3] <= gap:
            turns[-1][2] += " " + text
            turns[-1][3] = max(turns[-1][3], end)
            continue
        turns.append([start, speaker, text, end])
    return [(start, speaker, text) for start, speaker, text, _ in turns]


def _is_echo(segment, theirs):
    """Did the microphone just pick up the other side through the speakers?"""
    start, end, text, _ = segment
    span = max(end - start, 0.01)
    mine = _normalise(text)
    if not mine:
        return True
    for their_start, their_end, their_text, _ in theirs:
        if their_start > end:
            break
        overlap = min(end, their_end) - max(start, their_start)
        if overlap / span < ECHO_OVERLAP:
            continue
        ratio = difflib.SequenceMatcher(None, mine, _normalise(their_text)).ratio()
        if ratio >= ECHO_SIMILARITY:
            return True
    return False


def _normalise(text):
    return re.sub(r"[^\w\s]", "", text.strip().lower())


def render_turns(turns, mine_label, theirs_label):
    labels = {"mine": mine_label, "theirs": theirs_label}
    return "\n".join(
        f"[{format_timestamp(start)}] {labels[speaker]}: {text.strip()}"
        for start, speaker, text in turns
    )


# --- the document ----------------------------------------------------------

def split_title(minutes):
    """('Title', 'rest of it') from a document whose first line is a heading."""
    text = (minutes or "").strip()
    if not text:
        return "", ""
    head, _, rest = text.partition("\n")
    if head.startswith("#"):
        return head.lstrip("#").strip(), rest.strip()
    return "", text


def build_document(title, when, duration, minutes, transcript):
    minutes = (minutes or "").strip()
    parts = [f"# {title}", "", f"*{when} · {length_label(duration)}*", ""]
    if minutes:
        parts += [minutes, "", "---", ""]
    parts += [TRANSCRIPT_MARKER, f"## {t('Transcript')}", "", transcript.strip(), ""]
    return "\n".join(parts)


def read_transcript(document):
    """The transcript back out of a document written by build_document."""
    _, marker, rest = document.partition(TRANSCRIPT_MARKER)
    if not marker:
        _, marker, rest = document.partition(LEGACY_TRANSCRIPT_MARKER)
    if not marker:
        return ""
    lines = rest.strip().splitlines()
    if lines and lines[0].startswith("#"):
        lines = lines[1:]
    return "\n".join(lines).strip()


def length_label(seconds):
    minutes = int(seconds) // 60
    if minutes < 60:
        return t("{minutes} min", minutes=minutes)
    return t("{hours} h {minutes} min", hours=minutes // 60, minutes=minutes % 60)


def new_base():
    """The stem the recording, the document and the index row all share."""
    return time.strftime("%Y%m%d-%H%M%S")


def new_entry(base, duration):
    """The index row for a meeting that has just been recorded."""
    return {
        "base": base,
        "ts": f"{base[:4]}-{base[4:6]}-{base[6:8]} {base[9:11]}:{base[11:13]}",
        "title": "",
        "duration": round(duration, 1),
        "status": "recorded",
        "error": "",
        "model": "",
    }
