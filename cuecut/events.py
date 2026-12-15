"""The event feed: events.jsonl, one JSON object per line, for programs that follow a review folder.

events.log (notes.py) is the same feed written for a person to read. Every change writes one line to each, inside
the same lock, so the two never disagree. A program reads events.jsonl, not events.log.

A line (integration API v1):
    {"v": 1, "seq": 42, "at": "2026-12-04T14:02:10+11:00", "kind": "round.handback",
     "folder": "/work/cut_a", "round": 2, "note": null, "data": {"open": ["n0003", "n0007"]}}

    v       schema version of the line
    seq     per review folder: 1, 2, 3 ... in the order the changes happened; never reused
    at      local time with its UTC offset
    kind    one of KINDS below
    folder  the review folder, absolute, with forward slashes
    round   the round number when it happened
    note    the note id for note.* kinds, else null
    data    what the kind carries, below. Consumers ignore keys they do not know: new keys may appear within v1.

Kinds and their data:
    note.created     the whole note
    note.updated     {"changed": {field: new value, ...}}
    note.deleted     {}
    round.handback   {"open": [note ids], "picks": [{slot, candidate}]}   the reviewer handed the round back;
                     picks: the choices picked and not yet in the cut
    round.pickup     {"by": "wait" | "start" | "reply"}           the agent picked the hand-back up
    round.hold       {"message": "..."}                           the agent showed the cut as still in progress (wip)
    round.ready      {"message": "..."}                           the agent returned the turn
    round.approved   {"signature": "...", "files": [{path, size, sha256}]}
    round.reopened   {"reason": "reviewer"}                       the reviewer withdrew an approval
    gate.failed      {"gate": name, "before": "ready" | "approve", "exit": code or null, "output": "..."}
                     a gate (hooks.py) refused the step; nothing else changed
    choice.picked    {"slot": id, "candidate": id, "previous": id or null, "label": "..."}
                     the reviewer picked a candidate for a spot in the cut (choices.py); the agent applies it
    choice.cleared   {"slot": id, "previous": id}                 the reviewer withdrew a pick
    pick.ranked      {"picks": [item ids in rank order]}          pick mode: the reviewer's ranking changed (ranked.py)

An approval that stops counting because a file changed writes no event: `cuecut notes <folder> round` shows it
(`approved.current` is false). Follow the feed from a cursor (`cuecut notes <folder> tail --json --since <seq>`) to
see every event at least once; a hook (hooks.py) is only a wake-up.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Iterator

VERSION = 1
KINDS = {
    "note.created": ("id", "t", "text", "status"),
    "note.updated": ("changed",),
    "note.deleted": (),
    "round.handback": ("open",),
    "round.pickup": ("by",),
    "round.hold": ("message",),
    "round.ready": ("message",),
    "round.approved": ("signature", "files"),
    "round.reopened": ("reason",),
    "gate.failed": ("gate", "before", "exit", "output"),
    "choice.picked": ("slot", "candidate", "previous"),
    "choice.cleared": ("slot", "previous"),
    "pick.ranked": ("picks",),
}
FILE = "events.jsonl"
# A note change that only the agent makes: a reply, or the status it sets while it works. Every other change, and
# every kind in REVIEWER_KINDS, is the reviewer's.
AGENT_STATUSES = ("doing", "done")
REVIEWER_KINDS = ("note.created", "note.deleted", "round.handback", "round.approved", "round.reopened",
                  "choice.picked", "choice.cleared", "pick.ranked")


def by_reviewer(ev: dict) -> bool:
    """Whether an event is a step the reviewer took (api.Folder.activity)."""
    kind = ev.get("kind")
    if kind in REVIEWER_KINDS:
        return True
    if kind != "note.updated":
        return False
    changed = dict((ev.get("data") or {}).get("changed") or {})
    changed.pop("reply", None)
    if changed.get("status") in AGENT_STATUSES:
        changed.pop("status")
    return bool(changed)


def now_iso_tz() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def last_seq(path: Path) -> int:
    """The seq of the last line, reading only the end of the file."""
    try:
        with path.open("rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            back = min(size, 8192)
            while True:
                f.seek(size - back)
                lines = f.read(back).splitlines()
                # the first line of the block may be cut, unless the block starts the file
                usable = lines if back == size else lines[1:]
                for raw in reversed(usable):
                    raw = raw.strip()
                    if raw:
                        try:
                            return int(json.loads(raw)["seq"])
                        except (ValueError, KeyError, TypeError):
                            continue
                if back == size:
                    return 0
                back = min(size, back * 4)
    except FileNotFoundError:
        return 0


def append(state_dir: Path, folder: Path, kind: str, rnd: int, note: str | None, data: dict) -> dict:
    """Write one event. The caller holds the folder's lock, which is what keeps seq in order."""
    if kind not in KINDS:
        raise ValueError(f"unknown event kind {kind}")
    path = Path(state_dir) / FILE
    ev = {"v": VERSION, "seq": last_seq(path) + 1, "at": now_iso_tz(), "kind": kind,
          "folder": Path(folder).resolve().as_posix(), "round": int(rnd), "note": note, "data": data}
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(ev, ensure_ascii=False) + "\n")
    return ev


def read(state_dir: Path, since: int = 0) -> Iterator[dict]:
    """The events after seq `since`, oldest first. A line that is not complete JSON (being written) ends the read."""
    path = Path(state_dir) / FILE
    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as f:
        for raw in f:
            if not raw.endswith("\n"):
                return
            try:
                ev = json.loads(raw)
            except ValueError:
                return
            if ev.get("seq", 0) > since:
                yield ev


def check(ev: dict) -> list[str]:
    """What is wrong with an event line, against v1. Empty when it is valid. Used by the tests."""
    errs = []
    for key, typ in (("v", int), ("seq", int), ("at", str), ("kind", str), ("folder", str), ("round", int),
                     ("data", dict)):
        if not isinstance(ev.get(key), typ):
            errs.append(f"{key} must be {typ.__name__}")
    if "note" not in ev or not (ev["note"] is None or isinstance(ev["note"], str)):
        errs.append("note must be a string or null")
    kind = ev.get("kind")
    if kind not in KINDS:
        errs.append(f"unknown kind {kind}")
    else:
        if kind.startswith("note.") and not ev.get("note"):
            errs.append("a note.* event names its note")
        for key in KINDS[kind]:
            if key not in (ev.get("data") or {}):
                errs.append(f"{kind} data lacks {key}")
    try:
        if datetime.fromisoformat(ev.get("at", "")).utcoffset() is None:
            errs.append("at has no UTC offset")
    except (TypeError, ValueError):
        errs.append("at is not ISO 8601")
    return errs
