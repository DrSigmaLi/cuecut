"""cuecut command line.

  cuecut serve  <folder> [--port 8791] [--media F] [--cues F] [--title T] [--lan] [--idle-exit S] [--open]
  cuecut notes  <folder> list   [--status open,doing] [--json]
  cuecut notes  <folder> show   <id>
  cuecut notes  <folder> start  <id>                     status -> doing
  cuecut notes  <folder> reply  <id> "<text>" [--done]  write the answer (and set status done)
  cuecut notes  <folder> status <id> open|doing|done|checked
  cuecut notes  <folder> add    <seconds> "<text>" [--author agent]
  cuecut notes  <folder> tail   [--follow]                print events.log (and keep following it)
  cuecut hub    [--port 8700] [--pool 8701-8799] [--lan] [--idle-exit 10800]
  cuecut submit <folder> [--title T] [--ready]
"""
from __future__ import annotations

import argparse
import json
import sys
import time

from . import __version__
from . import config as config_mod
from .notes import STATUSES, NoteError, NoteStore


def _fmt_t(t) -> str:
    t = float(t or 0)
    return f"{int(t // 60)}:{t % 60:05.2f}"


def _line(n: dict) -> str:
    span = _fmt_t(n["t"]) + (f"-{_fmt_t(n['t2'])}" if n.get("t2") is not None else "")
    s = f"{n['id']}  {span:>17}  [{n['status']}]  {n['text']}"
    if n.get("suggest"):
        s += f"\n{'':8}suggest: {n['suggest']}"
    if n.get("reply"):
        s += f"\n{'':8}reply: {n['reply']}"
    return s


def cmd_serve(a) -> int:
    from .server import serve
    cfg = config_mod.load(a.folder, media=a.media, cues=a.cues, title=a.title, lang=a.lang)
    serve(cfg, port=a.port, lan=a.lan, idle_exit=a.idle_exit, open_browser=a.open)
    return 0


def cmd_notes(a) -> int:
    cfg = config_mod.load(a.folder)
    store = NoteStore(cfg.state_dir, cfg.title)
    try:
        if a.action == "list":
            notes = store.list(a.status)
            if a.json:
                print(json.dumps(notes, ensure_ascii=False, indent=2))
            else:
                for n in notes:
                    print(_line(n))
                if not notes:
                    print("no notes" + (f" with status {a.status}" if a.status else ""))
        elif a.action == "show":
            print(json.dumps(store.get(a.id), ensure_ascii=False, indent=2))
        elif a.action == "start":
            print(_line(store.update(a.id, status="doing")))
        elif a.action == "reply":
            fields = {"reply": a.text}
            if a.done:
                fields["status"] = "done"
            print(_line(store.update(a.id, **fields)))
        elif a.action == "status":
            print(_line(store.update(a.id, status=a.status_value)))
        elif a.action == "add":
            print(_line(store.create(a.seconds, a.text, author=a.author)))
        elif a.action == "tail":
            return _tail(store, a.follow)
    except KeyError as e:
        print(f"no note {e.args[0]}", file=sys.stderr)
        return 1
    except NoteError as e:
        print(str(e), file=sys.stderr)
        return 2
    return 0


def _tail(store: NoteStore, follow: bool) -> int:
    pos = 0
    while True:
        if store.log.exists():
            with store.log.open("r", encoding="utf-8") as f:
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


def cmd_hub(a) -> int:
    from .hub import run
    lo, _, hi = a.pool.partition("-")
    run(a.port, (int(lo), int(hi or lo)), a.lan, a.idle_exit)
    return 0


def cmd_submit(a) -> int:
    from .hub import submit
    key = submit(a.folder, title=a.title, ready=a.ready)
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
    u.set_defaults(func=cmd_submit)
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
