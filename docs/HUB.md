# The hub page and its protocol (version 1)

`cuecut hub` serves one page with four tabs: **Tasks** (what waits for whom), **Progress** (one row per project
with its stages and its destinations), **Pages** (every review page, with filters) and **Resources** (the machine:
CPU, memory, disks, GPU and any queues you add). Clicking a project opens a **detail panel** with fields you can
edit, links, next steps, stages, cards and documents.

The page knows nothing about your work. It reads a small JSON protocol, so the same page can sit in front of
CueCut's own register or in front of your own server:

- **CueCut's reference server** (`cuecut hub`) answers every route for the folders you submitted: tasks from their
  rounds, the pages list, and the local machine's resources. Progress and the detail panel are empty until a
  provider fills them.
- **A provider** is a Python object you name in `~/.cuecut/config.json` (`"hub": {"provider": "module:attr"}` or
  `"hub": {"provider": "path/to/file.py:attr"}`). The reference server calls it and merges what it returns.
- **Your own server** can implement the routes below and serve the page from the installed package
  (`cuecut.server.WEB / "hub.html"`, with `/_desk/` mapped to `cuecut.server.WEB`). That is how a team keeps its
  own register, commands and links while using this page.

Every field below is optional unless marked; the page draws what it gets. Within version 1 fields are only added.

## Routes

| Method | Path | Answer |
|---|---|---|
| GET | `/hub/api/manifest` | `{protocol: 1, title, lang, tabs: [..], extra_tabs: [{key, label, url, scripts}], labels: {key: text}, defaults}` |
| GET | `/hub/api/tasks` | `{generated, computing, note, groups: {key: label}, urgent: [group], buckets: {todo, doing, done}}` |
| GET | `/hub/api/progress` | `{generated, computing, columns, routes, filters, rows, lists, errors}` |
| GET | `/hub/api/flow` | `{generated, computing, steps, tail, filters, rows, errors}`: the Overview tab, shown only when `tabs` lists `flow` |
| GET | `/hub/api/item?id=` | `{ok, title, sub, notice, sections}` or `{ok: false, message}` |
| GET | `/hub/api/doc?id=&name=` | `{text}` or `{error}`: one document an item listed |
| GET | `/hub/api/pages` | `{pages, filters}` |
| GET | `/hub/api/summary` | `{todo, generated, computing, error}`: the count on the Tasks tab, for a page that has not read the task list |
| GET | `/hub/api/stream` | server-sent events: `data: {answer name: version}` at the start and whenever one changes; 404 when the server has none |
| GET | `/hub/api/resources` | `{note, cards}` |
| POST | `/hub/api/action` | `{action, item?, target?, value?}` → `{ok, message}` or `{error}` |
| POST | `/hub/api/stop` | `{key}` → `{state}` |
| GET | `/hub/open/<key>` | starts the page if needed and redirects to it (the reference server) |

`lang` (`en` or `zh`) is the interface language until the viewer picks one. `labels` renames the page's own words for your work, for example `{"number": "Episode", "lists": "Playlists"}`;
the keys are those of the `L` table in `cuecut/web/hub.html` (`tasks`, `progress`, `pages`, `resources`, `number`,
`title`, `when`, `lists`, `legend`, ...). `generated` is a Unix time; `computing` true means a newer answer is being prepared. A server that has no answer for
a route returns `{}` or 404; the page then hides the tab.

## How the page reads

The page is built to show something at once and to ask for little:

- **The first screen needs two requests.** `hub.html` carries the manifest (the reference server writes
  `window.__HUB_BOOT__ = {manifest}` into it; a page served without it asks `/hub/api/manifest`), and the page then
  reads only the answer of the open tab and draws it when it arrives. The other tabs' answers follow once, one at a
  time, while the browser is idle; after that a tab's answer is read when the tab is opened.
- **Versions.** `tasks`, `progress`, `flow`, `pages`, `summary` and the page's own files are sent with an
  `ETag` and `Cache-Control: no-cache`. The page sends `If-None-Match`; an unchanged answer is a 304 and
  nothing is redrawn. A server of your own should do the same: the ETag can be a hash of the bytes.
- **One request at a time for each answer.** A read still in flight is never asked again, and a slow or failing
  server is asked less often, not more.
- **The change stream.** `GET /hub/api/stream` is a `text/event-stream` that sends one line
  `data: {"tasks": "<version>", "flow": "<version>", ...}` when the page connects and again whenever a version
  changes; the page reads the answers of the open tab whose version is not the one it holds. A version is the
  answer's ETag without the quotes. While a stream is open the timers are only a safety net (once a minute);
  a server with no stream answers 404 and the page asks every 5 to 20 seconds, as before. A hidden page closes
  its stream.
- **Lean answers.** `tasks` and `flow` may leave out what few visits look at and say so in `more`:
  `{..., "buckets": {"todo": [..], "doing": [..], "done": []}, "more": {"done": 198}}` for tasks,
  `{..., "rows": [unfinished projects], "more": {"done": 42, "": 277}}` for flow (keys: the filter keys whose
  lists are short, and `""` for All). The page shows the counts from `more`, and when the reader opens one of
  those lists it asks for `?full=1` from then on, which must answer everything and no `more`.
- **Kept answers.** On `localhost` or https the page keeps the last answers in the browser (Cache API) and shows
  them at once when it is opened again, marked as being updated, until the fresh ones arrive.
- **Compression.** Answers go out gzipped to a client that accepts it: a provider's prepared answer with the gzip it
  brought, anything else compressed for another device only.

## Settings

The ⚙ button opens the viewer's settings, kept in that browser only: the language (the server's `lang`, 中文 or
English), which tabs show (at least one stays), and these features, all on by default:

| key | on | off |
|---|---|---|
| `refresh` | the page re-reads when an answer changed (the change stream), or every 5–20 s without one | each tab is read once, when first opened; reload to refresh |
| `newtab` | links open in a new tab | in the same tab |
| `details` | clicking a project opens the detail panel | names are plain text |
| `edit` | Save, Mark, actions, queue controls and Stop are shown | read only: values instead of controls |
| `badge` | the Tasks tab shows the count of urgent to-dos | no count |
| `figures` | a destination's `value` is drawn as a figure | as a "published" chip |
| `legend` | the colour legend above Progress | hidden |

`manifest.defaults` = `{hidden_tabs: [key or "x:" + extra key], features: {key: bool}}` sets what a viewer who has
changed nothing gets. Settings are a convenience, not access control: a read-only page still talks to a server that
accepts actions, so a server that must refuse changes refuses them itself.

## Shared shapes

- **text**: any text field may be a string or `{en, zh}`; the page shows the interface language's.
- **tone**: `done` (green), `wait` (yellow: your move), `wip` (purple: someone else is on it), `scheduled` (blue),
  `bad` (red), `muted`, or empty.
- **when**: `{date: "YYYY-MM-DD", label, tone, tip}`; the page writes `label MM-DD weekday` in the tone's colour.
- **action**: `{action, label, confirm?, value?}`. Pressing it posts `{action, item, target, value}` to
  `/hub/api/action`; `confirm` asks first. On a task, `input: true` (with an optional `placeholder`) draws a text
  field before the button: the button, or Enter in the field, posts the field's text as `value`, after showing it
  in the confirm; an empty field posts nothing.

## Tasks

`buckets.todo`, `buckets.doing` and `buckets.done` are lists of tasks:
`{group, label, sub, text, ref, when, item, open, at, actions}`. The page groups each bucket by `group` (titled by
`groups[group]`, or by the task's own `group_label`), opens the groups named in `urgent` and the short ones, and
collapses the rest. `item` makes the label open the detail panel; `open` is a link the **Open** button follows.

On **To do**, a **Sort** chip pair picks how the bucket is laid out, kept in the browser. **By kind** (the default)
groups it, the groups in the order of the answer's optional `group_order` (a list of group keys), then of `groups`,
then any other group as it came; rows inside a group keep the server's order. **By date** is one list, soonest date
first and undated tasks last, each row tagged with its kind. A task's date is its optional `due` (an ISO date), else
its `when.date`.

`owners` (optional, the same list as the Overview's) and a task's `owner` (the shape of a project's owner below, or
`null`) add the **owner filter**: a chip per owner, **Anyone** and **nobody**, beside the bucket chips. It is one
choice shared with the Overview, kept in the browser, so picking an agent on one tab shows only that agent's work on
both. An answer without `owners` is not filtered and leaves the choice as it is.

`acted` (optional) says the task has been dealt with since the list was counted, for a provider whose list is
counted every few minutes: `{kind, at, n, label, tip}`. `kind` is `approved` or `handed_back` (done: the row is
dimmed and moves to the end of its group) or `marked` (notes or picks made, the turn not handed back: an amber
mark, `n` of them). `at` is an ISO time. `label` and `tip` replace the page's own words. A provider reads it from
the review folder with `api.Folder.activity()`. The page also keeps its own record, in the browser: a task whose
button or answer posted is marked **Answered**, one whose **Open** was clicked **Opened**; a record goes when the
task leaves the list, or after three days.

## Progress

- `columns`: `[{key, label, sub}]`, the stage columns. A row's `cells[key]` is `{state, short, detail, open}` with
  `state` one of `todo`, `wip`, `wait`, `done`, `skip`, `bad`.
- `routes`: `[{key, label}]`, the destination columns. A row's `routes[key]` is `{value, sub, label, tone, url, tip}`:
  a `value` (a number) is drawn large in green with `sub`, a second figure, small under it; otherwise `label` as a
  chip in its tone. A row's `when` is drawn on two lines here, its label above its date.
- `rows`: `[{id, number: {text, tone, tip}, title, sub, when, cells, routes, filters: [key], sort}]`, drawn in
  `sort` order. `filters` lists the keys of `filters` ( `[{key, label}]`) the row belongs to; the page shows a chip
  per filter and an **All** chip.
- `lists`: `[{key, title, subtitle, description, sections: [{title, items: [{item, label, title, right}]}]}]`,
  shown under the extra chip **Lists** (for example playlists or series).

## Overview

The first tab, when the manifest's `tabs` lists `flow`: every project as one row of its workflow, so whose move it is
reads at a glance. A **box** is a step a person does (a review, a pick, an approval); an **arrow** is a step an agent
does. The colour is the state.

- `steps`: `[{key, label, sub, short, kind: "human" | "agent", tip}]`, in workflow order. `short` is the text inside
  a box (default `label`); an arrow has no text. The header shows, under each step, how many of the rows shown wait
  there for a person (a box in `wait`) or sit there with an agent (an arrow in `wip`).
- `rows`: `[{id, number: {text, tone, tip}, title, sub, turn, turn_tip, steps, tail, filters: [key], sort}]`.
  `steps[key]` is `{state, label, tip, open}` with `state` one of `done`, `wait` (a person's move), `wip` (an agent's
  move), `todo`, `skip`, `bad`; `label` replaces the box text, `open` makes the box a link.
- `turn`: `human`, `agent`, `idle` (not finished and nobody's move), `done` or `bad`. Without it the page takes
  `bad`, then `human` if a step waits, `agent` if a step is `wip`, `done` if every step is done or skipped, else `idle`.
  The page shows chips for the first three, then one per `filters` entry (`[{key, label}]`, the first is the
  default), then **All**.
- `tail`: `{label, items: [{key, label, mark}]}`: small squares after the chain, for example destinations. A row's
  `tail[key]` is `{state, mark, tip, url}`, coloured by `state` as a tone (`done`, `scheduled`, `wait`, `wip`, `bad`).
- `when` (optional, per row): the same object as in Progress; when any row has one, a **Date** column follows the title.
- `owners` (optional): `[{key, label, color, tip}]`, the agents that can be responsible for a project, each with a
  `#rrggbb` colour. When present, an **Owner** column follows the title and the legend lists them. A row's `owner` is
  `{key, label, tip, active}` or `null`: the arrows still ahead of that row (`wip` and `todo`) take its owner's
  colour, and on a row with no owner a `wip` arrow is drawn grey and still. `active` (optional) says whether the
  owner is working right now, for a server that can tell: with `false` the row's `wip` arrow keeps the owner's
  colour but does not move, and the owner pill is drawn faint; leave it out when it is not known, and the arrow
  moves as before. A step's own `owner` (same shape, or `null`)
  overrides the row's for that arrow, for a step another agent does. A server that sends `owners` should not send
  `turn: "agent"` for a row with no owner, since nobody is working on it; `idle` says that.
  An owner may carry `keys`, the other agents a project shared among several also belongs to. With `owners`, the
  toolbar has the **owner filter** (see Tasks): a row shows for an agent when its owner's `key` or `keys` names it,
  or when one of its `wip` steps has that agent as its own owner; **nobody** shows the rows with neither.

## Detail panel

`sections` is a list; each has a `type` and a `title`:

| type | fields | drawn as |
|---|---|---|
| `fields` | `fields: [{label, value, tone, edit}]`, `edit` = `{action, kind: number\|select\|text, value, options: [[value, label]], clear, confirm}` | label and value; an `edit` adds the control and a **Save** (and **Clear**) button |
| `links` | `links: [{label, url, note}]` | an **Open** button per link |
| `steps` | `items: [{who, tone, text, ref}]` | one line per step, `who` as a badge |
| `cards` | `cards: [{title, pill: {text, tone}, lines: [{text, tone}], images: [url], details: [{title, lines}]}]` | a box per card |
| `stages` | `stages: [{key, label, state, state_label, detail, note}]`, `edit` = `{action, options: [[value, label]]}` | a box per stage, with **Mark**: a state and a note posted as `{action, item, target: key, value: {state, note}}` |
| `chart` | `series: [{label, points: [[time, value]], scale, color}]`, `marks: [{at, label}]`, `unit`, `note`, `table`, `empty` | a line chart over time (ISO time or date), a point's value on hover, dashed marks; series share one axis unless `scale: "own"`; `table: true` adds every point as a table |
| `docs` | `docs: [{name, kind, mtime, heading}]` | a list; a click reads `/hub/api/doc?id=&name=` into a reader (a small Markdown subset) |

## Pages

`pages`: `[{key, group, group_title, group_sub, group_when, title, label, when, filter, state, chips, lines, open,
stoppable}]`. `state` is `running`, `starting`, `stopped`, `error` or `unknown`; `chips` are `{text, tone, tip}`;
`lines` are `{text, tone}` drawn under the state. Rows are grouped by `group` in list order. `filters`:
`[{key, label}]` adds a chip per `filter` value.

## Resources

`cards`: `[{title, sub, age, note, meters, inputs, sections}]`:

- `meters`: `[{label, frac, text}]`, a bar from 0 to 1; above 0.75 it turns yellow and above 0.92 red.
- `inputs`: `[{action, target, label, value, kind: "time"}]`: a field whose change posts its value.
- `sections`: `[{title, items: [{pill: {text, tone}, label, subs: [{text, tone}], right, select, buttons}]}]` with
  `select` = `{action, target, value, options: [[value, label]]}` and `buttons` = `[action + target]`.

The reference server fills one card for the local machine (CPU, memory, each fixed disk, and each NVIDIA GPU
through `nvidia-smi` when it is on the PATH). A provider's `resources()` adds its own cards after it.

## Provider

Any of these methods may be missing; each returns the route's JSON (or a part of it) and should be quick, because
the page asks every few seconds:

```python
class Provider:
    def tasks(self) -> dict: ...                 # merged into /hub/api/tasks (buckets appended, groups updated)
    def progress(self) -> dict: ...              # /hub/api/progress
    def flow(self) -> dict: ...                  # /hub/api/flow; having it adds the Overview tab
    def item(self, id: str) -> dict: ...         # /hub/api/item
    def doc(self, id: str, name: str) -> dict: ...
    def action(self, body: dict) -> dict: ...    # /hub/api/action, for anything the reference server does not own
    def resources(self) -> list[dict]: ...       # cards appended to /hub/api/resources
    def extra_tabs(self) -> list[dict]: ...      # [{key, label, url, scripts}], shown as frames
    def manifest(self) -> dict: ...              # {title, lang, labels, defaults} for /hub/api/manifest
    def http(self, request: dict) -> dict | None: ...  # any other request to the hub (since 0.3.0)
    def start(self) -> None: ...                 # when the hub starts (since 0.3.0)
    def stop(self) -> None: ...                  # when the hub ends (since 0.3.0)
    def pages(self) -> dict | list: ...          # your own pages on Pages (since 0.3.1)
    def open_page(self, key: str, request: dict) -> dict | None: ...  # /hub/open/<key> for them
    def stop_page(self, key: str) -> dict | None: ...                 # Stop for them
    def raw(self, name: str) -> dict | None: ...  # an answer prepared ahead of time, sent as its bytes
    def versions(self) -> dict: ...               # {answer name: version}, behind /hub/api/stream
    def summary(self) -> dict: ...                # {todo, generated, computing, error} for /hub/api/summary
```

**Prepared answers.** The methods above run on every request. A provider whose answers are expensive (a walk over
many projects, a query) should build them in its own thread or process when its data changes, and hand over the
finished bytes: `raw(name)` is asked first, with `name` one of `tasks`, `tasks.full`, `flow`, `flow.full`,
`progress`, `pages`, `summary` (`.full` for `?full=1`), and answers
`{"body": <the JSON as bytes>, "etag": "<version>", "gzip": <the same, gzipped; optional>}` or `None` (the
method is then called as before). The hub sends the bytes untouched, answers 304 from the version, and sends the
gzip to a client that takes it, so a request costs a lookup. `tasks`, `pages` and `summary` are taken from `raw()`
only while the register holds no folder of its own, because the register's rows are otherwise merged in.
`versions()` returns the versions of the answers that can change (`{"tasks": "...", "flow": "...", ...}`); the
hub asks it once a second for each open page and reports the changes on `/hub/api/stream`. Without it there is no
stream. `summary()` is the Tasks count without the task list; the register's waiting folders are added to its
`todo`.

**Your own pages.** A team often has review pages that are not CueCut folders: another local tool, a page with
its own server. `pages()` returns Pages rows (the shape under "Pages" above, or `{pages, filters}`); they are listed
after the register's, and their `filters` are added to the register's. Give a row `open: "/hub/open/<key>"` so the
page goes through the hub:

- `/hub/open/<key>` for a key the register does not hold calls `open_page(key, request)` (`request` as for
  `http()`). Answer `{"url": "..."}` (a redirect, absolute or a path on the hub), `{"port": 8765, "path": "/",
  "query": "..."}` for a server on this machine (the hub keeps the host name the browser used, so a LAN device
  reaches it too; put any token that server needs in `query`, using `request["local"]`), `{"error": "..."}` (503),
  a full response like `http()`'s (for example a page saying it is starting), or `None` (404). Starting the
  server is yours to do in `open_page`.
- **Stop** on such a row posts `/hub/api/stop {key}`, which calls `stop_page(key)`: answer `{"state": "stopped"}`
  (or `running` with an `error`), or `None` (404).

A key the register holds always stays the register's: a provider row with the same key is not listed.

`manifest()`: its `labels` and `defaults` go into the manifest; its `title` and `lang` are used when the home
config's `hub` does not set them.

**Background work.** `cuecut hub` loads the provider when it starts, not on the first request, and calls `start()`
once; `stop()` is called when the hub ends. Start your own threads in `start()` (a poll, a queue, a periodic check)
and make them daemon threads. A provider the home config names while the hub runs is started when it is loaded,
and the one it replaces is stopped. An error in either is printed and does not stop the hub.

**Your own routes.** Every GET or POST the hub does not answer itself goes to `http(request)`, after the LAN gate:

| `request` key | value |
|---|---|
| `method` | `GET` or `POST` |
| `path` | the path, unquoted (`/team/report.html`) |
| `query` | the raw query string, without `?` |
| `headers` | the request headers, as a dict |
| `body` | the request body as bytes; `b""` for a GET |
| `local` | true when the request comes from this machine |

Answer `None` to decline (the hub answers 404), or `{status, headers, body}`: `status` defaults to 200; `body` is
bytes, a str (sent as `text/plain` unless `headers` names a type) or a dict or list (sent as JSON). A redirect is
`{"status": 302, "headers": {"Location": "/somewhere"}}`. The hub's own routes always come first, so a provider
cannot replace them; keep yours under a prefix of your own. An `http()` that raises is logged and answered 404.

**Home config keys for the hub** (the `hub` object of `~/.cuecut/config.json`):

| key | meaning |
|---|---|
| `provider` | `"module:attr"` or `"path/to/file.py:attr"` |
| `title`, `lang` | the page's title and default language |
| `changes` | `"local"`: every POST from another device is refused with 403 (actions, Stop, and a provider's own POST routes); reads stay open behind the LAN token |
| `local_resources` | `false`: Resources leaves out the built-in card of this machine, for a provider whose cards already show it |

An extra tab is a frame whose page runs no scripts. `scripts: true` lets it run them (and submit forms, open
popups, download), for a page that is an application, such as another local tool; the frame then fills the window.
Set it only for a page you serve or trust: a script there can act as the hub page can.

A provider runs in the hub's process with your rights, like a hook in your home config; CueCut never loads one from
a review folder.
