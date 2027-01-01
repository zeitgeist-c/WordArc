"""Quick voice notes: resilient storage, parser, and transcription/cleanup pipeline."""

from __future__ import annotations

import copy
import datetime
import json
import logging
import os
import pathlib
import re
import shutil
import threading
import time
import traceback
import uuid

from PyQt6.QtCore import QObject, pyqtSignal

import api
import audio
import config as cfg
import localspeech
import vad
from i18n import t

_log = logging.getLogger("wordarc.notes")

SCHEMA_VERSION = 1
MAX_DAILY_BACKUPS = 30
CHUNK_SECONDS = audio.CHUNK_FRAMES / audio.RATE

_TAG_LINE_RE = re.compile(r"^(?:tags|etiketler)\s*:\s*(.+)$", re.IGNORECASE)
_HEADING_RE = re.compile(r"^#{1,3}\s+(.+?)\s*$")


class _NoteEngineConf:
    """View over Config forcing transcribe_engine for one note job."""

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


def _now_iso() -> str:
    return datetime.datetime.now().astimezone().replace(microsecond=0).isoformat()


def normalize_tags(raw) -> list[str]:
    """Normalize tag inputs (list or comma/space-separated string)."""
    if isinstance(raw, str):
        parts = re.split(r"[,;\n]+", raw)
    elif isinstance(raw, (list, tuple, set)):
        parts = [str(item) for item in raw]
    else:
        return []
    seen = set()
    out: list[str] = []
    for part in parts:
        # Handle space-separated hashtags like "#work #idea" inside one token.
        words = part.split()
        sub_parts = words if (len(words) > 1 and all(w.startswith("#") for w in words)) else [part]
        for sub in sub_parts:
            tag = sub.strip().lstrip("#").strip().lower()
            tag = re.sub(r"\s+", "-", tag)
            if tag and tag not in seen:
                seen.add(tag)
                out.append(tag[:32])
    return out


def derive_title(text: str, max_len: int = 60) -> str:
    """Build a short readable title from plain text when no heading exists."""
    cleaned = (text or "").strip()
    if not cleaned:
        return t("Untitled note")
    first_line = next((ln.strip() for ln in cleaned.splitlines() if ln.strip()), cleaned)
    first_line = re.sub(r"^[-*•]\s+", "", first_line)
    first_line = re.sub(r"^#{1,6}\s+", "", first_line)
    # Trim to first sentence if short enough.
    sentence_match = re.match(r"^([^.!?]+[.!?])", first_line)
    candidate = sentence_match.group(1) if sentence_match else first_line
    candidate = candidate.rstrip(".!?").strip()
    if not candidate:
        candidate = first_line.rstrip(".!?").strip()
    if len(candidate) > max_len:
        words = candidate.split()
        acc = []
        length = 0
        for word in words:
            extra = len(word) + (1 if acc else 0)
            if acc and length + extra > max_len - 1:
                break
            acc.append(word)
            length += extra
        candidate = (" ".join(acc) if acc else candidate[: max_len - 1]).rstrip(",;:") + "…"
    return candidate or t("Untitled note")


def parse_note_response(response_text: str, fallback_raw: str = "") -> tuple[str, str, list[str]]:
    """Parse '# Title', body, and optional 'Tags:' / 'Etiketler:' line."""
    text = (response_text or "").strip()
    if not text:
        fallback = (fallback_raw or "").strip()
        return derive_title(fallback), fallback, []

    # Strip accidental wrapping markdown code fence.
    if text.startswith("```") and text.endswith("```"):
        fence_lines = text.splitlines()
        if len(fence_lines) >= 3:
            text = "\n".join(fence_lines[1:-1]).strip()

    lines = text.splitlines()
    title = ""
    tags: list[str] = []

    # First non-empty line heading check.
    start_idx = 0
    while start_idx < len(lines) and not lines[start_idx].strip():
        start_idx += 1
    if start_idx < len(lines):
        m = _HEADING_RE.match(lines[start_idx].strip())
        if m:
            title = m.group(1).strip().rstrip(".").strip()
            start_idx += 1

    # Trailing tags line check.
    end_idx = len(lines)
    while end_idx > start_idx and not lines[end_idx - 1].strip():
        end_idx -= 1
    if end_idx > start_idx:
        tm = _TAG_LINE_RE.match(lines[end_idx - 1].strip())
        if tm:
            tags = normalize_tags(tm.group(1))
            end_idx -= 1

    body = "\n".join(lines[start_idx:end_idx]).strip()
    if not body and not title:
        fallback = (fallback_raw or "").strip()
        return derive_title(fallback), fallback, tags
    if not body and title:
        # Model returned only a single heading line.
        body = (fallback_raw or "").strip() or title
    if not title:
        title = derive_title(body or fallback_raw)
    return title, body, tags


def _normalize_note(item: dict) -> dict | None:
    if not isinstance(item, dict):
        return None
    note_id = str(item.get("id") or uuid.uuid4().hex).strip()
    if not note_id:
        note_id = uuid.uuid4().hex
    now = _now_iso()
    title = str(item.get("title") or "").strip()
    body = str(item.get("body") or "")
    raw_transcript = str(item.get("raw_transcript") or "")
    if not title:
        title = derive_title(body or raw_transcript)
    try:
        duration = float(item.get("duration") or 0.0)
    except (TypeError, ValueError):
        duration = 0.0
    return {
        "id": note_id,
        "title": title,
        "body": body,
        "raw_transcript": raw_transcript,
        "tags": normalize_tags(item.get("tags") or []),
        "done": bool(item.get("done", False)),
        "pinned": bool(item.get("pinned", False)),
        "archived": bool(item.get("archived", False)),
        "created_at": str(item.get("created_at") or now),
        "updated_at": str(item.get("updated_at") or now),
        "duration": max(0.0, duration),
        "stt_engine": str(item.get("stt_engine") or ""),
        "cleaned": bool(item.get("cleaned", False)),
    }


def format_note_text(note: dict) -> str:
    """Plain text copy format for clipboard."""
    title = (note.get("title") or "").strip()
    body = (note.get("body") or "").strip()
    tags = normalize_tags(note.get("tags") or [])
    parts = []
    if title:
        parts.append(title)
    if body:
        parts.append(body)
    if tags:
        parts.append(" ".join(f"#{tag}" for tag in tags))
    return "\n\n".join(parts).strip()


def format_note_markdown(note: dict) -> str:
    """Clean Markdown export format for a single note."""
    title = (note.get("title") or t("Untitled note")).strip()
    body = (note.get("body") or "").strip()
    tags = normalize_tags(note.get("tags") or [])
    raw = (note.get("raw_transcript") or "").strip()
    status = "done" if note.get("done") else "active"
    if note.get("archived"):
        status = "archived"
    meta_lines = [f"# {title}", ""]
    meta_items = [f"Status: {status}"]
    if note.get("created_at"):
        meta_items.append(f"Created: {note['created_at']}")
    if tags:
        meta_items.append("Tags: " + ", ".join(f"#{tag}" for tag in tags))
    meta_lines.append("_" + " · ".join(meta_items) + "_")
    if body:
        meta_lines.extend(["", body])
    if raw and raw != body:
        meta_lines.extend(["", "---", "", f"**{t('Raw transcript')}**", "", raw])
    return "\n".join(meta_lines).strip() + "\n"


def _read_store_payload(path: pathlib.Path) -> list[dict]:
    with path.open("r", encoding="utf-8-sig") as fh:
        payload = json.load(fh)
    if isinstance(payload, dict) and isinstance(payload.get("notes"), list):
        raw_notes = payload["notes"]
    elif isinstance(payload, list):
        raw_notes = payload
    else:
        raise ValueError("Invalid notes JSON structure")
    notes_out = []
    for item in raw_notes:
        norm = _normalize_note(item)
        if norm is not None:
            notes_out.append(norm)
    return notes_out


def _write_json_atomic(path: pathlib.Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    data = json.dumps(payload, ensure_ascii=False, indent=2)
    with tmp.open("w", encoding="utf-8") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


class NoteStore:
    """Thread-safe, crash-resilient JSON storage for quick voice notes.

    Durability guarantees:
    - Stored under %LOCALAPPDATA%\\WordArc\\notes (or portable data/notes),
      which installer updates and uninstalls never remove.
    - Atomic writes via temp file + flush + fsync + os.replace.
    - Automatic `.bak` copy updated before every overwrite.
    - Daily rotating snapshots under `backups/notes-YYYY-MM-DD.json` (last 30).
    - Corrupt primary file preserved as `.corrupt` and recovered from `.bak`
      or newest daily backup; if nothing is recoverable, `write_blocked` stops
      writes so damaged user data is never silently overwritten.
    """

    def __init__(self, notes_dir: pathlib.Path | str | None = None):
        self.notes_dir = pathlib.Path(notes_dir) if notes_dir is not None else cfg.NOTES_DIR
        self.notes_file = self.notes_dir / "notes.json"
        self.backup_file = self.notes_dir / "notes.json.bak"
        self.backups_dir = self.notes_dir / "backups"
        self._lock = threading.RLock()
        self.write_blocked = False
        self.recovered_from = ""
        self._notes: list[dict] = []
        self.load()

    def _preserve_corrupt(self) -> bool:
        try:
            raw = self.notes_file.read_bytes()
        except OSError:
            return False
        base = self.notes_dir / "notes.json.corrupt"
        for idx in range(1000):
            candidate = base if idx == 0 else self.notes_dir / f"notes.json.corrupt.{idx}"
            try:
                with candidate.open("xb") as fh:
                    fh.write(raw)
                _log.warning("corrupt notes file preserved at %s", candidate)
                return True
            except FileExistsError:
                try:
                    if candidate.read_bytes() == raw:
                        return True
                except OSError:
                    continue
            except OSError as exc:
                _log.warning("could not preserve corrupt notes file: %s", exc)
                return False
        return False

    def _newest_daily_backups(self) -> list[pathlib.Path]:
        if not self.backups_dir.is_dir():
            return []
        try:
            files = sorted(self.backups_dir.glob("notes-*.json"), reverse=True)
            return files
        except OSError:
            return []

    def load(self) -> None:
        with self._lock:
            self.write_blocked = False
            self.recovered_from = ""
            primary_exists = self.notes_file.exists()

            if primary_exists:
                try:
                    self._notes = _read_store_payload(self.notes_file)
                    return
                except (OSError, ValueError, json.JSONDecodeError) as exc:
                    _log.warning("failed reading %s: %s", self.notes_file, exc)
                    self._preserve_corrupt()

            # Recovery cascade: .bak first, then newest daily snapshot.
            candidates = [self.backup_file] + self._newest_daily_backups()
            for candidate in candidates:
                if not candidate.is_file():
                    continue
                try:
                    self._notes = _read_store_payload(candidate)
                    self.recovered_from = str(candidate)
                    _log.warning("recovered %d notes from %s", len(self._notes), candidate)
                    return
                except (OSError, ValueError, json.JSONDecodeError) as exc:
                    _log.warning("backup candidate %s unreadable: %s", candidate, exc)

            self._notes = []
            if primary_exists:
                self.write_blocked = True
                _log.error("notes file existed but could not be recovered; writes blocked")

    def _save_locked(self) -> bool:
        if self.write_blocked:
            _log.error("refusing to save notes while write_blocked is True")
            return False
        self.notes_dir.mkdir(parents=True, exist_ok=True)
        # Keep the last known good copy before replacing primary file.
        if self.notes_file.is_file():
            try:
                # Validate existing primary before overwriting .bak so a good
                # backup is never replaced by a bad file.
                _read_store_payload(self.notes_file)
                tmp_bak = self.backup_file.with_name(self.backup_file.name + ".tmp")
                shutil.copy2(self.notes_file, tmp_bak)
                os.replace(tmp_bak, self.backup_file)
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                _log.warning("could not refresh notes backup: %s", exc)

        payload = {
            "schema_version": SCHEMA_VERSION,
            "updated_at": _now_iso(),
            "notes": self._notes,
        }
        _write_json_atomic(self.notes_file, payload)

        # Daily rotating snapshot (kept for MAX_DAILY_BACKUPS days with activity).
        if self._notes:
            try:
                self.backups_dir.mkdir(parents=True, exist_ok=True)
                today_name = f"notes-{datetime.date.today().isoformat()}.json"
                daily_path = self.backups_dir / today_name
                if not daily_path.exists():
                    _write_json_atomic(daily_path, payload)
                self._prune_daily_backups()
            except OSError as exc:
                _log.warning("could not write daily note snapshot: %s", exc)
        return True

    def _prune_daily_backups(self) -> None:
        files = self._newest_daily_backups()
        for stale in files[MAX_DAILY_BACKUPS:]:
            try:
                stale.unlink(missing_ok=True)
            except OSError:
                pass

    def all_notes(self) -> list[dict]:
        with self._lock:
            return copy.deepcopy(self._notes)

    def get(self, note_id: str) -> dict | None:
        with self._lock:
            for item in self._notes:
                if item["id"] == note_id:
                    return copy.deepcopy(item)
        return None

    def counts(self) -> dict[str, int]:
        with self._lock:
            active = sum(1 for n in self._notes if not n["archived"] and not n["done"])
            done = sum(1 for n in self._notes if not n["archived"] and n["done"])
            archive = sum(1 for n in self._notes if n["archived"])
            return {
                "active": active,
                "done": done,
                "archive": archive,
                "all": len(self._notes),
            }

    def list_notes(self, status: str = "active", query: str = "", tag: str = "") -> list[dict]:
        q = (query or "").strip().casefold()
        tg = (tag or "").strip().lstrip("#").casefold()
        with self._lock:
            items = []
            for note in self._notes:
                if status == "active" and (note["archived"] or note["done"]):
                    continue
                if status == "done" and (note["archived"] or not note["done"]):
                    continue
                if status == "archive" and not note["archived"]:
                    continue
                if tg and tg not in [x.casefold() for x in note.get("tags", [])]:
                    continue
                if q:
                    haystack = " ".join([
                        note.get("title", ""),
                        note.get("body", ""),
                        note.get("raw_transcript", ""),
                        " ".join(note.get("tags", [])),
                    ]).casefold()
                    if q not in haystack:
                        continue
                items.append(copy.deepcopy(note))
        items.sort(key=lambda n: (bool(n.get("pinned")), n.get("updated_at", "")), reverse=True)
        return items

    def all_tags(self) -> list[str]:
        with self._lock:
            found = set()
            for note in self._notes:
                for tag in note.get("tags", []):
                    if tag:
                        found.add(tag)
        return sorted(found)

    def add_note(
        self,
        title: str = "",
        body: str = "",
        raw_transcript: str = "",
        tags=None,
        duration: float = 0.0,
        stt_engine: str = "",
        cleaned: bool = False,
        pinned: bool = False,
        done: bool = False,
        archived: bool = False,
    ) -> dict:
        now = _now_iso()
        norm = _normalize_note({
            "id": uuid.uuid4().hex,
            "title": title,
            "body": body,
            "raw_transcript": raw_transcript,
            "tags": tags or [],
            "done": done,
            "pinned": pinned,
            "archived": archived,
            "created_at": now,
            "updated_at": now,
            "duration": duration,
            "stt_engine": stt_engine,
            "cleaned": cleaned,
        })
        assert norm is not None
        with self._lock:
            self._notes.insert(0, norm)
            self._save_locked()
            return copy.deepcopy(norm)

    def update_note(self, note_id: str, **fields) -> dict | None:
        allowed = {"title", "body", "raw_transcript", "tags", "done",
                   "pinned", "archived", "duration", "stt_engine", "cleaned"}
        with self._lock:
            for idx, item in enumerate(self._notes):
                if item["id"] != note_id:
                    continue
                updated = copy.deepcopy(item)
                for key, value in fields.items():
                    if key not in allowed:
                        continue
                    if key == "tags":
                        updated["tags"] = normalize_tags(value)
                    elif key in ("done", "pinned", "archived", "cleaned"):
                        updated[key] = bool(value)
                    elif key == "duration":
                        try:
                            updated[key] = max(0.0, float(value or 0.0))
                        except (TypeError, ValueError):
                            pass
                    else:
                        updated[key] = str(value or "")
                updated["updated_at"] = _now_iso()
                self._notes[idx] = updated
                self._save_locked()
                return copy.deepcopy(updated)
        return None

    def toggle_done(self, note_id: str) -> dict | None:
        cur = self.get(note_id)
        if cur is None:
            return None
        return self.update_note(note_id, done=not cur["done"])

    def toggle_pin(self, note_id: str) -> dict | None:
        cur = self.get(note_id)
        if cur is None:
            return None
        return self.update_note(note_id, pinned=not cur["pinned"])

    def toggle_archive(self, note_id: str) -> dict | None:
        cur = self.get(note_id)
        if cur is None:
            return None
        return self.update_note(note_id, archived=not cur["archived"])

    def delete_note(self, note_id: str) -> dict | None:
        with self._lock:
            for idx, item in enumerate(self._notes):
                if item["id"] == note_id:
                    removed = self._notes.pop(idx)
                    self._save_locked()
                    return copy.deepcopy(removed)
        return None

    def restore_note(self, note: dict) -> dict | None:
        norm = _normalize_note(note)
        if norm is None:
            return None
        with self._lock:
            if any(item["id"] == norm["id"] for item in self._notes):
                return self.update_note(norm["id"], **norm)
            self._notes.insert(0, norm)
            self._save_locked()
            return copy.deepcopy(norm)

    def export_json(self, path: pathlib.Path | str) -> int:
        dest = pathlib.Path(path)
        with self._lock:
            notes_copy = copy.deepcopy(self._notes)
        payload = {
            "schema_version": SCHEMA_VERSION,
            "exported_at": _now_iso(),
            "notes": notes_copy,
        }
        _write_json_atomic(dest, payload)
        return len(notes_copy)

    def export_markdown(self, path: pathlib.Path | str) -> int:
        dest = pathlib.Path(path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        notes_copy = self.list_notes(status="all")
        sections = [format_note_markdown(n) for n in notes_copy]
        content = ("\n\n---\n\n".join(sections)).strip()
        if content:
            content += "\n"
        tmp = dest.with_name(dest.name + ".tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, dest)
        return len(notes_copy)

    def import_json(self, path: pathlib.Path | str) -> tuple[int, int]:
        """Merge notes from a backup file by id. Never deletes existing notes.

        Returns (added_count, updated_count).
        """
        src = pathlib.Path(path)
        incoming = _read_store_payload(src)
        added = 0
        updated = 0
        with self._lock:
            by_id = {item["id"]: idx for idx, item in enumerate(self._notes)}
            for note in incoming:
                existing_idx = by_id.get(note["id"])
                if existing_idx is None:
                    self._notes.append(note)
                    by_id[note["id"]] = len(self._notes) - 1
                    added += 1
                else:
                    existing = self._notes[existing_idx]
                    if note.get("updated_at", "") > existing.get("updated_at", ""):
                        self._notes[existing_idx] = note
                        updated += 1
            if added or updated:
                self._notes.sort(key=lambda n: n.get("updated_at", ""), reverse=True)
                self._save_locked()
        return added, updated


class NotePipeline(QObject):
    """Background voice-note pipeline: transcribe -> structure/clean -> save."""

    stage = pyqtSignal(str, str)          # message, operation_id
    finished = pyqtSignal(dict, str, str) # note dict, warning, operation_id
    failed = pyqtSignal(str, str)         # error message, operation_id
    recovered = pyqtSignal(str, str)      # rescued WAV path, operation_id
    cancelled = pyqtSignal(str)           # operation_id

    def __init__(self, conf, store: NoteStore, parent=None):
        super().__init__(parent)
        self.conf = conf
        self.store = store
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    @property
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def cancel(self) -> None:
        self._stop.set()

    def run(self, wav_path, duration, rms_values=(), operation_id=""):
        if self.busy:
            self._recover(wav_path, operation_id)
            self.cancelled.emit(operation_id)
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._work,
            args=(wav_path, duration, list(rms_values), operation_id),
            daemon=True,
        )
        self._thread.start()

    def run_transcript(self, raw, duration, rms_values=(), operation_id="",
                       start_slot=None, wav_path=None):
        if self.busy:
            self._recover(wav_path, operation_id)
            self.cancelled.emit(operation_id)
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._work_text,
            args=(raw, duration, list(rms_values), operation_id, start_slot, wav_path),
            daemon=True,
        )
        self._thread.start()

    def reprocess(self, note_id: str, raw_text: str, operation_id: str = ""):
        if self.busy:
            self.cancelled.emit(operation_id)
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._work_reprocess,
            args=(note_id, raw_text, operation_id),
            daemon=True,
        )
        self._thread.start()

    def _begin_job(self, operation_id: str, stage_message: str, start_slot=None):
        conf = self.conf
        self.stage.emit(stage_message, operation_id)
        keys = conf.gemini_keys()
        engine = conf.note_stt_engine() if hasattr(conf, "note_stt_engine") else conf.get("transcribe_engine", "cloud")
        uses_cloud = (engine != "local" or bool(conf.get("note_cleanup_enabled", True)))
        if start_slot is None and uses_cloud:
            start = conf.claim_api_slot(len(keys))
        else:
            start = start_slot or 0
        client = api.GeminiClient(
            keys,
            should_stop=self._stop.is_set,
            on_fallback=lambda slot, _exc, failed=0: self.stage.emit(
                t("API {used} did not respond; trying API {number}...",
                  used=failed, number=slot), operation_id),
            start_slot=start,
        )
        return client, keys, uses_cloud, engine

    def _work(self, wav_path, duration, rms_values, operation_id):
        client, keys, uses_cloud = None, [], False
        kept = None
        try:
            if self.conf.get("skip_silent", True) and rms_values:
                stats = vad.analyse(rms_values, CHUNK_SECONDS,
                                    self.conf["speech_margin_db"])
                if vad.is_silent(stats, self.conf["silence_db"],
                                 self.conf["speech_margin_db"],
                                 self.conf["min_voiced_seconds"]):
                    self.failed.emit(
                        t("No speech detected ({level} dB)",
                          level=round(stats["speech_db"])),
                        operation_id)
                    return
            client, keys, uses_cloud, engine = self._begin_job(
                operation_id, t("Transcribing note…"))
            view = _NoteEngineConf(self.conf, engine)
            lang = (self.conf.note_language() if hasattr(self.conf, "note_language")
                    else self.conf.get("language", "tr"))
            raw = localspeech.transcribe_for(
                view, wav_path,
                language=lang,
                prompt=self.conf.get("transcribe_prompt", ""),
                should_stop=self._stop.is_set,
                client=client,
            )
            kept = self._deliver(raw, wav_path, duration, rms_values,
                                 operation_id, client, keys, uses_cloud, engine)
        except Exception as exc:
            kept = self._fail(exc, uses_cloud, client, keys, operation_id,
                              wav_path=wav_path)
        finally:
            if kept != wav_path:
                self._discard(wav_path)

    def _work_text(self, raw, duration, rms_values, operation_id,
                   start_slot=None, wav_path=None):
        client, keys, uses_cloud = None, [], False
        kept = None
        try:
            client, keys, uses_cloud, _engine = self._begin_job(
                operation_id, t("Organising note…"), start_slot=start_slot)
            kept = self._deliver(raw, wav_path, duration, rms_values,
                                 operation_id, client, keys, uses_cloud, "live")
        except Exception as exc:
            kept = self._fail(exc, uses_cloud, client, keys, operation_id,
                              wav_path=wav_path)
        finally:
            if kept != wav_path:
                self._discard(wav_path)

    def _work_reprocess(self, note_id: str, raw_text: str, operation_id: str):
        client, keys, uses_cloud = None, [], True
        try:
            existing = self.store.get(note_id)
            if existing is None:
                self.failed.emit(t("Note not found."), operation_id)
                return
            source = (raw_text or existing.get("raw_transcript") or existing.get("body") or "").strip()
            if not source:
                self.failed.emit(t("No text to process."), operation_id)
                return
            client, keys, uses_cloud, _engine = self._begin_job(
                operation_id, t("Organising note…"))
            prompt = (self.conf.note_prompt() if hasattr(self.conf, "note_prompt")
                      else cfg.default_note_prompt())
            cleaned_text = client.cleanup(
                source,
                self.conf.get("note_model") or "gemini-3.5-flash-lite",
                prompt,
                reasoning=self.conf.get("note_reasoning", ""),
                allow_empty=True,
            )
            title, body, tags = parse_note_response(cleaned_text, fallback_raw=source)
            if not tags and existing.get("tags"):
                tags = existing["tags"]
            updated = self.store.update_note(
                note_id, title=title, body=body, tags=tags, cleaned=True)
            if updated is None:
                self.failed.emit(t("Note not found."), operation_id)
                return
            self.conf.record_api_success(client.active_slot, len(keys))
            self.finished.emit(updated, "", operation_id)
        except Exception as exc:
            self._fail(exc, uses_cloud, client, keys, operation_id, wav_path=None)

    def _deliver(self, raw, wav_path, duration, rms_values, operation_id,
                 client, keys, uses_cloud, engine):
        conf = self.conf
        raw_clean = (raw or "").strip()
        if conf.get("skip_silent", True) and rms_values:
            stats = vad.analyse(rms_values, CHUNK_SECONDS, conf["speech_margin_db"])
            if vad.is_silent(stats, conf["silence_db"], conf["speech_margin_db"],
                             conf["min_voiced_seconds"]):
                self._discard(wav_path)
                self.failed.emit(
                    t("No speech detected ({level} dB)",
                      level=round(stats["speech_db"])),
                    operation_id)
                return None

        if conf.get("filter_hallucinations", True) and vad.looks_like_hallucination(raw_clean, duration):
            self._discard(wav_path)
            self.failed.emit(
                t("Discarded a stock phrase: “{text}”", text=raw_clean[:60]),
                operation_id)
            return None

        if not raw_clean:
            self._discard(wav_path)
            self.failed.emit(t("No speech detected."), operation_id)
            return None

        warning = ""
        title = derive_title(raw_clean)
        body = raw_clean
        tags: list[str] = []
        cleaned = False

        if conf.get("note_cleanup_enabled", True):
            self.stage.emit(t("Organising note…"), operation_id)
            try:
                prompt = (conf.note_prompt() if hasattr(conf, "note_prompt")
                          else cfg.default_note_prompt())
                response = client.cleanup(
                    raw_clean,
                    conf.get("note_model") or "gemini-3.5-flash-lite",
                    prompt,
                    reasoning=conf.get("note_reasoning", ""),
                    allow_empty=True,
                )
                title, body, tags = parse_note_response(response, fallback_raw=raw_clean)
                cleaned = bool((response or "").strip())
                if uses_cloud:
                    conf.record_api_success(client.active_slot, len(keys))
            except api.Cancelled:
                raise
            except api.ApiError as exc:
                _log.warning("note cleanup failed, keeping raw note (%s)", exc)
                warning = t("Saved raw note; cleanup failed: {error}", error=exc)
                if uses_cloud:
                    conf.record_api_attempt(client.active_slot, len(keys))
        elif uses_cloud and engine != "local":
            conf.record_api_success(client.active_slot, len(keys))

        note = self.store.add_note(
            title=title,
            body=body,
            raw_transcript=raw_clean,
            tags=tags,
            duration=float(duration or 0.0),
            stt_engine=engine,
            cleaned=cleaned,
        )

        kept_here = None
        if wav_path and conf.get("note_keep_audio", False) and os.path.isfile(wav_path):
            kept_here = cfg.rescue_recording(wav_path, "note") or wav_path

        self.finished.emit(note, warning, operation_id)
        return kept_here

    def _recover(self, wav_path, operation_id):
        if wav_path and os.path.isfile(wav_path):
            kept = cfg.rescue_recording(wav_path, "note") or wav_path
            self.recovered.emit(str(kept), operation_id)
            return kept
        return None

    def _fail(self, exc, uses_cloud, client, keys, operation_id, wav_path=None):
        if isinstance(exc, (api.Cancelled, localspeech.Cancelled)):
            kept = self._recover(wav_path, operation_id)
            self.cancelled.emit(operation_id)
            return kept
        if isinstance(exc, (api.ApiError, localspeech.LocalSpeechError)):
            _log.warning("note pipeline failed (%s)", type(exc).__name__)
            if uses_cloud and client is not None and isinstance(exc, api.ApiError):
                self.conf.record_api_attempt(client.active_slot, len(keys))
            message = str(exc)
            if wav_path:
                kept = self._recover(wav_path, operation_id)
                if kept:
                    message = (
                        f"{message}\n"
                        + t("Audio kept: {path}. Reprocess it from {tab}.",
                            path=kept, tab=t("Audio file"))
                    )
                    self.failed.emit(message, operation_id)
                    return kept
            self.failed.emit(message, operation_id)
            return None
        _log.exception("unexpected note pipeline error")
        traceback.print_exc()
        message = t("Unexpected error: {error}", error=exc)
        kept = self._recover(wav_path, operation_id)
        if kept:
            message = (
                f"{message}\n"
                + t("Audio kept: {path}. Reprocess it from {tab}.",
                    path=kept, tab=t("Audio file"))
            )
            self.failed.emit(message, operation_id)
            return kept
        self.failed.emit(message, operation_id)
        return None

    @staticmethod
    def _discard(wav_path):
        if wav_path and os.path.isfile(wav_path):
            try:
                os.unlink(wav_path)
            except OSError:
                pass
