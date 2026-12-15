"""cuecut command line.

  cuecut serve  <folder> [--port 8791] [--media F] [--cues F] [--title T] [--lan] [--idle-exit S] [--open]
  cuecut notes  <folder> list   [--status open,doing] [--json]
  cuecut notes  <folder> show   <id>
  cuecut notes  <folder> start  <id>                     status -> doing
  cuecut notes  <folder> reply  <id> "<text>" [--done]  write the answer (and set status done)
  cuecut notes  <folder> status <id> open|doing|done|checked
  cuecut notes  <folder> add    <seconds> "<text>" [--author agent]
  cuecut notes  <folder> tail   [--follow]                print events.log (and keep following it)
  cuecut notes  <folder> tail   --json [--since SEQ] [--follow]   print events.jsonl after SEQ (for programs)
  cuecut notes  <folder> wait   [--timeout S]             block until the reviewer hands the round back or approves
  cuecut notes  <folder> hold   ["<message>"]             show the cut as in progress; hand-back and approve wait
  cuecut notes  <folder> ready  ["<message>"]             return the turn to the reviewer (exit 4: a gate refused)
  cuecut notes  <folder> round  [--json]                  whose move it is, and whether the cut is approved
  cuecut hub    [--port 8700] [--pool 8701-8799] [--lan] [--idle-exit 10800]
  cuecut submit <folder> [--title T] [--ready] [--meta key=value ...]
  cuecut trust  <folder> [--show | --revoke]              let the folder's own hooks and gates run (hooks.py)
"""
from __future__ import annotations

import argparse
import json
import sys
import time

from . import __version__, api
from . import config as config_mod
from .api import STATUSES, GateRefused, NoteError, RoundError

EXIT_TIMEOUT = 3
EXIT_GATE = 4


def _fmt_t(t) -> str:
    t = float(t or 0)
    return f"{int(t // 60)}:{t % 60:05.2f}"


_BOARD = {"on": False}  # set by cmd_notes: on a board a note is on an item, so its item is shown, not a time


def _line(n: dict) -> str:
    if _BOARD["on"] and n.get("cue"):
        span = f"item {n['cue']}"
    elif _BOARD["on"]:  # 0.4.7: a note with no item is on the whole board
        span = "whole page"
    else:
        span = _fmt_t(n["t"]) + (f"-{_fmt_t(n['t2'])}" if n.get("t2") is not None else "")
    tag = f" #{n['category']}" if n.get("category") else ""  # a board's quick tag, or a category an agent set
    s = f"{n['id']}  {span:>17}  [{n['status']}]{tag}  {n['text']}"
    if n.get("suggest"):
        s += f"\n{'':8}suggest: {n['suggest']}"
    if n.get("reply"):
        s += f"\n{'':8}reply: {n['reply']}"
    return s


def _clock(stamp: str | None) -> str:
    return stamp[11:16] if stamp else "?"


def _round_line(s: dict) -> str:
    if s["turn"] == "agent":
        who = f"the agent's move, handed back {_clock(s['handed_back'])}, " \
              + (f"picked up {_clock(s['taken'])}" if s["taken"] else "not picked up yet")
        if s["added"]:
            who += f", {s['added']} note(s) added since"
    elif s["turn"] == "wip":
        who = "in progress, not offered yet" + (f": {s['message']}" if s["message"] else "")
    elif s["turn"] == "approved":
        who = f"approved {_clock(s['approved']['at'])}, cut {s['approved']['cut']}"
    else:
        who = "the reviewer's move"
        if s["approved"]:
            who += " (an earlier cut was approved; the files changed since)"
    line = f"round {s['round']}: {who}; {s['open_notes']} open, {s['to_check']} to check, {s['total_notes']} notes"
    if s["turn"] == "reviewer" and s["message"]:
        line += f'\n        agent: {s["message"]}'
    return line


def cmd_serve(a) -> int:
    from .server import serve
    cfg = config_mod.load(a.folder, media=a.media, cues=a.cues, title=a.title, lang=a.lang)
    serve(cfg, port=a.port, lan=a.lan, idle_exit=a.idle_exit, open_browser=a.open)
    return 0


def cmd_notes(a) -> int:
    f = api.open_folder(a.folder)
    _BOARD["on"] = bool(f.config.items)
    try:
        if a.action == "wait":
            what, state = f.wait(a.timeout)
            if what == "timeout":
                print(f"timeout after {a.timeout:g} s; " + _round_line(state))
                return EXIT_TIMEOUT
            print(("HANDBACK " if what == "handback" else "APPROVED ") + _round_line(state))
            if what == "handback":
                for n in f.notes("open,doing"):
                    print(_line(n))
                for p in f.pending_picks():
                    print(f"PICK {p['slot']} -> {p['candidate']}")
                for i, p in enumerate(f.picks_ranked(), 1):  # pick mode: the reviewer's ranking at the hand-back
                    print(f"RANK {i} {p}")
            elif f.ranked:
                for p in (state.get("approved") or {}).get("picks") or []:
                    print(f"RANK {p['rank']} {p['id']}" + (f"  notes: {' / '.join(p['notes'])}" if p["notes"] else ""))
            return 0
        if a.action == "choices":
            slots = f.choices()
            if a.state:
                slots = [s for s in slots if s["state"] in a.state.split(",")]
            if a.json:
                print(json.dumps(slots, ensure_ascii=False, indent=2))
            else:
                for s in slots:
                    pick = s["pick"]["candidate"] if s["pick"] else ""
                    print(f"{s['id']:<8} {_fmt_t(s['t'])} {s['state']:<8} {len(s['candidates'])} candidates"
                          + (f"  pick={pick}" if pick else "") + (f"  settled={s['settled']}" if s.get("settled") else "")
                          + (f"  {s['label']}" if s.get("label") else ""))
                if not slots:
                    print("no choices" + (f" in state {a.state}" if a.state else ""))
            return 0
        if a.action == "hold":
            print(_round_line(f.hold(a.message)))
            return 0
        if a.action == "ready":
            print(_round_line(f.ready(a.message)))
            return 0
        if a.action == "round":
            state = f.round()
            print(json.dumps(state, ensure_ascii=False, indent=2) if a.json else _round_line(state))
            return 0
        if a.action == "list":
            notes = f.notes(a.status)
            if a.json:
                print(json.dumps(notes, ensure_ascii=False, indent=2))
            else:
                for n in notes:
                    print(_line(n))
                if not notes:
                    print("no notes" + (f" with status {a.status}" if a.status else ""))
        elif a.action == "show":
            print(json.dumps(f.note(a.id), ensure_ascii=False, indent=2))
        elif a.action == "start":
            print(_line(f.start(a.id)))
        elif a.action == "reply":
            print(_line(f.reply(a.id, a.text, done=a.done)))
        elif a.action == "status":
            print(_line(f.set_status(a.id, a.status_value)))
        elif a.action == "add":
            print(_line(f.add(a.seconds, a.text, author=a.author)))
        elif a.action == "tail":
            if a.json:
                return _tail_json(f, a.since, a.follow)
            return _tail(f.store.log, a.follow)
    except KeyError as e:
        print(f"no note {e.args[0]}", file=sys.stderr)
        return 1
    except GateRefused as e:
        print(str(e), file=sys.stderr)
        return EXIT_GATE
    except (NoteError, RoundError) as e:
        print(str(e), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    return 0


def _tail(log, follow: bool) -> int:
    pos = 0
    while True:
        if log.exists():
            with log.open("r", encoding="utf-8") as f:
                f.seek(pos)
                chunk = f.read()
                pos = f.tell()
            if chunk:
                sys.stdout.write(chunk)
                sys.stdout.flush()
        if not follow:
            return 0
        try:
            time.sleep(0.5)
        except KeyboardInterrupt:
            return 0


def _tail_json(folder: api.Folder, since: int, follow: bool) -> int:
    while True:
        for ev in folder.events(since):
            sys.stdout.write(json.dumps(ev, ensure_ascii=False) + "\n")
            since = ev["seq"]
        sys.stdout.flush()
        if not follow:
            return 0
        try:
            time.sleep(0.5)
        except KeyboardInterrupt:
            return 0


def cmd_hub(a) -> int:
    from .hub import run
    lo, _, hi = a.pool.partition("-")
    run(a.port, (int(lo), int(hi or lo)), a.lan, a.idle_exit)
    return 0


def _entry_line(e: dict, what: str) -> str:
    when = ",".join(e["on"] if what == "hooks" else e["before"])
    name = f" {e['name']}:" if what == "gates" else ""
    return f"  {what[:-1]}{name} {when} -> {json.dumps(e['run'], ensure_ascii=False)}"


def cmd_trust(a) -> int:
    from . import hooks
    cfg = config_mod.load(a.folder)
    own = [("hooks", e) for e in cfg.hooks] + [("gates", e) for e in cfg.gates]
    if a.revoke:
        print("trust withdrawn" if hooks.revoke(cfg) else "this folder was not trusted")
        return 0
    home = hooks.home_config()
    mine = [("hooks", e) for e in home.get("hooks", [])] + [("gates", e) for e in home.get("gates", [])]
    if a.show:
        print(f"{hooks.home() / 'config.json'} (yours, always run):")
        print("\n".join(_entry_line(e, w) for w, e in mine) or "  nothing")
    print(f"{cfg.folder / 'review.json'}:")
    print("\n".join([_entry_line(e, w) for w, e in own] + [f"  choice_dirs  {d}  (served read-only to the page)"
                                                          for d in cfg.choice_dirs]) or "  nothing")
    if not own and not cfg.choice_dirs:
        return 0
    if a.show:
        print("trusted: these run" if hooks.is_trusted(cfg) else "not trusted: these do not run")
        return 0
    hooks.trust(cfg)
    print("trusted: these now run. Any change to them needs `cuecut trust` again.")
    return 0


def cmd_submit(a) -> int:
    from .hub import submit
    meta = {}
    for kv in a.meta or []:
        k, sep, v = kv.partition("=")
        if not sep or not k:
            print(f"cuecut: --meta takes key=value, not {kv!r}", file=sys.stderr)
            return 2
        meta[k] = v
    key = submit(a.folder, title=a.title, ready=a.ready, meta=meta)
    print(f"submitted {key}  (open it from the hub: /hub/open/{key})")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="cuecut", description="Timestamped review notes on a video or audio cut, "
                                 "for a reviewer in the browser and an agent on the command line.")
    ap.add_argument("--version", action="version", version=f"cuecut {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="open one review folder in the browser")
    s.add_argument("folder")
    s.add_argument("--port", type=int, default=8791)
    s.add_argument("--media", help="the file to play, relative to the folder (overrides review.json)")
    s.add_argument("--cues", help="subtitle file: .srt, .vtt or .json")
    s.add_argument("--title")
    s.add_argument("--lang", choices=["en", "zh"], help="speech-rate unit: words (en) or characters (zh)")
    s.add_argument("--lan", action="store_true", help="also answer other devices, behind a one-time token link")
    s.add_argument("--idle-exit", type=int, default=0, metavar="SECONDS", help="exit after this long with no request")
    s.add_argument("--open", action="store_true", help="open the page in the default browser")
    s.set_defaults(func=cmd_serve)

    n = sub.add_parser("notes", help="read and answer notes (for agents and scripts)")
    n.add_argument("folder")
    na = n.add_subparsers(dest="action", required=True)
    x = na.add_parser("list")
    x.add_argument("--status", help="comma-separated: " + ",".join(STATUSES))
    x.add_argument("--json", action="store_true")
    x = na.add_parser("show")
    x.add_argument("id")
    x = na.add_parser("start")
    x.add_argument("id")
    x = na.add_parser("reply")
    x.add_argument("id")
    x.add_argument("text")
    x.add_argument("--done", action="store_true", help="also set the status to done")
    x = na.add_parser("status")
    x.add_argument("id")
    x.add_argument("status_value", choices=STATUSES)
    x = na.add_parser("add")
    x.add_argument("seconds", type=float)
    x.add_argument("text")
    x.add_argument("--author", default="agent")
    x = na.add_parser("tail")
    x.add_argument("--follow", "-f", action="store_true")
    x.add_argument("--json", action="store_true", help="print events.jsonl, one JSON event per line")
    x.add_argument("--since", type=int, default=0, metavar="SEQ", help="with --json: only events after this seq")
    x = na.add_parser("wait", help="block until the reviewer hands the round back or approves the cut")
    x.add_argument("--timeout", type=float, metavar="SECONDS", help=f"give up after this long (exit {EXIT_TIMEOUT})")
    x = na.add_parser("hold", help="show the cut as still in progress: no hand-back or approval until `ready`")
    x.add_argument("message", nargs="?", default="", help="one line for the reviewer: what is still missing")
    x = na.add_parser("ready", help="return the turn to the reviewer")
    x.add_argument("message", nargs="?", default="", help="one line for the reviewer: what changed")
    x = na.add_parser("round", help="whose move it is, and whether the cut is approved")
    x.add_argument("--json", action="store_true")
    x = na.add_parser("choices", help="the spots where candidates are offered, and the reviewer's picks")
    x.add_argument("--state", help="comma-separated: open,picked,settled,none (picked: yours to apply)")
    x.add_argument("--json", action="store_true")
    n.set_defaults(func=cmd_notes)

    h = sub.add_parser("hub", help="one page listing every submitted review folder")
    h.add_argument("--port", type=int, default=8700)
    h.add_argument("--pool", default="8701-8799", help="ports for the page servers the hub starts")
    h.add_argument("--lan", action="store_true")
    h.add_argument("--idle-exit", type=int, default=10800, metavar="SECONDS")
    h.set_defaults(func=cmd_hub)

    u = sub.add_parser("submit", help="add a review folder to the hub")
    u.add_argument("folder")
    u.add_argument("--title")
    u.add_argument("--ready", action="store_true", help="mark it ready for review (otherwise: in progress)")
    u.add_argument("--meta", action="append", metavar="KEY=VALUE",
                   help="free-form text shown on the hub (repeatable; KEY= removes it)")
    u.set_defaults(func=cmd_submit)

    t = sub.add_parser("trust", help="let a folder's own hooks and gates (review.json) run")
    t.add_argument("folder")
    g = t.add_mutually_exclusive_group()
    g.add_argument("--show", action="store_true", help="list the hooks and gates that apply; change nothing")
    g.add_argument("--revoke", action="store_true", help="withdraw the trust")
    t.set_defaults(func=cmd_trust)
    return ap


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    a = build_parser().parse_args(argv)
    try:
        return a.func(a)
    except config_mod.ConfigError as e:
        print(f"cuecut: {e}", file=sys.stderr)
        return 2
