# Changelog

## 0.5.0 (2026-12-18)

- **The hub no longer hands out a port another program holds.** On Windows its test bind to 0.0.0.0 succeeded while
  a program listened on 127.0.0.1 at that port; the page server then failed to start and the hub sent the browser to
  the other program. Both addresses are tried now.

- **A cut can be shown as still in progress.** `cuecut notes <folder> hold "<what is missing>"` (and
  `Folder.hold`) sets the round to a new turn, `wip`: the page says the cut is in progress and shows the message,
  notes can be written and handed back as usual, and Approve stays disabled until the agent offers the cut with
  `ready`, which runs the `ready` gates as before. A folder with no round.json still starts as the reviewer's move. New event
  `round.hold`; the hub lists such a folder as in progress, not as waiting for you.

- **Hub: sort To do by kind or by date.** A Sort chip pair beside the To do chips: **By kind** groups the tasks in
  the provider's order (a new optional `group_order`, then `groups`); **By date** lists them in one card, soonest
  date first (a task's optional `due`, else `when.date`) and undated last, each row tagged with its kind. The choice
  is kept in the browser.

- **The page opens in the folder's language.** A new `ui_lang` (`en` or `zh`) in review.json, else `lang`, is the
  page's language until the viewer switches it. Before, a page opened in English whenever its address had never
  been switched in that browser, so pages of the same work on different ports showed different languages. The page
  also marks itself `zh-CN` or `en` from that language on a board as it already did on a cut.

- **Hub: filter by owner.** When the answer lists `owners`, Overview and Tasks have a row of owner chips (Anyone,
  each agent in its colour, nobody) beside their own chips, with a count each. One choice serves both tabs and is
  kept in the browser, so the work of one agent can be followed across them. A task names its agent with `owner`;
  a project's owner may list further agents in `keys`, and a project also shows for the agent that owns one of its
  steps under way.

- **Board: quick tags.** Every item of a board (not a pick) has one-click tags beside **+ Note**: Redo, Not good,
  Too simple, Too busy, Wrong. A tag writes a note on the item with the tag's key as its `category` and its label as
  the text, or "label: text" when the item's note field holds text, so the item is marked for redo with a reason in
  one click; a second click takes that note back while it is still open. A note shows its tag, and `cuecut notes ...
  list` prints it as `#key`. review.json `tags` (`[{"key", "label"}]`) replaces the set; `"tags": []` shows none.

- **Hub: the page opens at once and asks for little.** The first screen needs the page and one answer: the manifest
  is written into `hub.html`, the open tab's answer is read first and drawn when it arrives, and the other tabs
  follow while the browser is idle. Every answer the page re-reads has a version (`ETag`): an unchanged one is a
  304 and nothing is redrawn. An answer is never asked for twice at once, and a slow server is asked less often
  (the fixed timers used to stack requests on a server that was already behind). `GET /hub/api/stream`
  (server-sent events) tells the page which answer changed, so it reads on change instead of on a timer; without a
  stream it keeps its timers. The last answers are kept in the browser and shown at once on the next visit. Answers
  go out gzipped to a client that takes it. Pages draws its first 40 groups and the rest on request. New in the
  protocol, all optional (docs/HUB.md, "How the page reads"): `/hub/api/summary`, `/hub/api/stream`, `more` and
  `?full=1` on tasks and flow. New for a provider: `raw(name)` hands over an answer prepared ahead of time as
  bytes, `versions()` feeds the stream, `summary()` gives the Tasks count. The register's page servers are
  probed at the same time instead of one after another.

- **Hub Overview: an owner that is not working stops the arrow.** A row's `owner` may carry `active`. With
  `active: false` its `wip` arrow keeps the owner's colour but stands still, and the owner pill is drawn faint, so a
  moving arrow means an agent is working on that step now, not only that one is assigned. Without `active` nothing
  changes.

- **Hub: a refresh keeps the scroll position.** The timed refresh of Progress, Tasks and Overview redrew the view and
  with it the table's own scroll box, so a long table jumped back to its first row every 20 seconds (every 5 after a
  save). The table and the page now stay where the reader left them.

## 0.4.9 (2026-12-08)

- **A dropped pick no longer blocks approval for good.** When the agent's offer stops listing the candidate the
  reviewer picked and the slot is `settled`, the slot now counts as settled, not as a pick still waiting. Before, the
  approval stayed disabled and handing back could not help: only the reviewer can change a pick, so the round went
  back and forth. The pick is kept and still flagged `gone` on the page, and the reviewer may pick again.

## 0.4.8 (2026-12-06)

- **A brief beside the work.** `review.json` may carry `"brief": [{"label", "text"}]`, background the reviewer reads
  while reviewing (what the piece is about, when it is due, what it promises). The page shows it in a **Brief** tab
  of the side panel and opens on it while there are no notes. It takes no part in the round; a malformed `brief` is
  a configuration error that names it (README, "A brief beside the work").

## 0.4.7 (2026-12-06)

- **Page notes on a board.** A line **On the whole page** above the items takes a note on no item (`cue` empty), for
  what is true of all of them ("none of these works"). It is listed above the items, handed back like an item's note
  (in pick mode it alone is enough to hand back) and printed as `whole page` by `cuecut notes ... list`. In pick mode
  an approval records the open page notes as `page_notes` in `round()["approved"]` and the `round.approved` event.
- **An item's note field is folded.** Each item had an open note field under it, a row per card; it now opens from a
  small **+ Note** button in the item's header and folds again after saving or on Esc.

## 0.4.6 (2026-12-06)

- **Hub: handled tasks are marked.** A task the reviewer has dealt with no longer looks untouched until the
  provider's next count. A task may carry `acted` (`{kind, at, n}`): approved or handed back dims the row, adds
  "✓ Approved 10:41" and moves it to the end of its group; notes made but not handed back add an amber mark. The
  page also remembers, in the browser, a task whose button or answer posted (**Answered**) and one whose **Open**
  was clicked (**Opened**) (docs/HUB.md, "Tasks").
- **`api.Folder.activity()`**: what the reviewer has done since the turn last came to them (approved, handed back,
  marked, or nothing), read from the event feed; `events.by_reviewer` tells a reviewer's step from the agent's.
- **Hub Overview: owner-coloured arrows fill their step again.** An arrow with an owner's colour carried the owner
  pill's class and shrank to a 14 px pill; it now spans its column and moves like the others.
- **Hub: "Open links in a new tab" works.** The setting wrote a broken attribute and every link opened in place.

## 0.4.5 (2026-12-06)

- **Changed spots on the time ruler.** After a hand-back, a pink strip (`--changed`) along the foot of the ruler
  row marks where the agent changed the cut: every note it answered and the reviewer has not checked yet (status
  `done`; the strip goes on *Looks good* or *Reopen*), and every choice spot whose pick it put in (`settled` equals
  the pick) in the round it just returned. A range note or a spot gets a strip over its whole span, a point note a
  short one under its marker. Hovering a changed note says so and shows the agent's reply; hovering or clicking a
  changed spot's strip names it and opens it, as its block on the choices lane does.

## 0.4.4 (2026-12-06)

- **Pick mode opens brief.** Each item shows its label, its Pick button, its pictures at one size and its note field.
  **Details** at the top right adds every item's `fields`, its `sub` line and the `sizes` previews, as the page showed
  them before; **Hide details** goes back. The choice is kept in the browser (`localStorage` key `cuecut:pickDetails`).
  Display only: picks, notes and the round are unchanged.

## 0.4.2 (2026-12-06)

- **Hub: a free-text answer on a task.** A task action with `input: true` (and an optional `placeholder`) is a text
  field and a button; the button or Enter posts the field's text as `value` after a confirm that shows it. What is
  typed survives the page's refreshes (docs/HUB.md, "action").
- **Hub: the overview fills the window.** The Overview tab drops the page's 1600px cap, and its title column takes
  the width the window and zoom leave after the step columns, instead of a fixed 190px; below 200px for titles the
  table scrolls sideways.

## 0.4.1 (2026-12-06)

- **Pick mode: choose k items in rank order.** A board whose `review.json` names `"pick": {"count": 3, "ranked": true}`
  gives each item a **Pick** button and the page a tray of ranks (reorder with ↑ ↓, empty with ✕). Items may have no
  picture and carry `fields` and a `group`; `"sizes": [240, 120]` shows each item's first picture small as well.
  **Approve** needs exactly `count` picks, is not held back by notes, and records the ranked picks with each pick's
  notes (`round()["approved"]["picks"]`, the `round.approved` event); a hand-back needs a note and carries the
  ranking. The picks are `ranked.json` in the state folder, `POST /api/picks` (the reviewer's), `api.Folder.picks_ranked()`,
  a new event `pick.ranked`, and `RANK` lines from `cuecut notes ... wait`. While approved they cannot change.
  `examples/make_board_demo.py ... --pick` makes a demo (README, "Pick mode").

## 0.4.0 (2026-12-06)

- **Board mode: review pictures before there is a cut.** A `review.json` with `items` (each an `id`, an optional
  `label` and `sub`, and one or more `images`) and no media opens a page that shows every item large, one under
  another, with its notes and a field to add one. A note is on an item (`cue` is the item's id); an item with no open
  note passes, and **Approve this board** passes the whole board, refused while a note is open. Rounds, the command
  line and the hub work as for a cut; the approval records every picture's sha256; the hub lists the page as a
  Board. `examples/make_board_demo.py` makes a demo (README, "Board mode").

## 0.3.1 (2026-12-06)

- **A provider's own pages.** A provider's `pages()` adds rows to Pages for review pages that are not CueCut
  folders, such as another local tool with its own server. `/hub/open/<key>` and **Stop** hand a key the register
  does not hold to the provider's `open_page(key, request)` and `stop_page(key)`: open answers a URL, a port on
  this machine (the browser's host name is kept), an error, or a page of its own (docs/HUB.md, "Provider").

## 0.3.0 (2026-12-06)

- **A hub provider can run your whole production desk.** `cuecut hub` loads the provider when it starts and calls
  its `start()` once (and `stop()` at the end), so a provider can keep its own background work running. Every GET
  or POST the hub does not answer itself goes to the provider's `http(request)`, which can serve its own pages,
  frames for extra tabs and JSON. A provider's `manifest()` adds `labels` and `defaults`. Two home-config keys:
  `"changes": "local"` refuses every POST from another device, and `"local_resources": false` leaves the built-in
  machine card out of Resources (docs/HUB.md, "Provider"). Nothing changes for a hub without a provider.

## 0.2.13 (2026-12-05)

- **Overview: who is responsible, and the date.** A server may send `owners` (agents, each with a colour) and a
  row's `owner`; the arrows still ahead take the owner's colour, an Owner column names it, and on a row nobody owns
  the working arrow is grey and still. A row's `when` adds a Date column, as in Progress (docs/HUB.md, Overview).

## 0.2.12 (2026-12-05)

- **A pick no longer jumps to the next spot.** Pick, the digit keys and Pick this in the preview record the choice
  and leave the picker on the same spot, so the result can be checked there; `↑` `↓` or a chip move on.

## 0.2.11 (2026-12-05)

- **The picker follows the playhead.** Moved into a spot that is still to pick and has more than one candidate (a
  drag on the timeline, a click, the arrow keys; not while playing), the picker opens by itself. Once the spot is
  picked it opens only on a click on its block, card or chip, for picking again. Whichever way it opened, it closes
  when the playhead leaves the spot. Closed with `Esc` inside a spot, it stays closed until the playhead leaves it.

## 0.2.10 (2026-12-05)

- **Choices: a picker under the timeline.** The candidates of a spot no longer sit two to a row in the side
  panel. A click on a spot (in the Choices tab or on its lane) opens one wide strip under the timeline: a chip
  for every spot coloured by state, what the spot needs and what the cut uses now, and its candidates as large
  cards side by side. Hovering a video card plays it muted in the card; a click on the picture previews it over the
  player at the spot, as before. Pick, or the digit key `1`-`9`, records the choice and moves on to the next spot
  still to pick; `↑` `↓` step through the spots and `Esc` closes the picker. The side panel lists the spots with
  small thumbnails, and **Pick one by one** opens the picker on the first spot to pick. The offer format, the
  API and the CLI are unchanged.
- **Timeline: note markers on the time axis.** Notes are drawn on the ruler row, over the tick labels, instead of
  a lane of their own: the timeline is 63 px (79 with choices), down from 82 / 98. Hovering a marker still shows
  its note and a click still opens it. The transport row (32 px to 25 px) and the note bar (48 px to 38 px) are
  tighter too, which leaves the space to the picture.

## 0.2.9 (2026-12-05)

- **Hub: an Overview tab, first in the bar.** Every project as one row of its workflow: a box for each step a
  person does, an arrow for each step an agent does, coloured by state (your move, the agent's move, done, not
  yet). A badge at the start of each row and chips above the table say whose move it is; the header counts how
  many projects wait at each step. A server opts in by listing `flow` in its manifest's `tabs` and answering
  `/hub/api/flow` (docs/HUB.md "Overview"); a provider opts in by having `flow()`. Without it the tab does not
  show. A viewer with no remembered tab now opens on the first tab the server lists.

## 0.2.8 (2026-12-05)

- Fixed: in a Remotion folder, an edit to a module the composition imports from outside the entry's folder (a
  shared component library, a sibling scripts folder) did not rebuild the bundle, so the page kept playing the old
  code. The watcher now stats the files the last build actually read, from esbuild's metafile
  (`.review/bundle/deps.json`, `node_modules` left out), and falls back to the entry's folder only until a build
  succeeds. A deleted dependency also counts as a change, and a source saved while a build runs triggers one more.
- The page says when the bundle on screen is older than one of its sources: a bar under the title names the file
  and both times, and the status dot turns amber. `/api/state` carries it as `stale`.

## 0.2.7 (2026-12-05)

- **The note bar is always shown.** It no longer appears and disappears under the timeline: idle, it is dimmed
  and shows the playhead's time, and a click into it starts a note there (as N does). Saving or cancelling
  clears it and makes it idle again.
- Hub: an extra tab may set `scripts: true` to show a page that is an application (another local tool, for
  example); its frame then runs scripts and fills the window. Other extra tabs keep running none. See
  [docs/HUB.md](docs/HUB.md).

## 0.2.6 (2026-12-05)

- Fixed: in a Remotion folder whose choices offer sits beside the entry, a rewrite of the offer (or of any
  other data file the agent keeps there) rebuilt the bundle and sent the player back to 0. The offer no longer
  counts as source.

## 0.2.5 (2026-12-05)

- Fixed: on Windows, two writers in one folder could fail with `PermissionError` on `.review/.notes.lock`
  while the other was releasing it; the writer now waits for the lock as it does elsewhere.
- **Choices: preview and pick candidates for a spot in the cut.** The agent writes an offer file (named by `choices`
  in review.json): spots in the cut, each with candidates (footage, a picture, a sound) that have a thumbnail, a
  preview, short facts and a source link. The page shows them in a **Choices** tab and as a lane under the notes on
  the timeline; **Preview** plays a candidate over the player from its in-point, **Pick** records the reviewer's
  choice in `.review/picks.json` and the event feed (`choice.picked`, `choice.cleared`). A pick the cut does not use
  yet counts toward a hand-back like an open note and is listed by `wait` (`PICK <slot> -> <candidate>`); an open or
  picked spot blocks an approval. The agent applies a pick and writes `settled` on the spot.
  `cuecut notes <folder> choices`, `api.Folder.choices()`, `.pending_picks()` and `.record_pick()`.
  Files outside the review folder can be shown from **choice folders** (`choice_dirs`), which need `cuecut trust`
  like hooks. See README, "Choices", and docs/INTEGRATIONS.md.
- **The hub counts choices**: a page lists how many spots are to pick, picked and in the cut, and a folder with spots
  to pick is under To do.
- **The demo has choices**: `examples/make_demo.py` writes three spots with generated cards and clips.

## 0.2.4 (2026-12-05)

- **More room for the picture.** The title bar (title, search, pace, language, help) moved to the top of the side
  panel; the current line sits on the transport row, right of the buttons; the timeline is 82 px instead of 132
  (waveform and pace strip half as tall), and its hover tip adds the line's speech rate against the cut's median.
  The note bar is one row: the note and the replacement text side by side, without the line quoted under them.
- **Space and ← → work after a seek.** The note bar still opens with the cursor in it, so typing writes the note,
  but while it is empty Space plays or pauses and ← → step (the note's time follows). Once text is typed they edit
  it as before.
- **No flicker at the right end of the timeline.** A long hover tip could stick out past the page, add a
  horizontal scrollbar, shrink the player and remove the scrollbar again, over and over; the tip is now placed by
  its real width and the timeline clips it.
- **Approve asks once.** The round buttons give up focus before acting and ignore clicks while an action runs; a
  confirm answered with Space used to leave its key-up on the focused button, which asked again.

## 0.2.3 (2026-12-05)

- **Charts in the detail panel.** A `chart` section draws series over time (one line each, a point's value on hover,
  dashed marks for events, series on one axis or each on its own scale) with an optional table of every point; for
  example a project's figures at every collection, per destination. See docs/HUB.md, "Detail panel".

## 0.2.2 (2026-12-05)

- **Narrower Progress columns.** The date cell is two lines (its label above the date), and a destination cell can
  carry `sub`, a second, smaller figure under its `value` (for example likes under views); the date column is 84 px
  instead of 128 and each destination column 66 px instead of 84.

## 0.2.1 (2026-12-05)

- **Hub settings** (⚙ in the bar), kept per browser: the language (the server's default, 中文 or English), which
  tabs show, and seven features: automatic refresh, links in a new tab, the detail panel, changes (off = read
  only), the to-do count, figures in Progress, the colour legend. **Reset to defaults** clears them. A server can
  set the defaults with `manifest.defaults`. See [docs/HUB.md](docs/HUB.md), "Settings".
- **Following the server's language now lasts.** The page used to store the server's default on the first visit,
  so a later change of the default never reached that browser; it now stores a language only when the viewer picks
  one.

## 0.2.0 (2026-12-04)

The hub becomes a production desk you can point at your own work, through a small JSON protocol
([docs/HUB.md](docs/HUB.md), version 1).

- **Four tabs and a detail panel.** **Tasks** (To do / In progress / Done, grouped, with actions), **Progress** (one
  row per project: number, date, stage columns and destination columns with their figures, filters, lists),
  **Pages** (every review page with filters, Open and Stop) and **Resources** (meters, queues and their controls).
  Clicking a project opens a panel with editable fields, links, next steps, cards, stages you can mark, and
  documents read in a small Markdown reader. Extra tabs can frame a server's own pages.
- **The protocol**: `/hub/api/manifest`, `tasks`, `progress`, `item`, `doc`, `pages`, `resources` and
  `POST /hub/api/action`. The page draws only what these return, so the same page sits in front of `cuecut hub` or
  in front of your own server, which serves it from the installed package. Any text may be `{en, zh}`, and
  `manifest.labels` renames the page's words for your work.
- **Providers**: `"hub": {"provider": "module:attr"}` (or `"path/to/file.py:attr"`) in the home config adds
  progress, the detail panel, tasks, resource cards and actions to `cuecut hub`. A broken provider shows its error
  and never breaks the page. `examples/hub_provider.py` is a demo of every part.
- **Resources** of the local machine without dependencies: CPU, memory, fixed disks (Windows) or the root and home
  file systems, and NVIDIA GPUs through `nvidia-smi`.

## 0.1.2 (2026-12-04)

- **The hub page has two tabs.** **Tasks** splits the folders into **To do** (the reviewer's move, with something
  to look at), **In progress** (handed back, with the agent) and **Done** (the approved cut is the one on disk),
  each with its count. **All** lists every folder, filtered by kind. A search box filters both; the tab and the
  filters are remembered per browser.
- **Stop** on a row ends the page server the hub started (`POST /hub/api/stop {key}`); the next **Open** starts it
  again.
- `/hub/api/list` rows gain `kind` (`video`, `audio`, `text`, `remotion`) and `done`.

## 0.1.1 (2026-12-04)

- **The note bar opens where you seek.** The note composer moved from the side panel to one row under the timeline.
  A click or drag on the timeline pauses playback and opens it at that time with the cursor in it; Enter (or **Add
  note**) adds the note there. Moving the playhead again before Enter moves the note's time and keeps the text;
  playing again closes a bar left empty; a Shift+drag range opens it on the range. The button **Note on seek** in
  the transport turns the automatic opening off, remembered per browser; N and Edit open the bar as before.

## 0.1.0 (2026-12-04)

The integration API, version 1: CueCut defines the review round and the points where your own programs attach to
it, and ships no client for any particular agent. The contract is [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md);
within version 1 things are only added.

- **`events.jsonl`**, the event feed for programs: every change to a folder's notes or round is one JSON line with
  a schema version, a per-folder sequence number `seq`, the time with its UTC offset, the kind (`note.created`,
  `note.updated`, `note.deleted`, `round.handback`, `round.pickup`, `round.ready`, `round.approved`,
  `round.reopened`), the round, the note and the kind's data. `events.log` stays, written for a person, with the
  same changes. The kinds and their data are described in `cuecut/events.py`.
- **`cuecut notes <folder> tail --json [--since SEQ] [--follow]`** prints the feed after a sequence number, so a
  program can keep a cursor and see every event once.
- **`cuecut.api`**, the Python integration API, version 1: `open_folder(path)` gives a `Folder` with `notes`,
  `note`, `add`, `start`, `reply`, `set_status`, `round`, `ready`, `wait`, `events`, `last_seq` and `serve`, plus
  `API_VERSION` and `lan_token()`. Those names are the contract; every other module is internal. The command line,
  the page server and the hub now go through it.
- **Hooks**: CueCut runs your command when something happens on a folder, with the event on its stdin. Hooks for
  every folder go in `~/.cuecut/config.json` (or `CUECUT_HOME`); hooks for one folder go in its `review.json` and
  run only after **`cuecut trust <folder>`**, which records a hash of them (`--show` lists what applies,
  `--revoke` withdraws it). A hook runs after the change is saved, on its own thread, never delays or undoes the
  change and is not retried; its result goes to `.review/hooks.log`. The page says when a folder's own hooks are
  not trusted. `cuecut/hooks.py` describes the format.
- **Gates**: a command that can refuse a step. `{"name", "before": ["ready", "approve"], "run", "timeout"}` in
  the same two places as hooks, under the same trust rule. Gates run in order before anything changes; exit 0
  passes. A refusal leaves the round as it was, writes a `gate.failed` event, makes `cuecut notes <folder> ready`
  exit 4 with the gate's output, and shows the output under the round on the page. `cuecut.api` raises
  `GateRefused`.
- **Hub metadata and columns**: `cuecut submit <folder> --meta key=value` (and `api.submit(..., meta=...)`) keeps
  free-form text on an entry, shown on the hub and returned by `/hub/api/list`. An installed package adds a column
  to every row through the entry point group `cuecut.hub_columns`; a column that fails shows `-`.
- **`docs/INTEGRATIONS.md`**, the contract, and two examples: `examples/agent_loop.py`, a stand-in agent, and
  `examples/hook_log.py`, a hook.

## 0.0.3 (2026-12-04)

Review folders inside a larger project, and scripts with no recording yet.

- **`root` in `review.json`**: a review folder can live inside a larger project and review that project's files.
  Paths are then relative to `root` (the review folder or one of its parents), `/files/` serves `root`, and a
  Remotion composition's `staticFile` resolves there, while `notes.json`, `round.json` and `review.json` stay in the
  review folder. One project can carry several review folders, each with its own notes and round. No state folder
  and no `review.json` under `root` is served.
- **`audio_offset` in `review.json`**: where in the cut the audio file starts. The waveform and its clipping marks
  are drawn that much later, so a Remotion composition whose narration begins after an intro lines up with them.
- A long title is cut with an ellipsis in the header instead of squeezing the language and help buttons.
- **Text mode.** A `review.json` with `cues` and no `media` reviews a script that has no recording yet: the page
  shows the whole text with numbered lines and section headings, a silent clock walks through it at speaking pace,
  and notes, rounds, the hub and the command line work as for a cut. `cues` may be a `.txt` or `.md` file, or JSON
  cues without times; times are estimated from each line's length and marked `approx`. A cue may carry `section`.
- **Dragging on the timeline moves the playhead**, as a progress bar does. Selecting a range, which a plain
  drag did before, is now Shift+drag.

## 0.0.2 (2026-12-03)

Rounds: the reviewer and the agent hand the work to each other on the page and on the command line, instead of in
a chat.

### On the page

- **Hand back.** A bar at the foot of the notes panel shows the round and whose move it is. When the marking is
  done the reviewer presses *Hand back*; the open notes go to the agent as one round. Pressing it twice changes
  nothing; a note added afterwards lets the reviewer hand back again.
- **Approve this cut.** When no note is open or being worked on, the reviewer approves the cut. The approval
  records the sha256 of every file the page plays, so it names one exact cut. If one of those files changes
  afterwards, the approval no longer counts and the turn is the reviewer's again. An approval can be withdrawn.
- **What became of it.** The bar shows when the round was handed back, when the agent picked it up, and the line
  the agent left when it returned the turn.

### For the agent

- **`cuecut notes <folder> wait [--timeout S]`** blocks until the reviewer hands the round back or approves the
  cut, then prints the open notes. A hand-back is given to `wait` once, so an agent that calls it in a loop is
  woken once per hand-back. Exit code 3 on timeout.
- **`cuecut notes <folder> ready ["<message>"]`** returns the turn to the reviewer and starts the next round.
- **`cuecut notes <folder> round [--json]`** prints whose move it is and whether the cut is approved.
- `events.log` carries the steps in the same feed as the notes: `HANDBACK`, `PICKUP`, `READY`, `APPROVED`,
  `REOPENED`.
- Starting on a note or replying to one counts as picking the hand-back up.

### On the hub

- Every folder shows its round and whose move it is. Folders that wait for the reviewer come first under **Needs
  you** (a page submitted as ready, a turn the agent returned, or notes the agent marked done), then the ones with
  the agent, then the rest.

### HTTP API

- `GET /api/round` and `POST /api/round {"action": "handback" | "approve" | "reopen"}`. The page sends the header
  `X-CueCut-Reviewer` with the POST and the server refuses a request without it; the command line has no command
  for these steps. `/api/state` carries a `round` stamp, so an open page follows the round by itself.

### Other

- `round.json` joins `notes.json` and `events.log` in the state folder; it is not served.
- English and Chinese interface strings for all of the above; a new screenshot.
- Tests: the round's whole cycle, the approval and its end when a file changes, `wait` woken by a hand-back, and
  the HTTP route. 15 tests.

## 0.0.1 (2026-12-02)

First version.

- A review page for any video or audio file with optional SRT, WebVTT or JSON subtitles, or for a live Remotion
  composition that rebuilds and reloads as the code or the props change.
- Notes at a point or over a range, with an optional replacement text for the subtitle line; statuses
  `open → doing → done → checked`. A note id is never given twice.
- `notes.json` as the state and an append-only `events.log` as the feed; `cuecut notes` to list, start, answer and
  close notes, with file locking so the page and an agent can write at the same time.
- Waveform with clipping marks, subtitle lines coloured by speech rate, search, loop, 0.5–2× speed.
- A hub page that lists review folders and starts each page server on demand.
- `--lan` for other devices behind a one-time token link. English and Chinese interface.
- The server answers only its own page: a request that changes anything is refused when it comes from another
  website, and a request from this machine must address the server as `localhost` or by IP address
  (`CUECUT_ALLOW_HOSTS` adds host names).
- Distribution name `getcuecut`; the package and the command are `cuecut`.
