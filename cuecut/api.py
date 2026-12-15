"""The Python integration API (version 1): the names in this module are the contract.

Everything else in the package is internal and may change in any release. Within API version 1 names are only
added; a removal or a changed meaning makes version 2 (see the README, "Integrating your own agent").

    from cuecut import api

    f = api.open_folder("path/to/review")
    for n in f.notes(status="open,doing"):
        f.start(n["id"])
        ...
        f.reply(n["id"], "moved the cut 0.4 s later", done=True)
    f.ready("v04 rendered, all handled")

    what, state = f.wait(timeout=600)      # "handback" | "approved" | "timeout"
    for ev in f.events(since=cursor): ...  # the event feed, events.py

The reviewer's steps (hand back, approve, withdraw an approval) are on the page only, as on the command line.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterator

from . import choices as _choices
from . import config as _config
from . import events as _events
from . import hooks as _hooks
from . import ranked as _ranked
from . import rounds as _rounds
from .config import ConfigError
from .notes import STATUSES, NoteError, NoteStore
from .rounds import GateRefused, RoundError

API_VERSION = 1

__all__ = ["API_VERSION", "STATUSES", "ConfigError", "NoteError", "RoundError", "GateRefused", "Folder",
           "open_folder", "lan_token", "submit"]


class Folder:
    """One review folder: its configuration, notes and round. Every program that writes to a folder (the page
    server, the command line, your own code) goes through one of these, so what is attached to a folder's changes
    applies whoever makes them."""

    def __init__(self, cfg: _config.Config):
        self.config = cfg
        self.store = NoteStore(cfg.state_dir, cfg.title, cfg.folder)
        self.rounds = _rounds.for_config(cfg, self.store)
        self.picks = _choices.Choices(cfg, self.store)
        self.rounds.choices = self.picks if cfg.choices else None
        self.ranked = _ranked.Ranked(cfg, self.store) if cfg.pick else None  # pick mode (ranked.py)
        self.rounds.ranked = self.ranked
        _hooks.attach(self)

    # ------------------------------------------------------------------ what it is
    @property
    def path(self) -> Path:
        """The review folder."""
        return self.config.folder

    @property
    def title(self) -> str:
        return self.config.title

    @property
    def state_dir(self) -> Path:
        """Where notes.json, round.json, events.log and events.jsonl are."""
        return self.config.state_dir

    # ------------------------------------------------------------------ notes
    def notes(self, status: str | None = None) -> list[dict]:
        """The notes in time order; `status` is a comma-separated filter ("open,doing")."""
        return self.store.list(status)

    def note(self, note_id: str) -> dict:
        """One note; KeyError when there is none with that id."""
        return self.store.get(note_id)

    def add(self, t: float, text: str, *, t2: float | None = None, suggest: str = "", cue: str | None = None,
            category: str | None = None, author: str = "agent") -> dict:
        return self.store.create(t, text, t2=t2, suggest=suggest, cue=cue, category=category, author=author)

    def start(self, note_id: str) -> dict:
        """Status doing. Starting on a note picks up a hand-back nobody picked up yet."""
        self.store.get(note_id)
        self.rounds.take("start")
        return self.store.update(note_id, status="doing")

    def reply(self, note_id: str, text: str, *, done: bool = False) -> dict:
        """Write the answer, and with done=True set the status done. Also picks up a waiting hand-back."""
        self.store.get(note_id)
        self.rounds.take("reply")
        fields = {"reply": text}
        if done:
            fields["status"] = "done"
        return self.store.update(note_id, **fields)

    def set_status(self, note_id: str, status: str) -> dict:
        return self.store.update(note_id, status=status)

    # ------------------------------------------------------------------ choices
    def choices(self) -> list[dict]:
        """The spots where candidates are offered (choices.py), in time order, each with `state` (open | picked |
        settled | none) and `pick` ({candidate, at, round, by} or None). [] when review.json names no offer."""
        return self.picks.slots()[0] if self.config.choices else []

    def record_pick(self, slot: str, candidate: str | None, *, by: str) -> dict:
        """Record a pick the reviewer made somewhere else (an earlier tool, a message), so the page shows it; `by`
        says where. candidate None withdraws it. Writes `choice.picked` / `choice.cleared` like a pick on the page.
        Not for the agent's own preference: that is `recommended` on a candidate in the offer."""
        return self.picks.pick(slot, candidate, by=by)

    def pending_picks(self) -> list[dict]:
        """The reviewer's picks the cut does not use yet: [{slot, candidate}]. Apply each, then write `settled`
        (the candidate id) on its slot in the offer file."""
        return self.picks.pending() if self.config.choices else []

    def picks_ranked(self) -> list[str]:
        """Pick mode (review.json `pick`): the item ids the reviewer picked, in rank order; [] otherwise. The ranked
        picks an approval was given with, and each pick's notes, are in round()["approved"]["picks"]."""
        return self.ranked.get() if self.ranked else []

    # ------------------------------------------------------------------ the round
    def round(self) -> dict:
        """Whose move it is: round, turn (wip | reviewer | agent | approved), since, handed_back, taken, message,
        open_notes, to_check, total_notes, open_choices, picked_choices, approve_allowed, approved ({at, round, cut, current, files} or None)."""
        return self.rounds.state()

    def ready(self, message: str = "") -> dict:
        """Return the turn to the reviewer, with one line saying what changed. Runs the `ready` gates first:
        GateRefused (a RoundError) when one refuses. RoundError when the cut is approved."""
        return self.rounds.ready(message)

    def hold(self, message: str = "") -> dict:
        """Show the cut as still in progress (turn `wip`), with one line saying what is missing: the reviewer can
        look, write notes and hand them back, but approval waits for `ready`. RoundError when the cut is approved."""
        return self.rounds.hold(message)

    def wait(self, timeout: float | None = None, poll: float = 0.5) -> tuple[str, dict]:
        """Block until the reviewer hands the round back ("handback", which also records the pick-up) or approves
        the cut ("approved"); ("timeout", state) after `timeout` seconds."""
        return self.rounds.wait(timeout, poll)

    # ------------------------------------------------------------------ the feed
    def events(self, since: int = 0) -> Iterator[dict]:
        """The event feed after seq `since`, oldest first (events.py describes a line)."""
        return _events.read(self.state_dir, since)

    def last_seq(self) -> int:
        return _events.last_seq(self.state_dir / _events.FILE)

    def activity(self) -> dict:
        """What the reviewer has done since the turn last came to them (the agent's last `ready`, or the start), for a
        task list that must show a task as handled before its own next count: {turn, kind, at, notes, picks}.
        kind: "approved" (the cut is approved), "handed_back" (the turn is the agent's), "marked" (the reviewer added
        or changed notes or picks but kept the turn), or None (nothing yet). at: the last reviewer step, or None."""
        st = self.round()
        acts: list[dict] = []
        for ev in self.events():
            if ev["kind"] == "round.ready":
                acts = []
            elif _events.by_reviewer(ev):
                acts.append(ev)
        kind = ("approved" if st["turn"] == "approved" else "handed_back" if st["turn"] == "agent"
                else "marked" if acts else None)
        return {"turn": st["turn"], "kind": kind, "at": acts[-1]["at"] if acts else None,
                "notes": len({e["note"] for e in acts if e["kind"].startswith("note.")}),
                "picks": sum(1 for e in acts if e["kind"] in ("choice.picked", "choice.cleared", "pick.ranked"))}

    # ------------------------------------------------------------------ the page
    def serve(self, port: int = 8791, *, lan: bool = False, idle_exit: int = 0, open_browser: bool = False) -> None:
        """Serve the review page for this folder until stopped (or idle for `idle_exit` seconds)."""
        from .server import serve  # noqa: PLC0415
        serve(self.config, port=port, lan=lan, idle_exit=idle_exit, open_browser=open_browser, folder=self)


def open_folder(path: str | Path, **overrides) -> Folder:
    """Load a review folder (its review.json, if any). `overrides` are the review.json keys the command line can
    set: media, cues, title, lang. ConfigError when there is nothing to review."""
    return Folder(_config.load(path, **overrides))


def submit(path: str | Path, *, title: str | None = None, ready: bool = False, meta: dict | None = None) -> str:
    """Add or refresh a folder on this user's hub; `meta` is free-form text shown there ("" removes a key).
    Returns the entry's key (/hub/open/<key>)."""
    from .hub import submit as _submit  # noqa: PLC0415
    return _submit(path, title=title, ready=ready, meta=meta)


def lan_token() -> str:
    """This user's token for the page's LAN access (`?token=` once per device), shared by every page server."""
    from . import lan_gate  # noqa: PLC0415
    return lan_gate.token()
