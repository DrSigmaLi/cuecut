"""The notes store: one notes.json per review folder plus an append-only events.log.

notes.json is the state; events.log is the feed an agent follows (`cuecut notes <folder> tail`). Every change
goes through `NoteStore`, which serialises writers inside one process with a lock and across processes with an
exclusive lock file, and replaces notes.json atomically, so the page and the CLI can write at the same time.

A note:
    id        "n0001"
    t         start time in seconds
    t2        end time in seconds, or null for a point note
    text      what the reviewer wrote
    suggest   optional replacement text for the line under the note (an edit request)
    cue       optional id of the cue (subtitle line) the note was made on
    status    open -> doing -> done -> checked
              open:    new, nobody has started on it
              doing:   someone (usually the agent) is working on it
              done:    handled; the reviewer should look again
              checked: the reviewer looked and agrees
    reply     the answer written by whoever handled it
    category  optional free label ("pacing", "audio", ...)
    author    "reviewer" for notes made on the page, or what the CLI was told
    created, updated   ISO timestamps (local time, seconds)

events.log, one line per change:
    2026-12-02T10:04:31 NEW n0003 t=12.40 "the cut here is too early"
    2026-12-02T10:09:02 UPD n0003 status=doing
    2026-12-02T10:15:47 UPD n0003 status=done reply="moved the cut 0.4 s later"
    2026-12-02T10:16:10 DEL n0003

The same change also goes to events.jsonl, the feed for programs (events.py).
"""
from __future__ import annotations

import json
import os
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import events

STATUSES = ("open", "doing", "done", "checked")
EDITABLE = ("text", "suggest", "status", "reply", "category", "t", "t2")


def now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def _quote(s: str, limit: int = 160) -> str:
    s = " ".join(str(s).split())
    if len(s) > limit:
        s = s[: limit - 1] + "…"
    return json.dumps(s, ensure_ascii=False)


class NoteError(ValueError):
    pass


class NoteStore:
    def __init__(self, state_dir: Path, title: str = "", folder: Path | None = None):
        self.dir = Path(state_dir)
        self.folder = Path(folder) if folder else self.dir.parent  # the review folder, named in every event
        self.path = self.dir / "notes.json"
        self.log = self.dir / "events.log"
        self.lockfile = self.dir / ".notes.lock"
        self.title = title
        self._lock = threading.Lock()
        # called with each event after it is written and the lock is released (hooks.py attaches here)
        self.listeners: list[Callable[[dict], None]] = []
        self._pending: list[dict] = []

    # ------------------------------------------------------------------ locking
    @contextmanager
    def _locked(self, timeout: float = 10.0):
        self.dir.mkdir(parents=True, exist_ok=True)
        with self._lock:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    fd = os.open(self.lockfile, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                    break
                except (FileExistsError, PermissionError) as e:
                    # Windows answers PermissionError, not FileExistsError, while another writer's
                    # lock file is being deleted; elsewhere a PermissionError is a real refusal
                    if isinstance(e, PermissionError) and (os.name != "nt" or not self.dir.is_dir()):
                        raise
                    try:  # a lock left by a crashed writer is stale after 30 s
                        if time.time() - self.lockfile.stat().st_mtime > 30:
                            self.lockfile.unlink()
                            continue
                    except FileNotFoundError:
                        continue
                    if time.monotonic() > deadline:
                        raise TimeoutError(f"{self.lockfile} is held by another writer")
                    time.sleep(0.02)
            try:
                os.write(fd, str(os.getpid()).encode())
                os.close(fd)
                yield
            finally:
                try:
                    self.lockfile.unlink()
                except FileNotFoundError:
                    pass
            done, self._pending = self._pending, []
        for ev in done:  # outside the lock: a listener may read the folder or take its time
            for fn in list(self.listeners):
                try:
                    fn(ev)
                except Exception:  # noqa: BLE001 - a listener never undoes or blocks a change
                    pass

    # ------------------------------------------------------------------ io
    def load(self) -> dict:
        if not self.path.exists():
            return {"title": self.title, "notes": []}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _save(self, doc: dict) -> None:
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)

    def _event(self, kind: str, nid: str, extra: str = "", *, ev_kind: str | None = None,
               rnd: int | None = None, note: str | None = None, data: dict | None = None) -> None:
        """Write one change to both feeds. Called with the lock held. `kind nid extra` is the events.log line;
        `ev_kind`, `rnd`, `note`, `data` the events.jsonl line (events.py)."""
        line = f"{now_iso()} {kind} {nid}" + (f" {extra}" if extra else "")
        with self.log.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
        if ev_kind:
            if rnd is None:
                rnd = self.current_round()
            self._pending.append(events.append(self.dir, self.folder, ev_kind, rnd, note, data or {}))

    def current_round(self) -> int:
        try:
            return int(json.loads((self.dir / "round.json").read_text(encoding="utf-8")).get("round") or 1)
        except (FileNotFoundError, ValueError, TypeError):
            return 1

    def version(self) -> int:
        return self.path.stat().st_mtime_ns if self.path.exists() else 0

    # ------------------------------------------------------------------ operations
    def list(self, status: str | None = None) -> list[dict]:
        notes = self.load()["notes"]
        if status:
            wanted = set(status.split(","))
            notes = [n for n in notes if n.get("status") in wanted]
        return sorted(notes, key=lambda n: (n.get("t") or 0, n["id"]))

    def get(self, nid: str) -> dict:
        for n in self.load()["notes"]:
            if n["id"] == nid:
                return n
        raise KeyError(nid)

    def create(self, t: float, text: str, t2: float | None = None, suggest: str = "", cue: str | None = None,
               category: str | None = None, author: str = "reviewer") -> dict:
        text = (text or "").strip()
        if not text and not (suggest or "").strip():
            raise NoteError("a note needs text or a suggested replacement")
        t = _time(t, "t")
        t2 = None if t2 is None else _time(t2, "t2")
        if t2 is not None and t2 < t:
            t, t2 = t2, t
        with self._locked():
            doc = self.load()
            nums = [int(n["id"][1:]) for n in doc["notes"] if n.get("id", "").startswith("n") and n["id"][1:].isdigit()]
            # an id is never given twice, also after a delete: events.log would otherwise name two notes alike
            doc["last_id"] = max([int(doc.get("last_id") or 0), *nums]) + 1
            stamp = now_iso()
            note = {"id": f"n{doc['last_id']:04d}", "t": t, "t2": t2, "text": text,
                    "suggest": (suggest or "").strip(), "cue": cue, "status": "open", "reply": "",
                    "category": category or None, "author": author, "created": stamp, "updated": stamp}
            doc["notes"].append(note)
            doc.setdefault("title", self.title)
            self._save(doc)
            span = f"t={t:.2f}" + (f"-{t2:.2f}" if t2 is not None else "")
            extra = f"{span} {_quote(text)}" + (f" suggest={_quote(note['suggest'])}" if note["suggest"] else "")
            self._event("NEW", note["id"], extra, ev_kind="note.created", note=note["id"], data=dict(note))
        return note

    def update(self, nid: str, **fields) -> dict:
        bad = set(fields) - set(EDITABLE)
        if bad:
            raise NoteError(f"cannot change {', '.join(sorted(bad))}")
        if "status" in fields and fields["status"] not in STATUSES:
            raise NoteError(f"status must be one of {', '.join(STATUSES)}")
        for k in ("t", "t2"):
            if k in fields and fields[k] is not None:
                fields[k] = _time(fields[k], k)
        with self._locked():
            doc = self.load()
            for n in doc["notes"]:
                if n["id"] == nid:
                    break
            else:
                raise KeyError(nid)
            changed = {k: v for k, v in fields.items() if n.get(k) != v}
            if not changed:
                return n
            n.update(changed)
            n["updated"] = now_iso()
            self._save(doc)
            parts = []
            for k, v in changed.items():
                parts.append(f"{k}={v}" if k in ("status", "t", "t2", "category") else f"{k}={_quote(v or '')}")
            self._event("UPD", nid, " ".join(parts), ev_kind="note.updated", note=nid, data={"changed": changed})
        return n

    def delete(self, nid: str) -> None:
        with self._locked():
            doc = self.load()
            keep = [n for n in doc["notes"] if n["id"] != nid]
            if len(keep) == len(doc["notes"]):
                raise KeyError(nid)
            doc["notes"] = keep
            self._save(doc)
            self._event("DEL", nid, ev_kind="note.deleted", note=nid)

    def counts(self) -> dict:
        out = {s: 0 for s in STATUSES}
        for n in self.load()["notes"]:
            out[n.get("status", "open")] = out.get(n.get("status", "open"), 0) + 1
        return out


def _time(v, name: str) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise NoteError(f"{name} must be a number of seconds") from None
    if f < 0 or f != f:
        raise NoteError(f"{name} must be >= 0")
    return round(f, 3)
