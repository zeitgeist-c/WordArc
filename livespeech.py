"""Streaming speech transcription over the Gemini Live API (third engine: ``live``).

The cloud engine (``api.py``) records the audio and transcribes it with one REST
call; this module streams the audio over a websocket in 100 ms pieces and gives
the interim text while the recording is still running. No external dependency:
the websocket handshake and framing are done with stdlib (``socket`` + ``ssl``).
"""

from __future__ import annotations

import base64
import json
import os
import queue
import select
import socket
import ssl
import threading
import time
import urllib.parse

from i18n import t

HOST = "generativelanguage.googleapis.com"
PATH = ("/ws/google.ai.generativelanguage.v1beta.GenerativeService."
        "BidiGenerateContent")
RATE = 16000
WIDTH = 2
CHUNK = 3200  # 100 ms, 1600 frames
CHUNK_SECONDS = CHUNK / float(RATE * WIDTH)
MAX_PCM = 8 * 60 * RATE * WIDTH  # soft limit: 8 min (the server cuts at 10 min)
MIN_PCM = RATE * WIDTH // 5  # anything under 0.2 s is not counted as a recording
# The server rejects unpaced bursts ("Input stream rate exceeded"). Replay
# callers (meetings) pace slightly faster than real time while staying below
# the throttle verified against the live endpoint.
DEFAULT_PACE_SECONDS = 0.03
FINAL_WAIT_SECONDS = 5.0
FINAL_SILENT_WAIT_SECONDS = 1.5
FINAL_SETTLE_SECONDS = 0.3
FINAL_TAIL_SECONDS = 0.12
MIME = "audio/pcm;rate=16000"
MODEL = "models/gemini-transcribe-live-1"
LEGACY_MODEL = "models/gemini-3.5-transcribe-live"
LIVE_MODELS = (
    ("Gemini Transcribe Live 1", "gemini-transcribe-live-1"),
    ("Gemini 3.5 Transcribe Live", "gemini-3.5-transcribe-live"),
)
# BCP-47 hints for WordArc's speech-language dropdown values.
# ``auto`` / empty omits languageCodes so the model detects automatically.
_LANGUAGE_HINTS = {
    "tr": "tr-TR",
    "en": "en-US",
    "de": "de-DE",
    "fr": "fr-FR",
    "es": "es-US",
    "ar": "ar-EG",
}
_MAX_CUSTOM_VOCAB = 100
_MAX_TERM_LEN = 80


def normalize_model(name):
    """Return a canonical 'models/...' live model id, defaulting to Live 1."""
    clean = str(name or "").strip().removeprefix("models/")
    valid = {value for _label, value in LIVE_MODELS}
    if clean in valid:
        return f"models/{clean}"
    return MODEL


def language_codes(code):
    """Map a WordArc language setting to Gemini Live BCP-47 ``languageCodes``."""
    raw = str(code or "").strip()
    if not raw or raw.lower() == "auto":
        return []
    mapped = _LANGUAGE_HINTS.get(raw.lower())
    if mapped:
        return [mapped]
    if "-" in raw and len(raw) >= 4:
        head, tail = raw.split("-", 1)
        if head.isalpha() and len(head) in (2, 3) and tail:
            return [f"{head.lower()}-{tail}"]
    return []


def parse_custom_vocabulary(prompt, limit=_MAX_CUSTOM_VOCAB):
    """Extract deduplicated glossary terms from a free-text prompt.

    WordArc's dictation glossary accepts comma/newline-separated names and
    terms. Long prose sentences are ignored so instructions never pollute
    Gemini's ``customVocabulary`` list.
    """
    text = str(prompt or "").strip()
    if not text:
        return []
    seen = set()
    terms = []
    for line in text.replace(";", "\n").splitlines():
        for piece in line.split(","):
            term = " ".join(piece.split()).strip(" .:-•*")
            if not term or len(term) > _MAX_TERM_LEN:
                continue
            if len(term.split()) > 6:
                continue
            key = term.casefold()
            if key in seen:
                continue
            seen.add(key)
            terms.append(term)
            if len(terms) >= limit:
                return terms
    return terms


class LiveSession:
    """A single live transcription session: open, push PCM, finish or cancel."""

    def __init__(self, api_key, mode="SMART", model="", language="",
                 prompt="", manual_vad=None, pace_seconds=0.0):
        self._key = (api_key or "").strip()
        self._model = normalize_model(model) if model else MODEL
        self._mode = ("VERBATIM" if str(mode).strip().upper() == "VERBATIM"
                      else "SMART")
        self._language_codes = language_codes(language)
        self._custom_vocabulary = parse_custom_vocabulary(prompt)
        # Google recommends manual endpointing (activityStart/activityEnd) for
        # SMART mode so natural mid-dictation pauses do not trigger premature
        # generationComplete or mid-stream disconnects. VERBATIM keeps server
        # automatic VAD unless a caller explicitly opts in.
        self._manual_vad = (self._mode == "SMART" if manual_vad is None
                            else bool(manual_vad))
        self._pace_seconds = max(0.0, float(pace_seconds or 0.0))
        self._lock = threading.Lock()
        self._queue = queue.Queue()
        self._thread = None
        self._sock = None
        self._socket_factory = None
        self._buf = bytearray()
        self._finals = []
        self._interim = ""
        self._sent = 0
        self._closing = False
        self._opened = 0.0
        self._end_seen = False
        self._completed = False
        self._saw_completed = False
        self._activity_open = False
        self.error = ""
        self.silent = False
        self.broken = False
        self.text = ""
        self.limit_hit = threading.Event()
        self.done = threading.Event()
        self.setup_ok = threading.Event()
        self.key_index = -1

    @classmethod
    def open_with_keys(cls, keys, mode="SMART", socket_factory=None,
                       should_stop=None, model="", language="", prompt="",
                       manual_vad=None, pace_seconds=0.0):
        """Try the keys in order; return the one whose setup was accepted.

        A session uses a single key: an auth error shows up at open time, not
        in the middle, so failover happens here, before the recording starts.
        """
        last_error = ""
        tried = 0
        for index, key in enumerate(keys or []):
            if should_stop is not None and should_stop():
                raise LiveError(t("Stopped."))
            if not (key or "").strip():
                continue
            tried += 1
            session = cls(api_key=key, mode=mode, model=model,
                          language=language, prompt=prompt,
                          manual_vad=manual_vad, pace_seconds=pace_seconds)
            session.open(socket_factory=socket_factory)
            while not session.done.is_set():
                if session.setup_ok.wait(0.2):
                    session.key_index = index
                    return session
            session.cancel()
            last_error = session.error or last_error
        if tried == 0:
            raise LiveError(t("Gemini API key is empty. Add it in Settings."))
        raise LiveError(last_error or t("Live transcription failed."))

    def _setup_message(self):
        transcription = {"mode": self._mode}
        if self._language_codes:
            transcription["languageCodes"] = list(self._language_codes)
        if self._custom_vocabulary:
            transcription["customVocabulary"] = list(self._custom_vocabulary)
        setup = {
            "model": self._model,
            "generationConfig": {"responseModalities": ["TEXT"]},
            "inputAudioTranscription": transcription,
        }
        if self._manual_vad:
            setup["realtimeInputConfig"] = {
                "automaticActivityDetection": {"disabled": True},
            }
        return {"setup": setup}

    def preview(self):
        """Text to put on screen while the recording runs (thread-safe)."""
        return self._text()

    def open(self, socket_factory=None):
        if not self._key:
            raise LiveError(t("Gemini API key is empty. Add it in Settings."))
        self._socket_factory = socket_factory
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def push(self, pcm):
        if pcm and not self.done.is_set():
            self._queue.put(pcm)

    def finish(self, timeout=None):
        self._queue.put(None)
        if self._thread is not None:
            wait = timeout if timeout is not None else self._finish_timeout()
            self._thread.join(timeout=wait)
        if self.broken:
            # The stream died mid-slice: any partial text is incomplete and
            # must not count as a finished slice.
            raise LiveError(self.error or t("Live transcription failed."))
        if self.text.strip():
            return self.text.strip()
        if self.error:
            if self.silent:
                raise SilenceError(self.error)
            raise LiveError(self.error)
        if self._sent < MIN_PCM:
            raise LiveError(t("Recording too short, speak for at least 0.3 s"))
        raise SilenceError(t("No speech detected"))

    def _finish_timeout(self):
        if self._pace_seconds <= 0:
            return 25.0
        # Account for paced replay of long slices (e.g. up to 8 min meetings).
        max_chunks = (MAX_PCM + CHUNK - 1) // CHUNK
        return max(25.0, max_chunks * self._pace_seconds + 20.0)

    def cancel(self):
        self._closing = True
        self._queue.put(None)
        self._close()
        if self._thread is not None:
            self._thread.join(timeout=2)

    def _run(self):
        try:
            self._sock = _connect(self._key,
                                  socket_factory=self._socket_factory)
            self._send(self._setup_message())
            setup = self._next_message(15)
            if setup is None or "setupComplete" not in setup:
                raise LiveError(_failure(setup, self._key))
            self.setup_ok.set()
            self._opened = _now()
            pending = bytearray()
            ending = False
            next_send = self._opened
            while not self._closing:
                self._drain(0)
                if self.error:
                    break
                item = self._take(0 if pending else 0.02)
                if item:
                    pending.extend(item)
                if item is None or self._end_seen:
                    ending = True
                while pending and (ending or len(pending) >= CHUNK):
                    if self._sent >= MAX_PCM:
                        self.limit_hit.set()
                        pending.clear()
                        ending = True
                        break
                    if ending and self._pace_seconds > 0 and len(pending) > CHUNK:
                        size = CHUNK
                    else:
                        size = len(pending) if ending else CHUNK
                    if self._sent + size > MAX_PCM:
                        size = MAX_PCM - self._sent
                    if self._manual_vad and not self._activity_open:
                        self._send({"realtimeInput": {"activityStart": {}}})
                        self._activity_open = True
                    if self._pace_seconds > 0:
                        wait = next_send - _now()
                        if wait > 0:
                            time.sleep(wait)
                        self._drain(0)
                        if self.error or self._closing:
                            break
                        next_send = _now() + self._pace_seconds
                    self._send_audio(bytes(pending[:size]))
                    del pending[:size]
                if self.error or self._closing:
                    break
                if not ending:
                    continue
                if self._sent < MIN_PCM:
                    self.error = t("Recording too short, "
                                   "speak for at least 0.3 s")
                    break
                # Wait for the final turn after this marker, not an earlier
                # mid-session pause's generationComplete.
                self._completed = False
                if self._manual_vad:
                    if self._activity_open:
                        self._send({"realtimeInput": {"activityEnd": {}}})
                        self._activity_open = False
                else:
                    self._send_audio(b"\x00" * (RATE * WIDTH * 12 // 100))
                    self._send({"realtimeInput": {"audioStreamEnd": True}})
                self._collect_final()
                break
            final_text = self._text(final_only=True)
            if self._mode == "SMART":
                if self._completed and final_text:
                    self.text = final_text
                elif self._saw_completed and final_text and not self._interim.strip():
                    self.text = final_text
                else:
                    self.text = self._text()
            else:
                self.text = self._text()
            if not self.text and not self.error and not self._closing:
                if self.limit_hit.is_set():
                    self.error = t("Live transcription stops at 8 minutes.")
                else:
                    self.silent = True
                    self.error = t("No speech detected")
        except Exception as exc:
            if not self._closing:
                self.broken = True
                detail = _redact(str(exc), self._key)
                self.error = detail[:300] or t("Live transcription failed.")
        finally:
            self._close()
            self.done.set()

    def _send_audio(self, pcm):
        self._sent += len(pcm)
        self._send({
            "realtimeInput": {
                "audio": {
                    "data": base64.b64encode(pcm).decode("ascii"),
                    "mimeType": MIME,
                },
            },
        })

    def _send(self, payload):
        _send_frame(self._sock, 1, json.dumps(payload).encode("utf-8"))

    def _next_message(self, timeout):
        payload = _read_message(self._sock, self._buf, timeout)
        if payload is None:
            return None
        if not payload:
            return {}
        return json.loads(payload.decode("utf-8"))

    def _take(self, timeout):
        try:
            item = self._queue.get(timeout=timeout)
        except queue.Empty:
            return False
        if item is None:
            self._end_seen = True
            return None
        blob = bytearray(item)
        while True:
            try:
                extra = self._queue.get_nowait()
            except queue.Empty:
                break
            if extra is None:
                self._end_seen = True
                break
            blob.extend(extra)
        return bytes(blob)

    def _drain(self, timeout):
        got = False
        while True:
            message = self._next_message(0 if got else timeout)
            if message is None:
                return got
            got = True
            self._apply(message)

    def _collect_final(self):
        # The server answers the end marker with generationComplete (usually
        # 0.2-1.2 s; longer for multi-minute manual-VAD turns). Pure silence
        # in manual mode emits no generationComplete, so bail out faster when
        # no text has arrived at all.
        self._drain(0)
        if self._completed:
            tail = _now() + FINAL_TAIL_SECONDS
            while _now() < tail and not self._closing and not self.error:
                self._drain(0.04)
            return
        started = _now()
        last = self._text()
        changed = started
        had_text = bool(last)
        wait_limit = FINAL_WAIT_SECONDS if (self._manual_vad or had_text) else FINAL_SILENT_WAIT_SECONDS
        while _now() - started < wait_limit and not self._closing:
            self._drain(0.04)
            if self.error:
                return
            if self._completed:
                tail = _now() + FINAL_TAIL_SECONDS
                while _now() < tail and not self._closing and not self.error:
                    self._drain(0.04)
                return
            text = self._text()
            if text:
                had_text = True
            if text != last:
                last = text
                changed = _now()
            if not had_text and _now() - started >= FINAL_SILENT_WAIT_SECONDS:
                return
            if not self._manual_vad and _now() - started >= 0.9 and _now() - changed >= FINAL_SETTLE_SECONDS:
                return

    def _close(self):
        sock = self._sock
        self._sock = None
        if sock is None:
            return
        raw = getattr(sock, "sock", None)
        if raw is not None:
            try:
                raw.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
        try:
            _send_frame(sock, 8, b"")
        except Exception:
            pass
        try:
            sock.close()
        except Exception:
            pass

    def _text(self, final_only=False):
        with self._lock:
            parts = [piece.strip() for piece in self._finals
                     if piece and piece.strip()]
            interim = "" if final_only else self._interim.strip()
            if interim:
                parts.append(interim)
            return " ".join(parts)

    def _apply(self, message):
        if "error" in message:
            self.error = _failure(message, self._key)
            return
        content = message.get("serverContent") or {}
        if content.get("generationComplete") or content.get("turnComplete"):
            self._completed = True
            self._saw_completed = True
            # In SMART mode, a turn completion means the finalized transcript
            # superseded any earlier interim hypothesis (e.g. a filler-word tail
            # left behind by word-count subtraction).
            if self._mode == "SMART":
                with self._lock:
                    if self._finals:
                        self._interim = ""
        interim = content.get("interimInputTranscription") or {}
        final = content.get("inputTranscription") or {}
        with self._lock:
            if interim.get("text"):
                self._interim = interim["text"]
            if final.get("text"):
                text = final["text"].strip()
                if text:
                    if self._mode == "SMART":
                        # Per Gemini Live docs, SMART mode sends the complete
                        # cumulative transcript on every final turn — replace
                        # instead of appending or mid-session rewrites duplicate.
                        self._finals = [text]
                    elif self._finals and text.startswith(self._finals[-1].strip()):
                        self._finals[-1] = text
                    else:
                        self._finals.append(text)
                # The final text can lag behind the interim it replaced; the
                # rest of the interim is kept on screen.
                self._interim = _remainder(self._interim, text)
            elif "text" not in final and "inputTranscription" in content and self._mode == "SMART":
                # Per Gemini Live docs: in SMART mode, a voice edit that clears
                # all text emits inputTranscription with text unset (treat as "").
                self._finals = []
                self._interim = ""


def _remainder(interim, final):
    words = interim.split()
    done = final.split()
    if len(words) <= len(done):
        return ""
    return " ".join(words[len(done):])


def _failure(message, key):
    if not message:
        return t("Live transcription failed.")
    error = message.get("error") or {}
    text = error.get("message") or error.get("status") or ""
    return _redact(text, key)[:300] or t("Live transcription failed.")


class LiveError(Exception):
    """A live-transcription error that can be shown to the user."""


class SilenceError(LiveError):
    """A slice held no speech: skip it, not the meeting."""


class _Socket:
    """A raw or TLS socket plus the unread extra bytes."""

    def __init__(self, sock, leftover):
        self.sock = sock
        self.pending_bytes = bytearray(leftover)

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


def _send_frame(holder, opcode, payload):
    mask = os.urandom(4)
    header = bytearray([0x80 | opcode])
    length = len(payload)
    if length < 126:
        header.append(0x80 | length)
    elif length < 65536:
        header.append(0x80 | 126)
        header.extend(length.to_bytes(2, "big"))
    else:
        header.append(0x80 | 127)
        header.extend(length.to_bytes(8, "big"))
    header.extend(mask)
    masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
    holder.sock.sendall(header + masked)


def _read_message(holder, carry, timeout):
    pieces = []
    opcode = None
    while True:
        frame = _read_frame(holder, carry, timeout if not pieces else 5)
        if frame is None:
            return None
        fin, kind, payload = frame
        if kind == 9:  # ping: write pong, keep waiting for a user message
            _send_frame(holder, 10, payload)
            continue
        if kind == 8:
            reason = (payload[2:].decode("utf-8", errors="replace")
                      if len(payload) > 2 else "")
            raise LiveError(reason or t("Live transcription failed."))
        if kind in (1, 2):
            opcode = kind
            pieces.append(payload)
        elif kind == 0 and pieces:
            pieces.append(payload)
        if fin and pieces:
            return b"".join(pieces)
        if opcode is None and fin:
            return b""


def _read_frame(holder, carry, timeout):
    if not _wait(holder, carry, timeout):
        return None
    head = _exact(holder, carry, 2)
    first, second = head[0], head[1]
    length = second & 0x7F
    if length == 126:
        length = int.from_bytes(_exact(holder, carry, 2), "big")
    elif length == 127:
        length = int.from_bytes(_exact(holder, carry, 8), "big")
    mask = _exact(holder, carry, 4) if second & 0x80 else b""
    payload = _exact(holder, carry, length)
    if mask:
        payload = bytes(byte ^ mask[index % 4]
                        for index, byte in enumerate(payload))
    return bool(first & 0x80), first & 0x0F, payload


def _wait(holder, carry, timeout):
    if len(carry) or holder.pending_bytes:
        return True
    pending = getattr(holder.sock, "pending", None)
    if callable(pending):
        try:
            if pending():
                return True
        except Exception:
            pass
    readable, _, _ = select.select([holder.sock], [], [], timeout)
    return bool(readable)


def _exact(holder, carry, size):
    while len(carry) < size:
        if holder.pending_bytes:
            carry.extend(holder.pending_bytes)
            holder.pending_bytes.clear()
            continue
        chunk = holder.sock.recv(max(4096, size - len(carry)))
        if not chunk:
            raise LiveError(t("Live transcription failed."))
        carry.extend(chunk)
    out = bytes(carry[:size])
    del carry[:size]
    return out


def _now():
    return time.monotonic()


def _ssl_context():
    cafile = os.environ.get("SSL_CERT_FILE") or ""
    if cafile and os.path.isfile(cafile):
        return ssl.create_default_context(cafile=cafile)
    return ssl.create_default_context()


def _default_open(host, port, timeout):
    raw = socket.create_connection((host, port), timeout=timeout)
    try:
        return _ssl_context().wrap_socket(raw, server_hostname=host)
    except Exception:
        raw.close()
        raise


def _connect(key, socket_factory=None):
    """TLS + websocket handshake; returns a ready socket.

    ``socket_factory`` is for tests only: it takes (host, port, timeout)
    and returns a socket ready to talk, skipping the TLS wrap.
    """
    opener = socket_factory or _default_open
    try:
        sock = opener(HOST, 443, 20)
    except LiveError:
        raise
    except Exception as exc:
        raise LiveError(_redact(str(exc), key)
                        or t("Live transcription failed."))
    nonce = base64.b64encode(os.urandom(16)).decode("ascii")
    query = urllib.parse.urlencode({"key": key})
    request = (
        "GET %s?%s HTTP/1.1\r\n"
        "Host: %s\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        "Sec-WebSocket-Key: %s\r\n"
        "Sec-WebSocket-Version: 13\r\n"
        "\r\n"
    ) % (PATH, query, HOST, nonce)
    try:
        sock.sendall(request.encode("ascii"))
        status, leftover = _read_headers(sock)
    except Exception as exc:
        try:
            sock.close()
        except Exception:
            pass
        raise LiveError(_redact(str(exc), key)
                        or t("Live transcription failed."))
    if b" 101 " not in status:
        try:
            sock.close()
        except Exception:
            pass
        detail = status.decode("utf-8", errors="replace").split("\r\n", 1)[0]
        raise LiveError(_redact(detail, key)
                        or t("Live transcription failed."))
    try:
        sock.settimeout(None)
    except Exception:
        pass
    return _Socket(sock, leftover)


def _read_headers(sock):
    data = bytearray()
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            break
        data.extend(chunk)
        if len(data) > 65536:
            break
    head, _, rest = bytes(data).partition(b"\r\n\r\n")
    return head, rest


def _redact(text, key):
    """Strip the API key out of an error text (so logs/screens do not leak it)."""
    out = str(text or "")
    if key and len(key) >= 8:
        out = out.replace(key, "***")
        head, tail = key[:4], key[-4:]
        if head in out or tail in out:
            out = out.replace(key[:8], "***").replace(key[-8:], "***")
    return out.strip()
