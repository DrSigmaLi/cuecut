# CueCut

**Timestamped review notes on a video or audio cut. A reviewer marks moments in the browser; an agent (or a person)
answers them from the command line; the page updates live.**

[中文说明](README.zh-CN.md)

![CueCut: a video with its waveform, pace-coloured subtitle lines, note markers, the notes panel with answered notes, and the round bar with the Hand back and Approve buttons](docs/screenshot.jpg)

CueCut was built for a small video channel where every cut is edited by an AI coding agent and reviewed by a
human. Writing "at about 1:20 the music is too loud" in chat loses the moment; CueCut keeps it. The reviewer
presses **N** at the exact frame, types what should change, and the note lands in a plain JSON file plus an
append-only event log. The agent reads that log, fixes the cut, replies, and marks the note done. The page picks up the
new render, the reply and the status by itself, without a reload.

- **Any media file.** Point it at a folder with an mp4, webm, mov, wav, mp3, … and an optional `.srt` / `.vtt` /
  JSON subtitle file. No render step, no upload; everything stays on your machine.
- **Or a live Remotion composition.** Give it your Remotion component and its props; the page plays the real
  template in `@remotion/player` and rebuilds or reloads when you edit the code or the props.
- **Notes at the exact moment**, as a point or a range (Shift+drag on the timeline), optionally with replacement text for
  the subtitle line under the playhead. Statuses: `open → doing → done → checked`.
- **Made for agents.** `notes.json` is the state, `events.log` is a feed to tail, and `cuecut notes` lists,
  starts, answers and closes notes with file locking, so the page and an agent can write at the same time.
- **Bring your own agent.** CueCut ships no agent client. A JSON event feed, hooks that run your command on an
  event, gates that can refuse a step, a small Python API and hub columns are the points where your agent
  attaches ([docs/INTEGRATIONS.md](docs/INTEGRATIONS.md)).
- **Rounds instead of chat messages.** The reviewer presses *Hand back* when the marking is done and *Approve this
  cut* when nothing is left. `cuecut notes <folder> wait` on the agent's side returns at that moment, so nobody has
  to tell the agent that the notes are in, and the page and the hub always show whose move it is. When the agent
  returns the turn, a **pink strip on the time ruler** marks every place it changed: each note it answered
  (`done`, until you press *Looks good* or *Reopen*) and each spot whose pick it put into the cut that round.
- **Waveform with clipping marks**, subtitle lines coloured by speech rate (words or characters per second against
  the cut's own median), search over lines and notes, loop a line or a selection, 0.5–2× speed.
- **Hub.** One always-on page lists every folder you submitted with its open and done counts, and starts each page's
  server on demand.
- **Phone and LAN friendly.** `--lan` serves other devices behind a one-time token link. Playback pauses whenever the
  window loses focus.
- **No dependencies.** Python 3.10+ standard library and a static page. ffmpeg (optional) draws the waveform of
  non-WAV files; Node and esbuild are only needed for Remotion mode.

## Quick start

```bash
git clone https://github.com/DrSigmaLi/cuecut
cd cuecut
python examples/make_demo.py demo          # generated test video, narration and subtitles
python -m cuecut serve demo --open    # http://127.0.0.1:8791/
```

Or install it as a command: `pip install .` then `cuecut serve <folder>`.

Press **N**, type, **Enter**. Then answer the note the way an agent would:

```bash
python -m cuecut notes demo list
python -m cuecut notes demo start n0001
python -m cuecut notes demo reply n0001 "Lowered the music bed by 4 dB in v02" --done
```

The page shows the reply within two seconds.

## A review folder

Any folder works. With no configuration the newest video (else audio) file is played, and a subtitle file with the
same stem (`cut.srt`, `cut.vtt`, `cut.cues.json`) supplies the lines. A `review.json` makes it explicit:

```json
{
  "title": "Episode 12, rough cut",
  "media": "renders/cut_v03.mp4",
  "audio": "audio/narration.wav",
  "cues": "renders/cut_v03.srt",
  "cue_offset": 0.0,
  "audio_offset": 0.0,
  "lang": "en",
  "state_dir": ".review",
  "root": "."
}
```

| Key | Meaning |
|---|---|
| `media` | the file the page plays |
| `audio` | the file the waveform is drawn from (default: `media`) |
| `cues` | subtitle lines: SRT, WebVTT, or JSON (a list of `{start, end, text}`, or an object with `cues` / `sentences` / `segments`, so Whisper output works as is) |
| `cue_offset` | seconds added to every cue (narration that starts after an intro) |
| `audio_offset` | where in the cut the `audio` file starts, in seconds: the waveform is drawn that much later. For a Remotion composition whose narration begins after an intro |
| `lang` | `en` counts words per second, `zh` characters per second; guessed from the text when absent |
| `ui_lang` | `en` or `zh`: the language the page opens in until the viewer switches it in that browser (default: `lang` when it is `en` or `zh`, else English) |
| `state_dir` | where `notes.json`, `round.json`, `events.log` and the Remotion bundle go (default `.review`) |
| `root` | a parent folder that the paths above are relative to and that the page serves (default: the folder itself); see "A review folder inside a project" |
| `remotion` | see below |

Every path must stay inside the folder (inside `root`, when it is set). The server writes only to `state_dir`, and
never serves a state folder or a `review.json`.

When a file changes on disk (a new render, re-aligned subtitles, a new narration), the open page reloads it and keeps
the playhead. Overwrite the file in place, or point `review.json` at the new one.

### A review folder inside a project

When the files to review belong to a larger project, keep the review folder inside it and point `root` at the
project:

```
project/
  renders/cut_v03.mp4
  audio/narration.wav
  review/
    en/review.json        {"root": "../..", "media": "renders/cut_v03.mp4", "cues": "renders/cut_v03.srt"}
    de/review.json        {"root": "../..", "media": "renders/cut_de_v01.mp4"}
```

`cuecut serve project/review/en` plays the project's files; the notes, the round and the configuration stay in
`review/en`. Each review folder has its own notes and its own round, so one project can carry several reviews at
once (a language version each, a video cut and its narration). `root` must be the review folder or one of its
parents; `state_dir` stays relative to the review folder. In Remotion mode `staticFile("audio/narration.wav")`
resolves inside `root`, so a composition finds the project's assets where it expects them.

## Text mode: a script before it is recorded

A `review.json` that names `cues` and no `media` reviews a script that has no recording yet:

```json
{"title": "Episode 13, script v02", "cues": "script_v02.md"}
```

The page shows the whole text, one numbered line per cue, with Markdown headings as section titles. A silent clock
walks through it at speaking pace, so **Space** reads along, a click on a line goes there, **N** leaves a note on the
line under the playhead (with replacement text, when you want different words), and the round, the hub and
`cuecut notes` work as they do for a cut. `cues` may be a `.txt` or `.md` file (one line per cue) or JSON cues without
`start` and `end`; the times are then estimated from each line's length (about 4.5 characters or 2.6 words per
second) and take no part in the pace colours. Approving the script records its sha256, as it does for a cut.

### A brief beside the work

Any `review.json` may carry `"brief": [{"label": "Topic", "text": "..."}, ...]`: background the reviewer reads while
reviewing, such as what the piece is about, when it is due, what it promises and what it must not claim. The page shows
it in a **Brief** tab of the side panel, one labelled block per row, in order, with line breaks kept; when there are no
notes yet the page opens on it. It is shown, not reviewed: it takes no part in the round or the approval. A program
that writes `review.json` can rebuild it each time the folder is prepared, and the page picks the change up.

## Board mode: pictures before there is a cut

A `review.json` that names `items` and no `media` reviews a set of pictures, such as the frames of a storyboard:

```json
{"title": "Episode 13, storyboard v03", "items": [
  {"id": "f01", "label": "Opening", "sub": "0:12", "images": ["frames/f01.png", "frames/f01_strip.png"]},
  {"id": "f02", "label": "The question", "images": ["frames/f02.png"]}
]}
```

The page shows every item large, one under another, with its notes; **+ Note** on an item opens a field to add one.
A note is on an item: its `cue` is the item's id (`cuecut notes ... list` prints `item f02`), its `t` the item's
position. The line **On the whole page** above the items takes a page note, on no item (`cue` empty, listed as
`whole page`): "none of these works" needs no item to hang on, and it is handed back like any note. **An item with no
open note passes**, so there is nothing to click on a picture that is fine; **Approve this board** passes the whole
board, and like a cut it is refused while a note is open. Hand back, `wait`, `reply`, `ready` and the hub work as for
a cut, and the approval records every picture's sha256. A picture that is not on disk shows as a gap.
`python examples/make_board_demo.py board_demo` makes one to try.

**Quick tags.** Beside **+ Note** each item has one-click tags: Redo, Not good, Too simple, Too busy, Wrong. A tag
writes a note on the item whose `category` is the tag's key and whose text is its label (or `label: text` when the
item's note field holds text), so a picture is marked for redo, with a reason, in one click; clicking the lit tag
again takes that note back while it is still open. `cuecut notes ... list` prints the tag as `#simple`. Replace the
set with `"tags": [{"key": "redo", "label": "Redo"}, {"key": "flat", "label": "Too flat"}]` in `review.json`, or hide
it with `"tags": []`. A pick board shows no tags.

### Pick mode: choose k, in rank order

Add `"pick": {"count": 3, "ranked": true}` to a board and the reviewer chooses three items in rank order (titles,
covers, takes). An item may then have no picture and carry `fields` (`[{"label": "Promise", "value": "..."}]`), and a
`group` lists items under a heading. `"sizes": [240, 120]` also shows each item's first picture at those widths, to
see whether it still reads small. Each item gets **Pick**; the picks form a tray of ranks under the header, reordered
with ↑ ↓ and emptied with ✕. **Approve these 3** needs exactly three picks and is not held back by notes: it records
the ranked picks with every pick's notes (`round()["approved"]["picks"]`, the `round.approved` event, and `RANK`
lines from `cuecut notes ... wait`), and every open page note (`approved["page_notes"]`). **Hand back** asks for
changes by the notes and needs at least one; a page note alone is enough. While the
picks are approved they cannot change; withdraw the approval first. The page opens brief: each item's label and its
pictures at one size. **Details** at the top right adds the `fields`, the `sub` line and the `sizes` previews; the
browser remembers the choice. `python examples/make_board_demo.py pick_demo
--pick` makes one to try.

## Remotion mode

```json
{
  "remotion": {"entry": "src/Review.tsx", "props": "props.json"},
  "audio": "narration.wav",
  "cues": "narration.srt"
}
```

The entry module exports the component and its geometry:

```tsx
export const component = MyVideo;          // React.ComponentType<Props>
export const fps = 30, width = 1920, height = 1080;
export const durationInFrames = (props: Props) => 30 * props.seconds;   // or a number
```

`react`, `react-dom`, `remotion`, `@remotion/player` and `esbuild` must be installed where the entry can resolve them
(set `remotion.node_modules` if they live elsewhere). `staticFile("x.wav")` resolves to `x.wav` in the review folder (in `root`, when it is set).
Editing the props file reloads the props in place; editing the code rebuilds the bundle (well under a second for a
small composition) and remounts the player at the same frame. "The code" is every file the bundle imports, wherever
it lives: each build records esbuild's list of input files (`node_modules` left out) in `.review/bundle/deps.json`,
and those are the files watched. Until a first build succeeds, the files under the entry's folder are watched
instead. While the bundle on screen is older than one of its sources (saved during a build, or after a failed one),
the page says which file under the title bar. A full example is in
[`examples/remotion`](examples/remotion).

## Notes and the agent loop

A note in `.review/notes.json`:

```json
{
  "id": "n0003", "t": 41.6, "t2": null,
  "text": "Too fast, give it a breath",
  "suggest": "An agent reads your notes and fixes the cut.",
  "cue": "c009", "status": "open", "reply": "", "category": null,
  "author": "reviewer", "created": "2026-12-02T14:25:31", "updated": "2026-12-02T14:25:31"
}
```

`.review/events.log`, one line per change, oldest first:

```
2026-12-02T14:22:21 NEW n0002 t=19.92 "Cut lands too early here"
2026-12-02T14:22:27 UPD n0002 status=doing
2026-12-02T14:22:27 UPD n0002 reply="Moved the cut 0.4 s later in v04" status=done
```

| Command | Does |
|---|---|
| `cuecut notes <folder> list [--status open,doing] [--json]` | the notes, in time order |
| `cuecut notes <folder> show <id>` | one note as JSON |
| `cuecut notes <folder> start <id>` | status → `doing`, so the reviewer sees it is being handled |
| `cuecut notes <folder> reply <id> "<text>" [--done]` | write the answer, and optionally close it |
| `cuecut notes <folder> status <id> <status>` | set any status |
| `cuecut notes <folder> add <seconds> "<text>"` | a note from the agent's side (a question, a known issue) |
| `cuecut notes <folder> tail [-f]` | print the event log, and keep following it with `-f` |
| `cuecut notes <folder> tail --json [--since SEQ] [-f]` | the same changes as JSON lines (`events.jsonl`), after a sequence number |
| `cuecut notes <folder> wait [--timeout S]` | block until the reviewer hands the round back or approves the cut, then print the open notes |
| `cuecut notes <folder> hold ["<message>"]` | show the cut as still in progress, with one line on what is missing: the reviewer can look, write notes and hand them back, but cannot approve until `ready` |
| `cuecut notes <folder> ready ["<message>"]` | return the turn to the reviewer, with one line on what changed (exit 4 when a gate refuses) |
| `cuecut notes <folder> round [--json]` | whose move it is, and whether the cut is approved |

The HTTP API is the same store: `GET/POST /api/notes`, `PATCH/DELETE /api/notes/<id>`, `GET/POST /api/round`.

## Rounds: whose move it is

Notes say what should change; the round says who acts next. At the foot of the notes panel the page shows the round
and two buttons.

1. The reviewer marks the cut and presses **Hand back**. `events.log` gets `HANDBACK r1 open=3`.
2. The agent was waiting in `cuecut notes <folder> wait`. The command returns, prints the open notes, and the page
   shows that the agent picked the round up. A hand-back is given to `wait` once; a note added afterwards lets the
   reviewer hand back again.
3. The agent fixes the cut, answers the notes, and runs `cuecut notes <folder> ready "v04 rendered"`. The page shows
   round 2, the reviewer's move, with that line; the hub lists the folder under **Needs you**.
4. When no note is open, the reviewer presses **Approve this cut**. The approval records the sha256 of every file
   the page plays, so it names one exact cut: if a file changes afterwards, the approval no longer counts and the
   turn is the reviewer's again. `wait` returns `APPROVED`, which is where an agent stops.

```
2026-12-03T14:02:10 HANDBACK r1 open=3
2026-12-03T14:02:11 PICKUP r1
2026-12-03T14:20:45 READY r2 "v04 rendered"
2026-12-03T14:31:02 APPROVED r2 cut=1a2b3c4d5e6f files=2
```

A typical instruction to a coding agent: *"Run `cuecut notes ./ep12 wait`. When it returns HANDBACK, work through
the notes it lists: mark each doing, fix the cut, re-render to the same file, reply with what you changed and mark
it done. Then run `cuecut notes ./ep12 ready "<what changed>"` and wait again. Stop when it returns APPROVED. Never
mark a note checked, and never approve; those are the reviewer's."*

Handing back and approving exist on the page and in the HTTP API, not in the command line. The page sends the
header `X-CueCut-Reviewer` with them and the server refuses the request without it: a tripwire against an agent's
stray request, not a lock.

## Choices: candidates to preview and pick

Some decisions are not notes: which of four clips goes at 1:12. The agent offers them, the reviewer picks.

The agent writes an offer file and names it in review.json (`"choices": "choices.json"`):

```json
{"slots": [
  {"id": "B03", "t": 72.0, "t2": 78.5, "label": "A harbour at dawn",
   "need": "boats leaving, early light", "why": "two libraries searched", "placeholder": true,
   "candidates": [
     {"id": "lib:1042", "title": "Boats leaving the harbour", "kind": "video",
      "thumb": "https://...jpg", "preview": "cand/1042.mp4", "start": 2.5,
      "source": "https://...", "facts": ["1920x1080", "12 s", "licence ok"], "recommended": true}]}]}
```

The page shows the spots in a **Choices** tab and as a lane under the notes on the timeline, coloured by state:
**to pick**, **picked** (the agent's move), **in the cut** (`settled` names the candidate the cut uses), or no
candidates. **Preview** plays a candidate over the player from `start`; **Pick** records it in
`.review/picks.json` and the feed (`choice.picked`). A pick the cut does not use yet counts toward **Hand back**
like an open note, and `cuecut notes <folder> wait` lists it as `PICK B03 -> lib:1042`; the agent puts the file
into the cut and writes `"settled": "lib:1042"` on the spot. **Approve** waits until no spot is open or picked.

A click on a spot, in the tab or on its lane, opens the **picker** under the timeline: that spot's candidates large
and side by side, with what it needs and what the cut uses now. Hovering a video card plays it muted in the card; a
click on the picture previews it over the player at the spot. **Pick**, or the digit key `1`-`9`, records the
choice and leaves the picker on the spot; `↑` `↓` step through the spots, `Esc` closes the picker.
**Pick one by one** in the tab opens it on the first spot to pick.

The picker follows the playhead. Moved into a spot that is still to pick and has more than one candidate (by a drag,
a click, the arrow keys; not while playing), it opens by itself. Once the spot is picked it opens only on a click.
Whichever way it opened, it closes when the playhead leaves the spot; closed with `Esc` inside a spot, it stays closed
until the playhead leaves it.

`thumb` and `preview` are an http(s) URL, a path inside the folder (or its root), or an absolute path inside a
**choice folder**: `"choice_dirs": ["/media/library"]` in `~/.cuecut/config.json`, or in review.json once the folder
is trusted (`cuecut trust <folder>`), since a folder from someone else must not expose your disk.
`cuecut notes <folder> choices [--state picked] [--json]` lists the spots. CueCut never downloads or applies a
candidate: what a pick means is the agent's business.

## Hub

```bash
cuecut hub                                  # http://127.0.0.1:8700/
cuecut submit ./ep12 --title "EP12 rough cut v03" --ready
```

The hub page has four tabs. **Tasks** splits the folders into **To do** (the reviewer's move, with something to
look at), **In progress** (handed back, with the agent) and **Done** (the cut on disk is the approved one; a later
change to the files takes it out again). **Pages** lists every folder, marked *ready* or *in progress*, with its
kind, note counts and whose move it is, filtered by kind. **Resources** shows this machine: CPU, memory, disks and
each NVIDIA GPU. **Progress** and a **detail panel** (editable fields, stages, cards, documents) appear when you add
a provider: a Python object named in `~/.cuecut/config.json` that tells the hub about your projects, or your own
server answering the same JSON routes. The protocol is [docs/HUB.md](docs/HUB.md);
[examples/hub_provider.py](examples/hub_provider.py) fills every part with made-up data. **Open** starts
`cuecut serve` on a free port from `--pool` (default 8701–8799) if none is running, and redirects to it. Page
servers started by the hub exit after `--idle-exit` seconds without a request (default 3 h) and start again on the
next visit; **Stop** ends one now. The register is `~/.cuecut/hub.json` (`CUECUT_HOME` overrides the folder). `--meta key=value`
keeps free-form text on an entry, shown on the hub.

## Integrating your own agent

CueCut defines the round and leaves the agent to you. The contract is
[docs/INTEGRATIONS.md](docs/INTEGRATIONS.md) (integration API version 1); in short:

- **Event feed.** Every change is one JSON line in `.review/events.jsonl`, with a per-folder `seq`. Read it from
  a cursor with `cuecut notes <folder> tail --json --since <seq>`.
- **Hooks.** `{"on": ["round.handback"], "run": ["my-agent-wake", "{folder}"]}` runs your command with the
  event on stdin. A wake-up, not a delivery guarantee: the feed is the record.
- **Gates.** `{"name": "loudness", "before": ["approve"], "run": [...]}` refuses the step unless it exits 0.
- **Where.** `~/.cuecut/config.json` for every folder. A folder's own `review.json` too, but its hooks and gates
  run only after `cuecut trust <folder>`.
- **Python.** `from cuecut import api`: `open_folder`, then `notes`, `start`, `reply`, `ready`, `wait`, `events`,
  `choices`, `pending_picks`.
- **Hub.** `--meta`, and columns from an installed package (`cuecut.hub_columns`).

[`examples/agent_loop.py`](examples/agent_loop.py) is a stand-in agent in 30 lines;
[`examples/hook_log.py`](examples/hook_log.py) a hook.

## Keys

| Key | Action |
|---|---|
| Space | play / pause |
| click or drag on the timeline | move the playhead and put the cursor in the note bar there (button **Note on seek**, on by default); Enter adds the note at that time |
| N | note at the playhead, or on the selected range |
| Enter | add the note (Shift+Enter: new line) |
| ← → | 1 s back / forward (Shift: 5 s) |
| [ ] | previous / next line |
| L | loop the current line or the selection |
| / | search lines and notes |
| Esc | cancel the note being written, clear the selection |
| on the timeline | Shift+drag selects a range (the note bar opens on it); wheel zooms, Shift+wheel pans, double-click resets |

The note bar sits under the timeline and is always there. While nothing is being written it is dimmed and shows the
playhead's time; a click into it starts a note at that time, as N does. Playback pauses while a note is being written
and the cursor is in the bar, so typing writes the note at once; while the bar is still empty, Space and ← → keep playing and stepping (the note's time follows), and
once something is typed they edit the text. Moving the playhead again before Enter moves the note's time and keeps
the text; playing again drops a note left empty. Hovering over the timeline shows the time, the line, and that
line's speech rate against the cut's median.

## Other devices

`cuecut serve <folder> --lan` (or `cuecut hub --lan`) listens on every interface and prints one
`?token=` link per address. Opening it once sets a cookie on that device; any other request from another machine gets
403. This machine never needs the token. Use it on a trusted network or a VPN such as Tailscale: the token is a
convenience gate, not internet-grade authentication.

Notes are instructions an agent acts on, so the server answers only its own page. A request that changes anything is
refused when it comes from another website open in the same browser, and a request from this machine must address the
server as `localhost` or by IP address, so a site that points its own domain at 127.0.0.1 cannot read the folder or
write a note. Behind a reverse proxy on the same machine, list the proxy's host name in `CUECUT_ALLOW_HOSTS`
(comma-separated).

## Development

```bash
python -m unittest discover -s tests -v
```

The page is plain ES modules in `cuecut/web/` with no build step; edit and reload. The Remotion adapter
(`web/remotion_adapter.tsx`) is the only file that is bundled.

What changed in each version is in [CHANGELOG.md](CHANGELOG.md).

## License

MIT
