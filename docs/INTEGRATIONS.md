# Integrating your own agent

CueCut defines the review round and the points where your own programs attach to it. It ships no client for any
particular agent, chat program or notification service: you write one command, or a few lines of Python, and CueCut
calls it. This page is the contract, **integration API version 1**.

| You want to | Use |
|---|---|
| answer notes from a script or an agent | the command line (`cuecut notes ...`) or `cuecut.api` |
| be woken when the reviewer hands a round back | a **hook** |
| see every change, without missing one | the **event feed** with a cursor |
| refuse `ready` or an approval until a check passes | a **gate** |
| show your own fields on the hub | `--meta`, or a **hub column** |

## The event feed

Every change to a folder's notes or round is one JSON line in `<folder>/.review/events.jsonl`:

```json
{"v": 1, "seq": 42, "at": "2026-12-04T14:02:10+01:00", "kind": "round.handback",
 "folder": "/work/ep12", "round": 2, "note": null, "data": {"open": ["n0003", "n0007"]}}
```

| Field | Meaning |
|---|---|
| `v` | schema version of the line |
| `seq` | per folder: 1, 2, 3 ... in the order the changes happened, never reused |
| `at` | local time with its UTC offset |
| `kind` | one of the kinds below |
| `folder` | the review folder, absolute, forward slashes |
| `round` | the round number when it happened |
| `note` | the note id for `note.*` kinds, else `null` |
| `data` | what the kind carries |

| `kind` | `data` |
|---|---|
| `note.created` | the whole note |
| `note.updated` | `{"changed": {field: new value}}` |
| `note.deleted` | `{}` |
| `round.handback` | `{"open": [note ids]}`: the reviewer handed the round back; with choices also `"picks": [{"slot", "candidate"}]`, the picks not in the cut yet (absent when there are none) |
| `round.pickup` | `{"by": "wait" \| "start" \| "reply"}`: the agent picked it up |
| `round.hold` | `{"message": "..."}`: the agent showed the cut as still in progress (turn `wip`) |
| `round.ready` | `{"message": "..."}`: the agent returned the turn |
| `round.approved` | `{"signature": "...", "files": [{"path", "size", "sha256"}]}` |
| `round.reopened` | `{"reason": "reviewer"}`: the reviewer withdrew an approval |
| `gate.failed` | `{"gate", "before", "exit", "output"}`: a gate refused a step; nothing else changed |
| `choice.picked` | `{"slot", "candidate", "previous", "label"}`: the reviewer picked a candidate (README, "Choices"); `note` is null |
| `choice.cleared` | `{"slot", "previous"}`: the reviewer withdrew a pick |
| `pick.ranked` | `{"picks": [item ids]}`: pick mode, the reviewer's ranking changed (README, "Pick mode"). In pick mode `round.handback` also carries `"ranked"`, and `round.approved` carries `"picks": [{"id", "rank", "notes"}]`, plus `"page_notes": [text]` when a note on the whole page (no `cue`) is open |

An approval that stops counting because a file changed writes no event; `round` shows it (`approved.current` is
false).

Read it from a cursor:

```bash
cuecut notes ./ep12 tail --json --since 41          # the events after seq 41
cuecut notes ./ep12 tail --json --since 41 --follow # and keep following
```

`events.log` beside it is the same feed written for a person to read. Programs read `events.jsonl`.

## Hooks

A hook is a command CueCut runs when an event happens:

```json
{
  "hooks": [
    {"on": ["round.handback"], "run": ["my-agent-wake", "{folder}", "{round}"], "timeout": 30},
    {"on": ["*"], "run": ["python", "log_event.py"]}
  ]
}
```

- `on`: event kinds, or `"*"`. `run`: an argv list, never a shell string. `{folder}`, `{kind}`, `{round}`, `{seq}`
  and `{note}` are replaced inside each argument. `timeout`: seconds, default 30.
- The event line is written to the command's stdin. `CUECUT_EVENT_KIND`, `CUECUT_FOLDER` and `CUECUT_SEQ` are set;
  the working directory is the review folder.
- It runs after the change is saved, on its own thread, in the process that made the change: the page server for
  the reviewer's steps, the command line or your program for the agent's. It never delays the click, never undoes
  the change, and is not retried. A command-line call waits for its hooks before it exits. Exit code, time and the
  first 4 KB of output go to `.review/hooks.log`.

**A hook is a wake-up, not a delivery guarantee.** The page server may be closed, the machine asleep. A program
that must see every event keeps the last `seq` it handled and reads `tail --json --since <seq>` when a hook wakes
it and when it starts.

## Gates

A gate is a command that can refuse a step:

```json
{
  "gates": [
    {"name": "layout check", "before": ["ready"], "run": ["my-check", "{folder}"], "timeout": 300},
    {"name": "loudness", "before": ["approve"], "run": ["my-loudness", "{folder}"]}
  ]
}
```

- `before`: `ready` (the agent returns the turn) and/or `approve` (the reviewer approves the cut).
- Gates run in order, before anything changes. stdin carries `{"step", "folder", "round", "message"}`;
  `{folder}`, `{step}` and `{round}` are replaced in `run`. Exit 0 passes. Anything else, or the timeout (default
  120 s), refuses.
- A refusal leaves the round as it was and writes a `gate.failed` event. `cuecut notes <folder> ready` exits 4 and
  prints the gate's output; the page shows the output under the round; `cuecut.api` raises `GateRefused`.

## Where hooks and gates go, and trust

| File | Applies to | Runs |
|---|---|---|
| `~/.cuecut/config.json` (`CUECUT_HOME` overrides the folder) | every folder of this user | always: it is your own file |
| a folder's `review.json` | that folder | only after `cuecut trust <folder>` |

A review folder can come from anyone, and opening one must never run a stranger's command. `cuecut trust <folder>`
records a hash of the folder's `hooks` and `gates` in `~/.cuecut/trusted.json`; any change to them needs
`cuecut trust` again. `cuecut trust <folder> --show` lists what applies; `--revoke` withdraws the trust. Until then
the page shows a line saying the folder's own hooks or gates do not run. Nothing over HTTP can add, change or trust
a hook.

## The Python API

```python
from cuecut import api

f = api.open_folder("./ep12")
what, state = f.wait(timeout=600)            # "handback" | "approved" | "timeout"
if what == "handback":
    for n in f.notes("open,doing"):
        f.start(n["id"])
        ...                                  # fix the cut
        f.reply(n["id"], "moved the cut 0.4 s later", done=True)
    try:
        f.ready("v04 rendered")
    except api.GateRefused as e:
        print(e.gate, e.output)

for ev in f.events(since=cursor):            # the event feed
    cursor = ev["seq"]
```

| Name | What |
|---|---|
| `API_VERSION` | `1` |
| `open_folder(path, **overrides)` | a `Folder`; `ConfigError` when there is nothing to review |
| `Folder.path`, `.title`, `.state_dir` | where it is |
| `Folder.notes(status=None)`, `.note(id)` | read notes |
| `Folder.add(t, text, ...)`, `.start(id)`, `.reply(id, text, done=False)`, `.set_status(id, status)` | write notes; `start` and `reply` pick up a waiting hand-back |
| `Folder.round()`, `.ready(message="")`, `.wait(timeout=None)` | the round |
| `Folder.events(since=0)`, `.last_seq()` | the feed |
| `Folder.choices()`, `.pending_picks()` | the spots offered (each with `state`: open, picked, settled, none, and `pick`), and the picks the cut does not use yet |
| `Folder.record_pick(slot, candidate, by=...)` | record a pick the reviewer made elsewhere (an earlier tool), so the page shows it |
| `Folder.picks_ranked()` | pick mode: the reviewer's picks in rank order (what an approval recorded is in `round()["approved"]["picks"]`) |
| `Folder.serve(port=8791, lan=False, idle_exit=0)` | serve the page |
| `submit(path, title=None, ready=False, meta=None)` | add the folder to the hub |
| `lan_token()` | the token for LAN access |
| `ConfigError`, `NoteError`, `RoundError`, `GateRefused`, `STATUSES` | |

Only these names are the contract; every other module in the package is internal. Handing back, approving and
withdrawing an approval are the reviewer's, on the page.

## The hub

`cuecut submit <folder> --meta owner=ana --meta lang=de` keeps free-form text on the hub entry (`--meta key=`
removes a key). The hub shows it, and `GET /hub/api/list` returns each row with `key`, `title`, `folder`, `ready`,
`submitted`, `running`, `meta`, `counts`, `round`, `needs_you` and `columns`.

An installed package can add a column to every row through the entry point group `cuecut.hub_columns`:

```toml
# your package's pyproject.toml
[project.entry-points."cuecut.hub_columns"]
release = "mytools.cuecut_columns:release"
```

```python
def release(row: dict) -> dict | None:
    date = lookup_release_date(row["meta"].get("episode"))
    return {"label": "Release", "value": date} if date else None
```

A column that raises shows `-` and its error goes to the hub's stderr; it never breaks the list.

## Compatibility

Within version 1, things are only added: a new event kind, a new key in `data` or in a row, a new optional
configuration key, a new `api` function. **Ignore what you do not know.** A removal or a changed meaning makes
version 2, and version 1 keeps working for one minor release after it appears.

## Examples

- [`examples/hook_log.py`](../examples/hook_log.py): a hook that appends every event to a file.
- [`examples/agent_loop.py`](../examples/agent_loop.py): a stand-in agent that waits for a hand-back, answers every
  open note and returns the turn, until the cut is approved.
