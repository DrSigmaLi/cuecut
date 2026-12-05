"""Pick mode: the reviewer's ranked picks among a board's items (review.json `pick`).

ranked.json in the state folder:
    {"picks": ["c03", "c07", "c01"], "at": "...", "by": "reviewer"}
in rank order, first is rank 1. At most `pick.count` ids, each one of the folder's items, none twice. Picking is the
reviewer's (the page, with the reviewer header) and is refused while the folder is approved: withdraw the approval
first, so an approval always names the picks it was given with.

Every change is one line in both feeds: events.log `PICKS c03,c07,c01`, events.jsonl kind `pick.ranked`,
data {"picks": [...]}.
"""
from __future__ import annotations

import json
import os

from .notes import NoteError, now_iso

FILE = "ranked.json"


class Ranked:
    def __init__(self, cfg, store):
        self.cfg = cfg
        self.store = store  # the folder's NoteStore: its lock and its two feeds
        self.path = store.dir / FILE

    @property
    def count(self) -> int:
        return (self.cfg.pick or {}).get("count", 0)

    def ids(self) -> list[str]:
        return [it["id"] for it in self.cfg.items]

    def _doc(self) -> dict:
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
            return doc if isinstance(doc, dict) else {}
        except (FileNotFoundError, ValueError):
            return {}

    def get(self) -> list[str]:
        """The picks in rank order; an id no longer among the items is left out."""
        known = set(self.ids())
        return [p for p in self._doc().get("picks") or [] if p in known]

    def version(self) -> int:
        try:
            return self.path.stat().st_mtime_ns
        except OSError:
            return 0

    def set(self, picks: list, by: str = "reviewer", approved: bool = False) -> list[str]:
        """Replace the ranked picks. `approved`: the folder is approved now, which refuses the change."""
        if not self.cfg.pick:
            raise NoteError("this folder picks nothing (review.json names no `pick`)")
        if approved:
            raise NoteError("the picks are approved; withdraw the approval before changing them")
        if not isinstance(picks, list) or not all(isinstance(p, str) for p in picks):
            raise NoteError("picks must be a list of item ids")
        known = set(self.ids())
        unknown = [p for p in picks if p not in known]
        if unknown:
            raise NoteError(f"not an item: {', '.join(unknown[:5])}")
        if len(set(picks)) != len(picks):
            raise NoteError("an item is picked twice")
        if len(picks) > self.count:
            raise NoteError(f"at most {self.count} picks")
        with self.store._locked():
            if picks == self.get():
                return picks
            self.store.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps({"picks": picks, "at": now_iso(), "by": str(by)[:40]}, ensure_ascii=False,
                                      indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, self.path)
            self.store._event("PICKS", ",".join(picks) or "-", ev_kind="pick.ranked", data={"picks": picks})
        return picks
