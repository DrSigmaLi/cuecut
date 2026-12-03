# CueCut

**Timestamped review notes on a video or audio cut. A reviewer marks moments in the browser; an agent (or a person)
answers them from the command line; the page updates live.**

[中文说明](README.zh-CN.md)

![CueCut: a video with its waveform, pace-coloured subtitle lines, note markers, and the notes panel with an answered note](docs/screenshot.jpg)

CueCut was built for a small video channel where every cut is edited by an AI coding agent and reviewed by a
human. Writing "at about 1:20 the music is too loud" in chat loses the moment; CueCut keeps it. The reviewer
presses **N** at the exact frame, types what should change, and the note lands in a plain JSON file plus an
append-only event log. The agent reads that log, fixes the cut, replies, and marks the note done. The page picks up the
new render, the reply and the status by itself, without a reload.

- **Any media file.** Point it at a folder with an mp4, webm, mov, wav, mp3, … and an optional `.srt` / `.vtt` /
  JSON subtitle file. No render step, no upload; everything stays on your machine.
- **Or a live Remotion composition.** Give it your Remotion component and its props; the page plays the real
  template in `@remotion/player` and rebuilds or reloads when you edit the code or the props.
- **Notes at the exact moment**, as a point or a range (drag on the timeline), optionally with replacement text for
  the subtitle line under the playhead. Statuses: `open → doing → done → checked`.
- **Made for agents.** `notes.json` is the state, `events.log` is a feed to tail, and `cuecut notes` lists,
  starts, answers and closes notes with file locking, so the page and an agent can write at the same time.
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
  "lang": "en",
  "state_dir": ".review"
}
```

| Key | Meaning |
|---|---|
| `media` | the file the page plays |
| `audio` | the file the waveform is drawn from (default: `media`) |
| `cues` | subtitle lines: SRT, WebVTT, or JSON (a list of `{start, end, text}`, or an object with `cues` / `sentences` / `segments`, so Whisper output works as is) |
| `cue_offset` | seconds added to every cue (narration that starts after an intro) |
| `lang` | `en` counts words per second, `zh` characters per second; guessed from the text when absent |
| `state_dir` | where `notes.json`, `events.log` and the Remotion bundle go (default `.review`) |
| `remotion` | see below |

Every path must stay inside the folder. The server writes only to `state_dir`, and never serves `state_dir` or
`review.json`.

When a file changes on disk (a new render, re-aligned subtitles, a new narration), the open page reloads it and keeps
the playhead. Overwrite the file in place, or point `review.json` at the new one.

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
(set `remotion.node_modules` if they live elsewhere). `staticFile("x.wav")` resolves to `x.wav` in the review folder.
Editing the props file reloads the props in place; editing the code rebuilds the bundle (well under a second for a
small composition) and remounts the player at the same frame. A full example is in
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

A typical instruction to a coding agent: *"Run `cuecut notes ./ep12 tail -f`. For every NEW note, mark it
doing, fix the cut, re-render to the same file, then reply with what you changed and mark it done. Never mark a note
checked; that is the reviewer's."*

The HTTP API is the same store: `GET/POST /api/notes`, `PATCH/DELETE /api/notes/<id>`.

## Hub

```bash
cuecut hub                                  # http://127.0.0.1:8700/
cuecut submit ./ep12 --title "EP12 rough cut v03" --ready
```

The hub lists each submitted folder, marked *ready* or *in progress*, with its note counts. **Open** starts
`cuecut serve` on a free port from `--pool` (default 8701–8799) if none is running, and redirects to it. Page
servers started by the hub exit after `--idle-exit` seconds without a request (default 3 h) and start again on the
next visit. The register is `~/.cuecut/hub.json` (`CUECUT_HOME` overrides the folder).

## Keys

| Key | Action |
|---|---|
| Space | play / pause |
| N | note at the playhead, or on the selected range |
| ← → | 1 s back / forward (Shift: 5 s) |
| [ ] | previous / next line |
| L | loop the current line or the selection |
| / | search lines and notes |
| Esc | close the note box, clear the selection |
| drag on the timeline | select a range; wheel zooms, Shift+wheel pans, double-click resets |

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
