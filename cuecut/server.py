"""The review page server: one review folder, one port.

Routes
  /                    the page (web/index.html)
  /_desk/<file>        the page's scripts and styles (web/)
  /_bundle/<file>      the Remotion bundle, when the folder plays a composition
  /api/config          what this page plays: title, mode (video | audio | remotion), media URL, language
  /api/state           version stamps of media, cues, props, bundle and notes, plus the last build error and,
                       when the bundle is older than a source it depends on, which source (`stale`);
                       the page polls it and reloads what changed, keeping the playhead
  /api/cues            the cue list (subtitle lines) on the media clock
  /api/peaks           the waveform: 0..255 peaks at 50 per second and the clipping buckets
  /api/props           the Remotion input props
  /api/notes           GET list, POST create {t, t2?, text, suggest?, cue?, category?}
  /api/notes/<id>      PATCH {status|text|suggest|reply|category|t|t2}, DELETE
  /api/round           GET whose move it is and whether the cut is approved (rounds.py);
                       POST {"action": "handback" | "approve" | "reopen"}, the reviewer's steps. The page sends the
                       header X-CueCut-Reviewer with it; a request without the header is refused. That is a tripwire
                       against an agent's stray request, not a lock: approving is the reviewer's by agreement
  /api/choices         GET the spots where the agent offers candidates, with the reviewer's picks (choices.py);
                       POST {"slot", "candidate"} records a pick, "candidate": null withdraws it. Reviewer header
                       required, as for /api/round
  /choice-files/<n>/<path>   a file of the n-th choice folder (choices.py), for candidate thumbnails and previews
  /files/<path>        a file of the review folder (of its root, when review.json sets one), with Range support;
                       no state folder and no review.json is served

Writes only to the state folder (notes.json, picks.json, events.log, the bundle).
"""
from __future__ import annotations

import json
import mimetypes
import os
import re
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from . import api, choices, hooks, lan_gate, media
from .config import Config
from .notes import NoteError

WEB = Path(__file__).resolve().parent / "web"
PROBE_HEADER = "X-CueCut-Probe"  # the hub's liveness probe; it does not count as activity
REVIEWER_HEADER = "X-CueCut-Reviewer"  # set by the page on the reviewer's own steps (hand back, approve)
TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".json": "application/json",
         ".html": "text/html; charset=utf-8", ".svg": "image/svg+xml", ".wav": "audio/wav", ".mp3": "audio/mpeg",
         ".m4a": "audio/mp4", ".flac": "audio/flac", ".ogg": "audio/ogg", ".opus": "audio/ogg", ".aac": "audio/aac",
         ".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime",
         ".mkv": "video/x-matroska", ".srt": "text/plain; charset=utf-8", ".vtt": "text/vtt",
         ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf", ".otf": "font/otf",
         ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}


def _stamp(p: Path | None) -> int:
    try:
        return p.stat().st_mtime_ns if p else 0
    except OSError:
        return 0


AUDIO = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac", ".opus"}


def mode_of(cfg: Config) -> str:
    """What the page plays: "remotion", "board" (pictures: `items`), "text" (a script with no recording: cues only),
    "audio" or "video"."""
    if cfg.remotion:
        return "remotion"
    if not cfg.media and cfg.items:
        return "board"
    if not cfg.media:
        return "text"
    return "audio" if cfg.media.suffix.lower() in AUDIO else "video"


class App:
    def __init__(self, cfg: Config, lan_token: str | None = None, idle_exit: int = 0,
                 folder: api.Folder | None = None):
        self.cfg = cfg
        self.folder = folder or api.Folder(cfg)
        self.store = self.folder.store
        self.rounds = self.folder.rounds
        self.lan_token = lan_token
        self.idle_exit = idle_exit
        self.last_request = time.monotonic()
        self.boot = str(time.time_ns())
        self.bundle_dir = cfg.state_dir / "bundle"
        self.bundle_id = 0
        self.built_at = 0  # time_ns the last successful build started
        self.source: tuple[int, str | None] = (0, None)  # newest source the bundle depends on, and its path
        self.error: str | None = None
        self._build_lock = threading.Lock()

    # ------------------------------------------------------------------ remotion
    def build_bundle(self) -> None:
        if not self.cfg.remotion:
            return
        from . import remotion
        with self._build_lock:
            started = time.time_ns()
            try:
                print(remotion.build(self.cfg.remotion, self.bundle_dir), flush=True)
                self.bundle_id = time.time_ns()
                self.built_at = started  # the bundle holds every source saved before this moment
                self.error = None
            except remotion.BuildError as e:
                self.error = str(e)
                print(e, flush=True)
            self.source = remotion.newest_source(self.cfg.remotion, self.bundle_dir, self.not_source())

    def watch_sources(self, stop: threading.Event) -> None:
        """Rebuild when a file the bundle depends on changes, wherever it lives (the build's deps.json), and when
        a source is newer than the bundle because it was saved while the last build ran."""
        from . import remotion
        rem, ignore = self.cfg.remotion, self.not_source()
        newest, which, found = remotion.scan(rem, self.bundle_dir, ignore)
        last = (newest, found)
        while not stop.wait(1.0):
            newest, which, found = remotion.scan(rem, self.bundle_dir, ignore)
            self.source = (newest, which)
            behind = self.error is None and self.built_at and self.built_at < newest <= time.time_ns()
            if (newest, found) != last or behind:
                time.sleep(0.3)  # let the editor finish writing
                self.build_bundle()
                newest, which, found = remotion.scan(rem, self.bundle_dir, ignore)  # the build may list new files
                last = (newest, found)

    def not_source(self) -> list:
        """Data files the page reloads by itself; a rewrite must not rebuild the bundle and reset the player."""
        return [self.cfg.choices] if self.cfg.choices else []

    def stale_payload(self) -> dict | None:
        """The newest source and when the bundle was built, while the bundle is older than that source."""
        newest, which = self.source
        if not (self.cfg.remotion and self.built_at and which and newest > self.built_at):
            return None
        try:
            name = os.path.relpath(which, self.cfg.folder)
        except ValueError:  # another drive
            name = which
        return {"file": name.replace("\\", "/"), "source": newest // 1_000_000, "built": self.built_at // 1_000_000,
                "building": self._build_lock.locked()}

    # ------------------------------------------------------------------ payloads
    def mode(self) -> str:
        return mode_of(self.cfg)

    def file_url(self, p: Path | None) -> str | None:
        if not p:
            return None
        return "/files/" + quote(self.cfg.rel(p)) + f"?v={_stamp(p)}"

    def config_payload(self) -> dict:
        c = self.cfg
        return {"title": c.title, "mode": self.mode(), "media": self.file_url(c.media), "audio": self.file_url(c.audio),
                "mediaName": c.rel(c.media), "cues": c.rel(c.cues), "lang": c.lang, "uiLang": c.interface_lang(),
                "waveform": bool(c.audio), "folder": c.folder.name, "choices": bool(c.choices),
                "untrusted": hooks.untrusted(c), "trustCmd": f'cuecut trust "{c.folder}"',
                "items": [{"id": it["id"], "label": it["label"], "sub": it["sub"], "group": it.get("group", ""),
                           "fields": it.get("fields", []),
                           "images": [self.file_url(p) if p.is_file() else None for p in it["images"]]}
                          for it in c.items],
                "pick": c.pick, "sizes": c.sizes, "brief": c.brief, "tags": c.tags}

    def state_payload(self) -> dict:
        c = self.cfg
        return {"boot": self.boot, "media": _stamp(c.media), "audio": _stamp(c.audio), "cues": _stamp(c.cues),
                "props": _stamp(c.remotion.props) if c.remotion else 0, "bundle": self.bundle_id,
                "notes": self.store.version(), "round": self.rounds.version(),
                "choices": self.folder.picks.version() if c.choices else 0, "error": self.error,
                "ranked": self.folder.ranked.version() if self.folder.ranked else 0,
                "stale": self.stale_payload()}

    def cues_payload(self) -> list:
        if not self.cfg.cues:
            return []
        try:
            return media.load_cues(self.cfg.cues, self.cfg.cue_offset, self.cfg.lang)
        except (ValueError, KeyError, json.JSONDecodeError) as e:
            self.error = f"cues: {e}"
            return []

    def peaks_payload(self) -> dict | None:
        p = media.peaks(self.cfg.audio) if self.cfg.audio else None
        if p and self.cfg.audio_offset:
            p = dict(p, offset=self.cfg.audio_offset)  # the cached peaks stay as they are
        return p

    def choices_payload(self) -> dict:
        if not self.cfg.choices:
            return {"slots": [], "problem": None}
        slots, problem = self.folder.picks.slots(urls=True)
        return {"slots": slots, "problem": problem}

    def props_payload(self) -> dict:
        p = self.cfg.remotion.props if self.cfg.remotion else None
        return json.loads(p.read_text(encoding="utf-8")) if p and p.exists() else {}


class Handler(BaseHTTPRequestHandler):
    app: App  # set on the subclass made by make_server
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *a):  # quiet: the console is for build output and errors
        pass

    # ------------------------------------------------------------------ helpers
    def _touch(self):
        if not self.headers.get(PROBE_HEADER):
            self.app.last_request = time.monotonic()

    def send_body(self, body: bytes, ctype: str, status: int = 200, head: bool = False, cache: str = "no-store"):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def send_json(self, obj, status: int = 200, head: bool = False):
        self.send_body(json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8",
                       status, head)

    def read_json(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > 1_000_000:
            raise NoteError("request too large")
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            raise NoteError("body is not JSON") from None
        if not isinstance(body, dict):
            raise NoteError("body must be a JSON object")
        return body

    def send_file(self, p: Path, head: bool = False, cache: str = "no-cache"):
        size = p.stat().st_size
        ctype = TYPES.get(p.suffix.lower()) or mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        m = re.match(r"bytes=(\d*)-(\d*)$", rng or "")
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                a = int(m.group(1))
                b = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
            else:
                a, b = max(0, size - int(m.group(2))), size - 1
            if a >= size or a > b:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        else:
            a, b = 0, size - 1
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(b - a + 1))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        if head:
            return
        with p.open("rb") as f:
            f.seek(a)
            left = b - a + 1
            try:
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except (ConnectionError, OSError):
                pass  # the browser cancels range requests all the time while seeking

    def safe_path(self, root: Path, rel: str) -> Path | None:
        p = (root / unquote(rel)).resolve()
        if not p.is_relative_to(root) or not p.is_file():
            return None
        return p

    # ------------------------------------------------------------------ verbs
    def do_HEAD(self):
        self.do_GET(head=True)

    def do_GET(self, head: bool = False):
        if not lan_gate.admit(self, self.app.lan_token):
            return
        self._touch()
        url = urlparse(self.path)
        path, app = url.path, self.app
        if path in ("/", "/index.html"):
            return self.send_file(WEB / ("board.html" if app.mode() == "board" else "index.html"), head)
        if path.startswith("/_desk/"):
            p = self.safe_path(WEB, path[len("/_desk/"):])
            return self.send_file(p, head) if p else self.send_json({"error": "not found"}, 404, head)
        if path.startswith("/_bundle/"):
            p = self.safe_path(app.bundle_dir, path[len("/_bundle/"):])
            return self.send_file(p, head) if p else self.send_json({"error": "no bundle"}, 404, head)
        if path == "/api/config":
            return self.send_json(app.config_payload(), head=head)
        if path == "/api/state":
            return self.send_json(app.state_payload(), head=head)
        if path == "/api/cues":
            return self.send_json(app.cues_payload(), head=head)
        if path == "/api/peaks":
            return self.send_json(app.peaks_payload(), head=head)
        if path == "/api/props":
            return self.send_json(app.props_payload(), head=head)
        if path == "/api/notes":
            status = parse_qs(url.query).get("status", [None])[0]
            return self.send_json({"title": app.cfg.title, "notes": app.store.list(status)}, head=head)
        if path == "/api/round":
            return self.send_json(app.rounds.state(), head=head)
        if path == "/api/choices":
            return self.send_json(app.choices_payload(), head=head)
        if path == "/api/picks":  # pick mode: the ranked picks
            return self.send_json({"picks": app.folder.picks_ranked(), "count": (app.cfg.pick or {}).get("count", 0)},
                                  head=head)
        if path.startswith("/choice-files/"):
            index, _, rel = path[len("/choice-files/"):].partition("/")
            p = choices.choice_file(choices.choice_dirs(app.cfg), index, rel)
            return self.send_file(p, head) if p else self.send_json({"error": "not found"}, 404, head)
        if path.startswith("/files/"):
            p = self.safe_path(app.cfg.root, path[len("/files/"):])
            # under a root, other review folders may sit beside this one: none of their state folders is served either
            if p is None or p.is_relative_to(app.cfg.state_dir) or p.name == "review.json" \
                    or app.cfg.state_dir.name in p.relative_to(app.cfg.root).parts[:-1]:
                return self.send_json({"error": "not found"}, 404, head)
            return self.send_file(p, head)
        return self.send_json({"error": "not found"}, 404, head)

    def do_POST(self):
        if not lan_gate.admit(self, self.app.lan_token):
            return
        self._touch()
        if urlparse(self.path).path == "/api/round":
            return self._post_round()
        if urlparse(self.path).path == "/api/choices":
            return self._post_choice()
        if urlparse(self.path).path == "/api/picks":
            return self._post_picks()
        if urlparse(self.path).path != "/api/notes":
            return self.send_json({"error": "not found"}, 404)
        try:
            b = self.read_json()
            n = self.app.store.create(b.get("t"), b.get("text", ""), t2=b.get("t2"), suggest=b.get("suggest", ""),
                                      cue=b.get("cue"), category=b.get("category"),
                                      author=str(b.get("author") or "reviewer")[:40])
        except NoteError as e:
            return self.send_json({"error": str(e)}, 400)
        self.send_json(n, 201)

    def _post_round(self):
        r = self.app.rounds
        try:
            action = self.read_json().get("action")
            if not self.headers.get(REVIEWER_HEADER):
                return self.send_json({"error": "handing back and approving are done on the page, by the reviewer; "
                                                f"the request lacks {REVIEWER_HEADER}"}, 403)
            if action == "handback":
                state, made = r.handback()
                return self.send_json(state, 201 if made else 200)
            if action == "approve":
                return self.send_json(r.approve(), 201)
            if action == "reopen":
                return self.send_json(r.reopen())
        except NoteError as e:
            return self.send_json({"error": str(e)}, 400)
        except api.GateRefused as e:
            return self.send_json({"error": f"gate '{e.gate}' refused", "gate": e.gate, "output": e.output,
                                   "exit": e.exit_code}, 409)
        except api.RoundError as e:
            return self.send_json({"error": str(e)}, 409)
        self.send_json({"error": "action must be handback, approve or reopen"}, 400)

    def _post_choice(self):
        try:
            b = self.read_json()
            if not self.headers.get(REVIEWER_HEADER):
                return self.send_json({"error": f"picking is done on the page, by the reviewer; the request lacks "
                                                f"{REVIEWER_HEADER}"}, 403)
            if not self.app.cfg.choices:
                return self.send_json({"error": "this folder offers no choices (review.json names no `choices`)"}, 404)
            cand = b.get("candidate")
            slot = self.app.folder.picks.pick(str(b.get("slot") or ""), None if cand is None else str(cand),
                                              by=str(b.get("author") or "reviewer"))
        except NoteError as e:
            return self.send_json({"error": str(e)}, 400)
        self.send_json(slot)

    def _post_picks(self):
        """Pick mode: {"picks": [item ids in rank order]} replaces the ranked picks. The reviewer's, on the page."""
        try:
            b = self.read_json()
            if not self.headers.get(REVIEWER_HEADER):
                return self.send_json({"error": f"picking is done on the page, by the reviewer; the request lacks "
                                                f"{REVIEWER_HEADER}"}, 403)
            if not self.app.folder.ranked:
                return self.send_json({"error": "this folder picks nothing (review.json names no `pick`)"}, 404)
            st = self.app.rounds.state()
            picks = self.app.folder.ranked.set(b.get("picks"), by=str(b.get("author") or "reviewer"),
                                               approved=st["turn"] == "approved")
        except NoteError as e:
            return self.send_json({"error": str(e)}, 400)
        self.send_json({"picks": picks, "count": self.app.folder.ranked.count})

    def _note_id(self):
        m = re.fullmatch(r"/api/notes/(n\d+)", urlparse(self.path).path)
        return m.group(1) if m else None

    def do_PATCH(self):
        if not lan_gate.admit(self, self.app.lan_token):
            return
        self._touch()
        nid = self._note_id()
        if not nid:
            return self.send_json({"error": "not found"}, 404)
        try:
            n = self.app.store.update(nid, **self.read_json())
        except KeyError:
            return self.send_json({"error": f"no note {nid}"}, 404)
        except NoteError as e:
            return self.send_json({"error": str(e)}, 400)
        self.send_json(n)

    def do_DELETE(self):
        if not lan_gate.admit(self, self.app.lan_token):
            return
        self._touch()
        nid = self._note_id()
        if not nid:
            return self.send_json({"error": "not found"}, 404)
        try:
            self.app.store.delete(nid)
        except KeyError:
            return self.send_json({"error": f"no note {nid}"}, 404)
        self.send_json({"deleted": nid})


def make_server(cfg: Config, host: str = "127.0.0.1", port: int = 8791, lan: bool = False,
                idle_exit: int = 0, folder: api.Folder | None = None) -> tuple[ThreadingHTTPServer, App]:
    app = App(cfg, lan_gate.token() if lan else None, idle_exit, folder)
    handler = type("BoundHandler", (Handler,), {"app": app})
    srv = ThreadingHTTPServer(("0.0.0.0" if lan else host, port), handler)
    srv.daemon_threads = True
    return srv, app


def serve(cfg: Config, port: int = 8791, lan: bool = False, idle_exit: int = 0, open_browser: bool = False,
          folder: api.Folder | None = None) -> None:
    srv, app = make_server(cfg, port=port, lan=lan, idle_exit=idle_exit, folder=folder)
    port = srv.server_address[1]
    stop = threading.Event()
    if cfg.remotion:
        app.build_bundle()
        threading.Thread(target=app.watch_sources, args=(stop,), daemon=True).start()
    if idle_exit:
        def idle():
            while not stop.wait(30):
                if time.monotonic() - app.last_request > idle_exit:
                    print(f"no request for {idle_exit} s, exiting", flush=True)
                    srv.shutdown()
                    return
        threading.Thread(target=idle, daemon=True).start()
    url = f"http://127.0.0.1:{port}/"
    print(f"CueCut: {cfg.title}\n  {url}\n  notes: {app.store.path}", flush=True)
    if lan:
        for ip in lan_gate.addresses():
            print(f"  http://{ip}:{port}/?token={app.lan_token}", flush=True)
    if open_browser:
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        srv.server_close()
