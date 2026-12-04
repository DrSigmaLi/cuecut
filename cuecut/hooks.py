"""Hooks: CueCut runs your command when something happens on a review folder.

CueCut ships no client for any agent or service. To wake your agent when the reviewer hands a round back, post to a
chat, or log somewhere, write the command into a configuration file:

    {"hooks": [
        {"on": ["round.handback"], "run": ["my-agent-wake", "{folder}", "{round}"], "timeout": 30},
        {"on": ["*"], "run": ["python", "log_event.py"]}
    ]}

Where:
    <home>/config.json   hooks for every folder of this user (home: CUECUT_HOME, else ~/.cuecut). Your own file:
                         it needs no trust.
    review.json          hooks for that folder only. They run only once the folder is trusted
                         (`cuecut trust <folder>`), because a review folder can come from anyone and opening it must
                         never run a stranger's command. Trust is the sha256 of the folder's hooks and gates, kept
                         in <home>/trusted.json; changing them needs `cuecut trust` again.

An entry:
    on       event kinds (events.py), or "*" for all
    run      argv list, never a shell string. {folder} {kind} {round} {seq} {note} are replaced in each argument
    timeout  seconds, default 30; the command is killed after it

How a hook runs: after the change is saved and the folder's lock released, on its own thread, by the process that
made the change (the page server for the reviewer's steps, the command line or your program for the agent's). The
event line is written to the command's stdin; CUECUT_EVENT_KIND, CUECUT_FOLDER and CUECUT_SEQ are set; the working
directory is the review folder. Nothing waits for it, nothing is undone when it fails, and it is not retried: exit
code, time and the first 4 KB of output go to <state_dir>/hooks.log. A command-line call waits for its hooks before
the process exits.

Gates are the other half: a command that can refuse a step. Same two places, same trust rule:

    {"gates": [{"name": "layout check", "before": ["ready"], "run": ["my-check", "{folder}"], "timeout": 300}]}

`before` is ready (the agent returns the turn) and/or approve (the reviewer approves the cut). Gates run in
order before anything changes; exit 0 passes, anything else or the timeout (default 120 s) refuses: `ready`
exits 4 and prints the output, the page shows it under the round, and a gate.failed event is written.

A hook is a wake-up, not a delivery guarantee: the process may be gone, the machine asleep. A program that must see
every event keeps a cursor and reads `cuecut notes <folder> tail --json --since <seq>` when it is woken or starts.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import config as config_mod
from .config import ConfigError

DEFAULT_TIMEOUT = 30
OUTPUT_LIMIT = 4096
_log_lock = threading.Lock()


# ---------------------------------------------------------------------- where configuration comes from
def home() -> Path:
    return Path(os.environ.get("CUECUT_HOME") or Path.home() / ".cuecut")


def home_config() -> dict:
    """<home>/config.json, checked. {} when there is none."""
    f = home() / "config.json"
    if not f.is_file():
        return {}
    try:
        doc = json.loads(f.read_text(encoding="utf-8"))
    except ValueError as e:
        raise ConfigError(f"{f}: not valid JSON ({e})") from None
    if not isinstance(doc, dict):
        raise ConfigError(f"{f}: must be a JSON object")
    doc["hooks"] = config_mod.entries(doc.get("hooks"), "hooks", str(f))
    doc["gates"] = config_mod.entries(doc.get("gates"), "gates", str(f))
    return doc


def signature(cfg) -> str:
    """What `cuecut trust` vouches for: the folder's hooks and gates exactly as review.json gives them."""
    what = {"hooks": cfg.hooks, "gates": cfg.gates}
    if cfg.choice_dirs:  # only when set: a folder trusted before choice_dirs existed keeps its trust
        what["choice_dirs"] = cfg.choice_dirs
    body = json.dumps(what, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _trusted_file() -> Path:
    return home() / "trusted.json"


def _trusted() -> dict:
    try:
        doc = json.loads(_trusted_file().read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def _save_trusted(doc: dict) -> None:
    f = _trusted_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, f)


def _key(cfg) -> str:
    return cfg.folder.resolve().as_posix()


def _asks_trust(cfg) -> bool:
    return bool(cfg.hooks or cfg.gates or cfg.choice_dirs)


def is_trusted(cfg) -> bool:
    return _asks_trust(cfg) and _trusted().get(_key(cfg)) == signature(cfg)


def untrusted(cfg) -> bool:
    """True when the folder defines hooks, gates or choice_dirs that do not apply until it is trusted."""
    return _asks_trust(cfg) and not is_trusted(cfg)


def trust(cfg) -> str:
    doc = _trusted()
    doc[_key(cfg)] = signature(cfg)
    _save_trusted(doc)
    return doc[_key(cfg)]


def revoke(cfg) -> bool:
    doc = _trusted()
    gone = doc.pop(_key(cfg), None) is not None
    if gone:
        _save_trusted(doc)
    return gone


def effective(cfg, what: str) -> list[dict]:
    """The hooks or gates that apply to a folder: this user's, then the folder's own when it is trusted. Each entry
    carries `source`: "home" or "folder"."""
    out = [{**e, "source": "home"} for e in home_config().get(what, [])]
    if is_trusted(cfg):
        out += [{**e, "source": "folder"} for e in getattr(cfg, what)]
    return out


# ---------------------------------------------------------------------- running a command
def expand(argv: list[str], values: dict) -> list[str]:
    out = []
    for arg in argv:
        for k, v in values.items():
            arg = arg.replace("{" + k + "}", "" if v is None else str(v))
        out.append(arg)
    return out


def run_command(argv: list[str], cwd: Path, stdin: str, env_extra: dict, timeout: float) -> tuple[int | None, str, float]:
    """Run without a shell and, on Windows, without a console window. (exit code or None on timeout or a command
    that cannot start, combined output, seconds)."""
    env = {**os.environ, **{k: str(v) for k, v in env_extra.items()}}
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    t0 = time.monotonic()
    try:
        p = subprocess.run(argv, cwd=str(cwd), input=stdin.encode("utf-8"), stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, env=env, timeout=timeout, creationflags=flags)
        out, code = p.stdout, p.returncode
    except subprocess.TimeoutExpired as e:
        out, code = (e.output or b"") + f"\n[killed after {timeout:g} s]".encode(), None
    except OSError as e:
        out, code = f"[could not start: {e}]".encode(), None
    return code, out.decode("utf-8", errors="replace"), time.monotonic() - t0


def log(state_dir: Path, line: str, output: str = "") -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    text = f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {line}\n"
    output = output.strip()
    if output:
        if len(output) > OUTPUT_LIMIT:
            output = output[:OUTPUT_LIMIT] + " ..."
        text += "".join(f"    {ln}\n" for ln in output.splitlines())
    with _log_lock, (state_dir / "hooks.log").open("a", encoding="utf-8") as f:
        f.write(text)


def _matches(entry: dict, kind: str) -> bool:
    on = entry["on"]
    return "*" in on or kind in on


def _run_hook(cfg, entry: dict, ev: dict) -> None:
    values = {"folder": cfg.folder, "kind": ev["kind"], "round": ev["round"], "seq": ev["seq"], "note": ev["note"]}
    argv = expand(entry["run"], values)
    code, out, secs = run_command(argv, cfg.folder, json.dumps(ev, ensure_ascii=False) + "\n",
                                  {"CUECUT_EVENT_KIND": ev["kind"], "CUECUT_FOLDER": cfg.folder,
                                   "CUECUT_SEQ": ev["seq"]},
                                  float(entry.get("timeout") or DEFAULT_TIMEOUT))
    log(cfg.state_dir, f"hook {entry['source']} {ev['kind']} seq={ev['seq']} exit={code} {secs:.1f}s "
                       f"{json.dumps(argv, ensure_ascii=False)}", out)


GATE_TIMEOUT = 120


def check_gates(cfg, step: str, rnd: int, message: str = "") -> tuple[str, int | None, str] | None:
    """Run the gates before `step` (ready | approve) in order. None when all pass, else the first refusal:
    (name, exit code or None, output). A gate is {"name", "before": [steps], "run": [argv], "timeout"}; its
    stdin is {"step", "folder", "round", "message"}, {folder} {step} {round} are replaced in `run`, and
    exit 0 passes. A broken config.json refuses too: a gate that cannot be read must not pass by default."""
    try:
        gates = [g for g in effective(cfg, "gates") if step in g["before"]]
    except ConfigError as e:
        return "configuration", None, str(e)
    payload = json.dumps({"step": step, "folder": cfg.folder.resolve().as_posix(), "round": rnd,
                          "message": message}, ensure_ascii=False) + "\n"
    for g in gates:
        argv = expand(g["run"], {"folder": cfg.folder, "step": step, "round": rnd})
        code, out, secs = run_command(argv, cfg.folder, payload,
                                      {"CUECUT_GATE_STEP": step, "CUECUT_FOLDER": cfg.folder},
                                      float(g.get("timeout") or GATE_TIMEOUT))
        log(cfg.state_dir, f"gate {g['source']} {g['name']!r} before {step} exit={code} {secs:.1f}s "
                           f"{json.dumps(argv, ensure_ascii=False)}", out)
        if code != 0:
            return g["name"], code, out
    return None


def attach(folder) -> None:
    """Run the folder's hooks on each of its events. Called by api.Folder for every folder a program opens."""
    cfg = folder.config

    def on_event(ev: dict) -> None:
        try:
            hooks = [h for h in effective(cfg, "hooks") if _matches(h, ev["kind"])]
        except ConfigError as e:  # a broken config.json: say so where the hooks would have run
            log(cfg.state_dir, f"hooks not run: {e}")
            return
        for h in hooks:
            # not a daemon: a command-line process waits for its hooks before it exits
            threading.Thread(target=_run_hook, args=(cfg, h, ev), name=f"cuecut-hook-{ev['seq']}").start()

    folder.store.listeners.append(on_event)
    folder.rounds.gates = lambda step, message="": check_gates(cfg, step, folder.store.current_round(), message)
