"""Choices: spots in the cut where the agent offers candidates (footage, a photo, a sound) and the reviewer picks one.

The agent writes the offer; the reviewer previews the candidates on the page and picks; the pick goes to the event
feed (`choice.picked`), and the agent puts the picked file into the cut, then marks the spot settled. CueCut never
downloads, copies or applies anything: what a pick means is the agent's business.

review.json names the offer file (relative to the folder, or to `root` when it is set):

    {"choices": "choices.json"}

The offer file, written only by the agent (CueCut only reads it, and reloads it when it changes):

    {"slots": [
      {"id": "B03",                       unique within the file; letters, digits and . _ - :
       "t": 52.1, "t2": 58.0,             where in the cut, in seconds; t2 optional
       "label": "A harbour at dawn",        short, shown on the timeline
       "need": "...",                     optional: what the spot must show
       "why": "...",                      optional: the agent's note on the offer (what was searched, what is missing)
       "current": "assets/x.mp4",         optional: what the cut uses there now
       "placeholder": true,               optional: the cut shows a stand-in there
       "settled": "lib:1042",       optional: the candidate the cut now uses; the agent sets it once applied
       "candidates": [                    best first
         {"id": "lib:1042",         unique within the slot
          "title": "Boats leaving the harbour",
          "kind": "video",                video | image | audio
          "thumb": "...",                 optional: a picture for the card
          "preview": "...",               optional: what the Preview button plays or shows
          "start": 3.5,                   optional: where the preview starts, seconds
          "source": "https://...",        optional: the page the candidate comes from (opened in a new tab)
          "facts": ["1920x1080", "12 s", "licence ok"],   optional: short facts shown on the card
          "note": "...",                  optional: why it fits, what to check
          "recommended": true}]}]}        optional: the agent's pick, if it has one

`thumb` and `preview` are one of:
    an http(s) URL            loaded by the browser directly
    a relative path           a file inside the folder (or its root), served like the media
    an absolute path          served only when it lies in a choice folder (below); otherwise it is dropped

A choice folder is a folder outside the review folder whose files an offer may show (a media library, say). It is
named in `choice_dirs`, a list of absolute paths, in <home>/config.json (this user's own file: no trust needed) or
in review.json (runs only once the folder is trusted, `cuecut trust`, like hooks: a review folder from someone else
must not expose your disk). Its files are served read-only under /choice-files/<n>/.

The reviewer's picks are CueCut's: <state_dir>/picks.json, written under the notes lock, each change one event
(`choice.picked`, `choice.cleared`) in both feeds. A slot's state, computed:
    settled   the cut uses a candidate (`settled`) and no newer pick asks for another one
    picked    the reviewer picked a candidate the cut does not use yet: the agent's move
    open      candidates are offered and nothing is picked: the reviewer's move
    none      no candidates (the agent may say why): nothing to do on the page

A pick that is not settled counts toward a hand-back like an open note, and an open or picked slot blocks an approval.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from urllib.parse import quote

from .notes import NoteError, _quote, now_iso

KINDS = ("video", "image", "audio")
ID = re.compile(r"^[A-Za-z0-9._:\-]{1,80}$")
PICKS = "picks.json"


class ChoiceError(NoteError):
    pass


# ---------------------------------------------------------------------- reading the offer
def load_offer(path: Path | None) -> tuple[list[dict], str | None]:
    """The slots of the offer file, checked, and the first problem found (None when it is clean). A slot or a
    candidate that is malformed is dropped, not fatal: the rest of the page keeps working."""
    if not path:
        return [], None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [], None  # not written yet
    except ValueError as e:
        return [], f"{path.name}: not valid JSON ({e})"
    raw = doc.get("slots") if isinstance(doc, dict) else None
    if not isinstance(raw, list):
        return [], f"{path.name}: needs a list `slots`"
    out, seen, problem = [], set(), None
    for i, s in enumerate(raw):
        err = _slot_error(s, seen)
        if err:
            problem = problem or f"{path.name}: slots[{i}]: {err}"
            continue
        seen.add(s["id"])
        cands, cseen = [], set()
        for j, c in enumerate(s.get("candidates") or []):
            cerr = _cand_error(c, cseen)
            if cerr:
                problem = problem or f"{path.name}: slots[{i}].candidates[{j}]: {cerr}"
                continue
            cseen.add(c["id"])
            cands.append(c)
        out.append({**s, "candidates": cands})
    return out, problem


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0


def _slot_error(s, seen) -> str | None:
    if not isinstance(s, dict):
        return "must be an object"
    if not isinstance(s.get("id"), str) or not ID.match(s["id"]):
        return "id must be 1-80 letters, digits or . _ - :"
    if s["id"] in seen:
        return f"id {s['id']} given twice"
    if not _num(s.get("t")):
        return "t must be a number of seconds >= 0"
    if s.get("t2") is not None and not _num(s["t2"]):
        return "t2 must be a number of seconds >= 0"
    if s.get("candidates") is not None and not isinstance(s["candidates"], list):
        return "candidates must be a list"
    return None


def _cand_error(c, seen) -> str | None:
    if not isinstance(c, dict):
        return "must be an object"
    if not isinstance(c.get("id"), str) or not c["id"].strip() or len(c["id"]) > 200:
        return "id must be a non-empty string"
    if c["id"] in seen:
        return f"id {c['id']} given twice"
    if c.get("kind") is not None and c["kind"] not in KINDS:
        return f"kind must be one of {', '.join(KINDS)}"
    if c.get("start") is not None and not _num(c["start"]):
        return "start must be a number of seconds >= 0"
    if c.get("facts") is not None and not (isinstance(c["facts"], list) and all(isinstance(x, str) for x in c["facts"])):
        return "facts must be a list of strings"
    return None


# ---------------------------------------------------------------------- where thumbnails and previews come from
def choice_dirs(cfg) -> list[Path]:
    """The folders outside the review folder an offer may show files from: this user's, then the folder's own when
    it is trusted. A broken config.json gives none (its error shows where the hooks would run)."""
    from . import hooks  # noqa: PLC0415 - hooks imports config; keep the import light
    out = []
    try:
        home = hooks.home_config().get("choice_dirs") or []
    except ValueError:
        home = []
    own = cfg.choice_dirs if hooks.is_trusted(cfg) else []
    for d in [*home, *own]:
        if isinstance(d, str) and d.strip():
            p = Path(d).expanduser()
            if p.is_absolute() and p.resolve() not in out:
                out.append(p.resolve())
    return out


def url_for(cfg, ref, dirs: list[Path]) -> str | None:
    """The URL the page loads for a thumb or preview reference, or None when it may not be shown."""
    if not isinstance(ref, str) or not ref.strip():
        return None
    ref = ref.strip()
    if ref.startswith(("http://", "https://")):
        return ref
    p = Path(ref)
    if not p.is_absolute():
        p = (cfg.root / ref).resolve()
        if not p.is_relative_to(cfg.root) or not p.is_file():
            return None
        return "/files/" + quote(p.relative_to(cfg.root).as_posix())
    p = p.resolve()
    for i, d in enumerate(dirs):
        if p.is_relative_to(d) and p.is_file():
            return f"/choice-files/{i}/" + quote(p.relative_to(d).as_posix())
    return None


def choice_file(dirs: list[Path], index: str, rel: str) -> Path | None:
    """The file behind /choice-files/<index>/<rel>, or None."""
    from urllib.parse import unquote  # noqa: PLC0415
    if not index.isdigit() or int(index) >= len(dirs):
        return None
    d = dirs[int(index)]
    p = (d / unquote(rel)).resolve()
    return p if p.is_relative_to(d) and p.is_file() else None


# ---------------------------------------------------------------------- the reviewer's picks
class Choices:
    """The offer of one review folder, merged with the reviewer's picks."""

    def __init__(self, cfg, store):
        self.cfg = cfg
        self.store = store  # the folder's NoteStore: its lock and its two feeds
        self.path = store.dir / PICKS

    def _picks(self) -> dict:
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
            return doc if isinstance(doc, dict) else {}
        except (FileNotFoundError, ValueError):
            return {}

    def _save(self, doc: dict) -> None:
        self.store.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)

    def version(self) -> str:
        def stamp(p):
            try:
                return p.stat().st_mtime_ns if p else 0
            except OSError:
                return 0
        return f"{stamp(self.cfg.choices)}-{stamp(self.path)}"

    @staticmethod
    def state_of(slot: dict, pick: dict | None) -> str:
        """A pick the offer no longer has (`gone`) on a slot the agent has settled is answered: the agent replaced
        that candidate and says what the cut uses. Counting it as waiting would block approval for good, since only
        the reviewer can change a pick. The pick stays, flagged, and the reviewer may still pick again."""
        if pick and pick.get("candidate") != slot.get("settled") and not (pick.get("gone") and slot.get("settled")):
            return "picked"
        if slot.get("settled"):
            return "settled"
        return "open" if slot["candidates"] else "none"

    def slots(self, urls: bool = False) -> tuple[list[dict], str | None]:
        """Every slot with its `state` and `pick` ({candidate, at, round} or None), in time order. With urls=True
        each candidate also gets `thumbUrl` and `previewUrl` for the page."""
        slots, problem = load_offer(self.cfg.choices)
        picks = self._picks()
        dirs = choice_dirs(self.cfg) if urls else []
        out = []
        for s in slots:
            pick = picks.get(s["id"])
            if pick and not any(c["id"] == pick.get("candidate") for c in s["candidates"]):
                pick = dict(pick, gone=True)  # the agent's new offer no longer has it; still the reviewer's word
            s = {**s, "state": self.state_of(s, pick), "pick": pick}
            if urls:
                s["candidates"] = [{**c, "thumbUrl": url_for(self.cfg, c.get("thumb"), dirs),
                                    "previewUrl": url_for(self.cfg, c.get("preview"), dirs)} for c in s["candidates"]]
            out.append(s)
        out.sort(key=lambda s: (s["t"], s["id"]))
        return out, problem

    def counts(self) -> dict:
        out = {"open": 0, "picked": 0, "settled": 0, "none": 0}
        for s in self.slots()[0]:
            out[s["state"]] += 1
        return out

    def pending(self) -> list[dict]:
        """Picks the cut does not use yet: [{slot, candidate}], the agent's to apply."""
        return [{"slot": s["id"], "candidate": s["pick"]["candidate"]} for s in self.slots()[0] if s["state"] == "picked"]

    def pick(self, slot_id: str, candidate: str | None, by: str = "reviewer") -> dict:
        """Record the reviewer's pick for a slot; candidate None withdraws it. Returns the slot as `slots` gives it."""
        slots, _ = load_offer(self.cfg.choices)
        slot = next((s for s in slots if s["id"] == slot_id), None)
        if slot is None:
            raise ChoiceError(f"no choice {slot_id}")
        if candidate is not None and not any(c["id"] == candidate for c in slot["candidates"]):
            raise ChoiceError(f"{candidate} is not a candidate of {slot_id}")
        with self.store._locked():
            doc = self._picks()
            prev = (doc.get(slot_id) or {}).get("candidate")
            if prev == candidate:
                pass
            elif candidate is None:
                doc.pop(slot_id, None)
                self._save(doc)
                self.store._event("UNPICK", slot_id, f"was={_quote(prev or '')}", ev_kind="choice.cleared",
                                  data={"slot": slot_id, "previous": prev})
            else:
                rnd = self.store.current_round()
                doc[slot_id] = {"candidate": candidate, "at": now_iso(), "round": rnd, "by": str(by)[:40]}
                self._save(doc)
                self.store._event("PICK", slot_id, f"{_quote(candidate)}" + (f" was={_quote(prev)}" if prev else ""),
                                  ev_kind="choice.picked", rnd=rnd,
                                  data={"slot": slot_id, "candidate": candidate, "previous": prev,
                                        "label": slot.get("label") or ""})
        return next(s for s in self.slots()[0] if s["id"] == slot_id)
