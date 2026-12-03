# Changelog

## 0.0.2 (2026-12-03)

Changes since the first version.

### Security

- **The server answers only its own page.** Before, any website open in the reviewer's browser could create a note
  with a plain form-style POST to `http://127.0.0.1:<port>/api/notes`, and that note reached the agent through
  `events.log`. A request that changes anything is now refused (403) when its `Origin` is not the address it was
  sent to, or when the browser marks it `Sec-Fetch-Site: cross-site`. This covers the page server and the hub.
- **DNS rebinding is refused.** A request from this machine must address the server as `localhost`, `*.localhost`
  or an IP address; a foreign host name pointed at 127.0.0.1 can no longer read the review folder or the notes.
- **`CUECUT_ALLOW_HOSTS`** (new, comma-separated) lists extra host names to accept, for a reverse proxy on the same
  machine.
- A refused request closes its connection, so an unread request body cannot be read as the next request.

Command-line clients (`cuecut notes`, `curl`) send neither header and work as before.

### Notes

- **A note id is never given twice.** After a note is deleted the next one takes a new number, so `events.log`
  cannot name two different notes `n0001`. `notes.json` keeps the counter in `last_id`; existing files are read as
  they are.

### Demo and documentation

- `examples/make_demo.py` writes a new narration that describes the demo itself (11 lines, about 55 s), including
  the line whose tone clips on purpose. The cards of the Remotion example, the note example in the README and the
  screenshot follow it.
- The README explains what the server refuses and why.

### Packaging

- The distribution is named **`getcuecut`**. The package and the command stay `cuecut`.
- The build needs `setuptools>=77`, the first version that reads `license = "MIT"`.
- Version numbers start at 0.0.x.

### Tests

- New HTTP test for the refusals above (foreign `Origin`, `Origin: null`, `Sec-Fetch-Site`, foreign `Host`, the
  accepted host forms, `CUECUT_ALLOW_HOSTS`), and a check that a deleted note's id is not reused. 11 tests.

## 0.0.1 (2026-12-02)

First version.

- A review page for any video or audio file with optional SRT, WebVTT or JSON subtitles, or for a live Remotion
  composition that rebuilds and reloads as the code or the props change.
- Notes at a point or over a range, with an optional replacement text for the subtitle line; statuses
  `open → doing → done → checked`.
- `notes.json` as the state and an append-only `events.log` as the feed; `cuecut notes` to list, start, answer and
  close notes, with file locking so the page and an agent can write at the same time.
- Waveform with clipping marks, subtitle lines coloured by speech rate, search, loop, 0.5–2× speed.
- A hub page that lists review folders and starts each page server on demand.
- `--lan` for other devices behind a one-time token link. English and Chinese interface.
