"""The round: whose move it is on a review folder, and whether the cut is approved.

Notes say what should change; the round says who acts next. The reviewer marks a cut and hands the round back on the
page; the agent, which was waiting with `cuecut notes <folder> wait`, works through the notes and returns the turn
with `cuecut notes <folder> ready`; when nothing is left the reviewer approves the cut on the page. Nobody has to
tell the agent in a chat that the notes are in.

round.json in the state folder:
    round      1, 2, 3 ...; one more each time the agent returns the turn
    turn       wip | reviewer | agent | approved
    since      when the turn last changed
    handback   {at, signature, open: [note ids]} while the turn is the agent's
    taken      when the agent picked the hand-back up (`wait` returned it, or the agent started on a note)
    message    what the agent said when it returned the turn, or when it put the cut on hold
    approved   {at, round, signature, files: [{path, size, mtime_ns, sha256}]}: exactly which files were approved

Handing back and approving are the reviewer's: they exist on the page and in the HTTP API, not in the command line.
An approval is refused while a note is open or being worked on, and it names the cut by the sha256 of its files; when
one of those files changes afterwards the approval no longer counts and the turn is the reviewer's again.

`wip` is a cut that is still being made: the agent shows it (`cuecut notes <folder> hold "<what is missing>"`) but
does not offer it yet. The reviewer may look and write notes; handing back and approving are refused until the agent
offers the cut with `ready`, which is the only way from `wip` to the reviewer and so runs the `ready` gates. A folder
with no round.json starts as the reviewer's move, as before; `hold` is what makes it `wip`.

events.log gets one line per step, in the same feed as the notes:
    2026-12-03T13:40:00 HOLD r1 "first cut, music missing"
    2026-12-03T14:02:10 HANDBACK r2 open=3
    2026-12-03T14:02:11 PICKUP r2
    2026-12-03T14:20:45 READY r3 "v04 rendered, all three handled"
    2026-12-03T14:31:02 APPROVED r3 cut=1a2b3c4d5e6f files=2
    2026-12-03T15:00:00 REOPENED r3
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Callable

from .notes import NoteStore, _quote, now_iso

TURNS = ("wip", "reviewer", "agent", "approved")
ACTIVE = ("open", "doing")


class RoundError(ValueError):
    pass


class GateRefused(RoundError):
    """A gate (hooks.py) refused `ready` or an approval. `gate` is its name, `output` what it printed."""

    def __init__(self, gate: str, step: str, exit_code: int | None, output: str):
        self.gate, self.step, self.exit_code, self.output = gate, step, exit_code, output
        why = "timed out or could not start" if exit_code is None else f"exit {exit_code}"
        super().__init__(f"gate '{gate}' refused {step} ({why})" + (f":\n{output}" if output else ""))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


class RoundStore:
    def __init__(self, notes: NoteStore, cut_files: Callable[[], list[Path]], folder: Path):
        self.notes = notes
        self.cut_files = cut_files
        self.folder = Path(folder)
        self.path = notes.dir / "round.json"
        # set by api.Folder: runs the gates of a step, returns None or (gate name, exit code, output)
        self.gates: Callable[[str, str], tuple[str, int | None, str] | None] | None = None
        # set by api.Folder: the choices (choices.py) of the folder, or None when it offers none
        self.choices = None
        # set by api.Folder: the ranked picks (ranked.py) of a folder in pick mode, or None
        self.ranked = None

    def _pick_state(self) -> dict | None:
        if not self.ranked:
            return None
        return {"count": self.ranked.count, "picks": self.ranked.get()}

    def _picks_with_notes(self, picks: list[str]) -> list[dict]:
        """The ranked picks as an approval records them: id, rank and the text of every note on that item."""
        notes = self.notes.load()["notes"]
        return [{"id": p, "rank": i, "notes": [n.get("text", "") for n in notes if n.get("cue") == p]}
                for i, p in enumerate(picks, 1)]

    def _page_notes(self) -> list[str]:
        """The text of every open page note (0.4.7: a note with no cue, on the whole board rather than one item)."""
        return [n.get("text", "") for n in self._active(self.notes.load()["notes"]) if not n.get("cue")]

    def _choice_counts(self) -> tuple[list[dict], dict]:
        if not self.choices:
            return [], {"open": 0, "picked": 0}
        slots = self.choices.slots()[0]
        counts = {"open": 0, "picked": 0}
        for s in slots:
            if s["state"] in counts:
                counts[s["state"]] += 1
        return [{"slot": s["id"], "candidate": s["pick"]["candidate"]} for s in slots if s["state"] == "picked"], counts

    # ------------------------------------------------------------------ io
    def _load(self) -> dict:
        doc = {"round": 1, "turn": "reviewer", "since": None, "handback": None, "taken": None, "message": "",
               "approved": None}
        if self.path.exists():
            doc.update(json.loads(self.path.read_text(encoding="utf-8")))
        return doc

    def _save(self, doc: dict) -> None:
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)

    def version(self) -> int:
        return self.path.stat().st_mtime_ns if self.path.exists() else 0

    # ------------------------------------------------------------------ what the round is about
    def _files(self) -> list[Path]:
        seen, out = set(), []
        for p in self.cut_files():
            if p and p.is_file() and p not in seen:
                seen.add(p)
                out.append(p)
        return out

    def _rel(self, p: Path) -> str:
        try:
            return p.relative_to(self.folder).as_posix()
        except ValueError:
            return p.as_posix()

    def _stamps(self) -> list[dict]:
        out = []
        for p in self._files():
            st = p.stat()
            out.append({"path": self._rel(p), "size": st.st_size, "mtime_ns": st.st_mtime_ns})
        return out

    @staticmethod
    def _active(notes: list[dict]) -> list[dict]:
        return [n for n in notes if n.get("status") in ACTIVE]

    @staticmethod
    def _signature(active: list[dict], picks: list[dict] | None = None) -> str:
        rows = sorted((n["id"], n.get("text", ""), n.get("suggest", ""), n.get("t"), n.get("t2")) for n in active)
        if picks:  # only when there are any: a hand-back made before choices existed keeps its signature
            rows.append(sorted((p["slot"], p["candidate"]) for p in picks))
        return hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode("utf-8")).hexdigest()

    def _still_approved(self, approved: dict | None) -> bool:
        if not approved:
            return False
        want = [(f["path"], f["size"], f["mtime_ns"]) for f in approved["files"]]
        return want == [(f["path"], f["size"], f["mtime_ns"]) for f in self._stamps()]

    # ------------------------------------------------------------------ reading
    def state(self) -> dict:
        doc = self._load()
        notes = self.notes.load()["notes"]
        active = self._active(notes)
        turn, approved = doc["turn"], doc["approved"]
        current = self._still_approved(approved)
        if turn == "approved" and not current:
            turn = "reviewer"  # the cut changed after it was approved
        hb = doc["handback"] if turn == "agent" else None
        added = [n["id"] for n in active if n["id"] not in hb["open"]] if hb else []
        picks, cc = self._choice_counts()
        if hb:
            added += [p["slot"] for p in picks if p not in (hb.get("picks") or [])]
        ps = self._pick_state()
        if ps is not None:  # pick mode: Approve takes exactly `count` picks and does not wait for notes
            allowed = turn not in ("approved", "wip") and len(ps["picks"]) == ps["count"] and bool(self._files())
        else:
            allowed = turn not in ("approved", "wip") and not active and not cc["open"] and not cc["picked"] and bool(self._files())
        return {
            "round": doc["round"], "turn": turn, "since": doc["since"],
            "handed_back": hb["at"] if hb else None, "taken": doc["taken"] if hb else None,
            "added": len(added), "message": doc["message"],
            "open_notes": len(active), "to_check": sum(1 for n in notes if n.get("status") == "done"),
            "total_notes": len(notes),
            "open_choices": cc["open"], "picked_choices": cc["picked"],
            "approve_allowed": allowed,
            "approved": approved and {"at": approved["at"], "round": approved["round"],
                                      "cut": approved["signature"][:12], "current": current,
                                      "files": [{"path": f["path"], "sha256": f["sha256"]} for f in approved["files"]],
                                      **({"picks": approved["picks"]} if approved.get("picks") else {}),
                                      **({"page_notes": approved["page_notes"]} if approved.get("page_notes") else {})},
            **({"pick": ps} if ps is not None else {}),
        }

    def _gate(self, step: str, message: str = "") -> None:
        """Run the step's gates before anything changes; a refusal is recorded and raised as GateRefused."""
        refused = self.gates(step, message) if self.gates else None
        if not refused:
            return
        name, code, output = refused
        output = output.strip()[:4000]
        with self.notes._locked():
            rnd = self._load()["round"]
            self.notes._event("GATE", f"r{rnd}", f"{_quote(name)} refused {step} exit={code}",
                              ev_kind="gate.failed", rnd=rnd,
                              data={"gate": name, "before": step, "exit": code, "output": output})
        raise GateRefused(name, step, code, output)

    # ------------------------------------------------------------------ the reviewer's steps
    def handback(self) -> tuple[dict, bool]:
        """The reviewer is done marking. True when this made a new hand-back, False when nothing changed since
        the last one."""
        with self.notes._locked():
            doc = self._load()
            if doc["turn"] == "approved" and self._still_approved(doc["approved"]):
                raise RoundError("this cut is approved; withdraw the approval before handing it back")
            if doc["turn"] == "wip":
                raise RoundError("this cut is still in progress: the agent has not offered it yet. Notes can be "
                                 "written; hand back once it is offered")
            active = self._active(self.notes.load()["notes"])
            if self.ranked and not active:
                raise RoundError("nothing to hand back: write a note on an item first (to approve the picks, Approve)")
            picks = self._choice_counts()[0]
            sig = self._signature(active, picks)
            if doc["turn"] == "agent" and doc["handback"] and doc["handback"]["signature"] == sig:
                made = False
            else:
                stamp = now_iso()
                if doc["turn"] != "agent":
                    doc["turn"], doc["since"] = "agent", stamp
                doc["handback"] = {"at": stamp, "signature": sig, "open": [n["id"] for n in active]}
                if picks:
                    doc["handback"]["picks"] = picks
                doc["taken"], doc["approved"] = None, None
                self._save(doc)
                ranked = self.ranked.get() if self.ranked else None
                self.notes._event("HANDBACK", f"r{doc['round']}", f"open={len(active)}"
                                  + (f" picks={len(picks)}" if picks else ""), ev_kind="round.handback",
                                  rnd=doc["round"],
                                  data={"open": doc["handback"]["open"], **({"picks": picks} if picks else {}),
                                        **({"ranked": ranked} if ranked is not None else {})})
                made = True
        return self.state(), made

    def approve(self) -> dict:
        """The reviewer accepts the cut as it is on disk now (in pick mode: the ranked picks, with their notes)."""
        if self._load()["turn"] == "wip":
            raise RoundError("this cut is still in progress: the agent has not offered it yet")
        ranked = self.ranked.get() if self.ranked else None
        if ranked is not None and len(ranked) != self.ranked.count:
            raise RoundError(f"pick {self.ranked.count} item(s) before approving ({len(ranked)} picked)")
        active = self._active(self.notes.load()["notes"])
        if active and ranked is None:
            ids = ", ".join(n["id"] for n in active[:6])
            raise RoundError(f"{len(active)} note(s) still open ({ids}); hand the round back and approve when "
                             "they are handled")
        cc = self._choice_counts()[1]
        if cc["open"] or cc["picked"]:
            raise RoundError(f"{cc['open']} choice(s) still open and {cc['picked']} pick(s) not in the cut yet; "
                             "pick, hand the round back, and approve once the agent has put them in")
        before = self._stamps()
        if not before:
            raise RoundError("nothing to approve: none of the files this page plays exists")
        self._gate("approve")
        before = self._stamps()  # a gate may take a while; approve what is on disk once it passed
        hashes = {self._rel(p): sha256_file(p) for p in self._files()}  # outside the lock: a long video takes a while
        with self.notes._locked():
            if self._stamps() != before:
                raise RoundError("the cut changed while it was being approved; look at the new one and approve again")
            if ranked is None and self._active(self.notes.load()["notes"]):
                raise RoundError("a note was opened while the cut was being approved")
            if ranked is not None and self.ranked.get() != ranked:
                raise RoundError("the picks changed while they were being approved; approve again")
            doc = self._load()
            if doc["turn"] == "wip":
                raise RoundError("the agent put the cut on hold while it was being approved")
            files = [{**f, "sha256": hashes[f["path"]]} for f in before]
            text = "|".join(f"{f['path']}={f['sha256']}" for f in files) + (f"|picks={','.join(ranked)}" if ranked else "")
            sig = hashlib.sha256(text.encode("utf-8")).hexdigest()
            stamp = now_iso()
            approved = {"at": stamp, "round": doc["round"], "signature": sig, "files": files}
            if ranked is not None:
                approved["picks"] = self._picks_with_notes(ranked)
                if self._page_notes():
                    approved["page_notes"] = self._page_notes()
            doc.update({"turn": "approved", "since": stamp, "handback": None, "taken": None, "approved": approved})
            self._save(doc)
            self.notes._event("APPROVED", f"r{doc['round']}", f"cut={sig[:12]} files={len(files)}"
                              + (f" picks={','.join(ranked)}" if ranked else ""),
                              ev_kind="round.approved", rnd=doc["round"],
                              data={"signature": sig, "files": [{k: f[k] for k in ("path", "size", "sha256")}
                                                                for f in files],
                                    **({"picks": approved["picks"]} if ranked is not None else {}),
                                    **({"page_notes": approved["page_notes"]} if approved.get("page_notes") else {})})
        return self.state()

    def reopen(self) -> dict:
        """The reviewer withdraws an approval."""
        with self.notes._locked():
            doc = self._load()
            if doc["turn"] != "approved":
                raise RoundError("this cut is not approved")
            doc.update({"turn": "reviewer", "since": now_iso(), "approved": None})
            self._save(doc)
            self.notes._event("REOPENED", f"r{doc['round']}", ev_kind="round.reopened", rnd=doc["round"],
                              data={"reason": "reviewer"})
        return self.state()

    # ------------------------------------------------------------------ the agent's steps
    def take(self, by: str = "start") -> bool:
        """The agent has seen the hand-back. True the first time for each hand-back. `by`: wait, start or reply."""
        with self.notes._locked():
            doc = self._load()
            if doc["turn"] != "agent" or doc["taken"]:
                return False
            doc["taken"] = now_iso()
            self._save(doc)
            self.notes._event("PICKUP", f"r{doc['round']}", ev_kind="round.pickup", rnd=doc["round"], data={"by": by})
        return True

    def hold(self, message: str = "") -> dict:
        """The agent shows the cut as still in progress (`wip`): the reviewer can look and write notes, but cannot
        hand back or approve until the agent offers it with `ready`. Refused on an approved cut. Runs no gate."""
        message = " ".join((message or "").split())
        with self.notes._locked():
            doc = self._load()
            if doc["turn"] == "approved" and self._still_approved(doc["approved"]):
                raise RoundError("this cut is approved; withdraw the approval before putting it on hold")
            if doc["turn"] == "wip" and doc["message"] == message:
                return self.state()
            if doc["turn"] != "wip":
                doc["since"] = now_iso()
            doc.update({"turn": "wip", "handback": None, "taken": None, "message": message})
            self._save(doc)
            self.notes._event("HOLD", f"r{doc['round']}", _quote(message) if message else "", ev_kind="round.hold",
                              rnd=doc["round"], data={"message": message})
        return self.state()

    def ready(self, message: str = "") -> dict:
        """The agent returns the turn: the notes are handled, or a new cut is there to look at. From `wip` this is
        the offer: the turn becomes the reviewer's and the round number stays."""
        message = " ".join((message or "").split())
        doc = self._load()
        if doc["turn"] == "approved" and self._still_approved(doc["approved"]):
            raise RoundError("this cut is approved; there is nothing to return")
        self._gate("ready", message)
        with self.notes._locked():
            doc = self._load()
            if doc["turn"] == "approved" and self._still_approved(doc["approved"]):
                raise RoundError("this cut is approved; there is nothing to return")
            if doc["turn"] == "agent":
                doc["round"] += 1
            if doc["turn"] != "reviewer":
                doc["since"] = now_iso()
            doc.update({"turn": "reviewer", "handback": None, "taken": None, "message": message})
            self._save(doc)
            self.notes._event("READY", f"r{doc['round']}", _quote(message) if message else "", ev_kind="round.ready",
                              rnd=doc["round"], data={"message": message})
        return self.state()

    def wait(self, timeout: float | None = None, poll: float = 0.5) -> tuple[str, dict]:
        """Block until the reviewer hands the round back or approves the cut.

        Returns ("handback", state) and marks the hand-back taken, ("approved", state), or ("timeout", state).
        A hand-back nobody has taken yet is returned at once; one already taken is not returned again, so an agent
        that calls `wait` in a loop is woken once per hand-back.
        """
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            st = self.state()
            if st["turn"] == "agent" and not st["taken"]:
                self.take("wait")
                return "handback", self.state()
            if st["turn"] == "approved":
                return "approved", st
            if deadline is not None and time.monotonic() >= deadline:
                return "timeout", st
            time.sleep(poll)


def for_config(cfg, notes: NoteStore | None = None) -> RoundStore:
    """The round of a review folder: the files it is about are the ones the page plays."""
    notes = notes or NoteStore(cfg.state_dir, cfg.title, cfg.folder)

    def cut_files() -> list[Path]:
        r = cfg.remotion
        return [p for p in (cfg.media, cfg.audio, cfg.cues, r and r.entry, r and r.props) if p] \
            + [p for it in cfg.items for p in it["images"]] \
            + ([cfg.folder / "review.json"] if cfg.pick else [])  # board: every picture; pick: the items' text too

    store = RoundStore(notes, cut_files, cfg.root)
    if cfg.pick:  # pick mode follows the folder, however its round is reached
        from .ranked import Ranked  # noqa: PLC0415
        store.ranked = Ranked(cfg, notes)
    return store
