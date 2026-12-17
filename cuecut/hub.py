"""The hub: one always-on page listing every review folder, starting each page's server on demand.

The register is <home>/hub.json (home: CUECUT_HOME or ~/.cuecut):
    {"pages": {"<key>": {"folder": "...", "title": "...", "ready": true, "submitted": "...", "port": 8712, "pid": 1234}}}

`cuecut submit <folder>` adds or refreshes an entry; the hub page lists them with their note counts and with whose
move each one is (rounds.py), the ones waiting for the reviewer first under "Needs you". Opening an
entry starts `cuecut serve <folder> --port <free port in the pool> --idle-exit <seconds>` when no server answers
on the entry's port, waits for it, and redirects there. A page server ends itself after the idle time and is started
again on the next visit. The hub's liveness probe sends X-CueCut-Probe so it does not keep a page alive.

Routes: /  the hub page;  /hub/api/list;  /hub/open/<key>;  POST /hub/api/remove {key};  POST /hub/api/stop {key};
and the hub protocol the page reads (docs/HUB.md, hubproto.py): /hub/api/manifest, tasks, progress, flow, summary,
item, doc, pages, resources, stream and POST /hub/api/action. The page's files and the answers it re-reads carry an
ETag (304 when unchanged) and go out gzipped to a client that takes it; a provider's prepared answer (`raw()`) is
sent as its bytes; /hub/api/stream tells the page when an answer changed. Any other GET or POST goes to the provider's http() (404 when it
declines); the provider is started when the hub starts and stopped when it ends. A provider's own pages (its
pages(), since 0.3.1) are listed on Pages, and /hub/open/<key> and Stop hand a key the register lacks to its
open_page() and stop_page(). With `"changes": "local"` in the
home config's "hub", every POST from another device is refused (403).

The page (web/hub.html) has four tabs, Tasks, Progress, Pages and Resources, and a detail panel; it reads only the
hub protocol (docs/HUB.md). Here Tasks splits the folders by whose move it is: To do (`needs_you`, the reviewer's
move with something to look at), In progress (handed back, with the agent) and Done (`done`: the cut on disk is the
approved one); Pages lists every folder, filtered by `kind`; Resources shows this machine. A provider named in the
home config adds Progress, the detail panel and its own tasks and resource cards. A row of /hub/api/list carries
`kind` and `done` besides the fields below. Stop ends a page server the hub started; the next Open starts it again.

For integrations (API version 1):
    meta     `cuecut submit <folder> --meta owner=ana --meta lang=de` (or api.submit(..., meta={...})) keeps
             free-form text on the entry; `--meta key=` removes a key. The hub shows it and /hub/api/list
             returns it as `meta`.
    columns  an installed package can add a column to every row through the entry point group
             `cuecut.hub_columns`: a callable column(row: dict) -> {"label": str, "value": str} | None, given
             the row /hub/api/list returns (key, title, folder, ready, submitted, meta, counts, round, ...).
             Its result is in the row's `columns` as {"name", "label", "value"}; a column that raises shows
             "-" and the error goes to stderr. It never breaks the list.
"""
from __future__ import annotations

import gzip
import hashlib
import http.client
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import api, hubproto
from . import config as config_mod
from . import lan_gate
from .server import PROBE_HEADER, WEB, mode_of

_lock = threading.Lock()
GZIP_MIN = 1400         # bytes: a smaller answer fits one packet either way
STREAM_POLL = 1.0       # seconds between two looks at the provider's versions
STREAM_BEAT = 15.0      # seconds of silence before a keep-alive comment
BOOT_MARK = b'<script type="module">'  # hub.html: the manifest is written in before its script


def register_path() -> Path:
    return lan_gate.home() / "hub.json"


def load_register() -> dict:
    p = register_path()
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"pages": {}}


def save_register(doc: dict) -> None:
    p = register_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def key_for(folder: Path) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", folder.name).strip("-") or "page"


def submit(folder: str | Path, title: str | None = None, ready: bool = False, key: str | None = None,
           meta: dict | None = None) -> str:
    cfg = config_mod.load(folder)  # refuses a folder with nothing to play
    with _lock:
        doc = load_register()
        pages = doc.setdefault("pages", {})
        k = key or next((k for k, v in pages.items() if Path(v["folder"]) == cfg.folder), None) or key_for(cfg.folder)
        base, i = k, 2
        while k in pages and Path(pages[k]["folder"]) != cfg.folder:
            k, i = f"{base}-{i}", i + 1
        entry = pages.get(k, {})
        entry.update({"folder": str(cfg.folder), "title": title or entry.get("title") or cfg.title, "ready": ready,
                      "submitted": datetime.now().strftime("%Y-%m-%dT%H:%M:%S")})
        if meta:
            kept = {**entry.get("meta", {}), **{str(k): str(v) for k, v in meta.items()}}
            entry["meta"] = {k: v for k, v in kept.items() if v != ""}
        pages[k] = entry
        save_register(doc)
    return k


_columns: list | None = None


def column_fns() -> list:
    """(name, callable) for every installed `cuecut.hub_columns` entry point, loaded once."""
    global _columns
    if _columns is None:
        from importlib.metadata import entry_points  # noqa: PLC0415
        found = []
        for ep in entry_points(group="cuecut.hub_columns"):
            try:
                found.append((ep.name, ep.load()))
            except Exception as e:  # noqa: BLE001
                print(f"cuecut hub: column {ep.name} not loaded: {e}", file=sys.stderr, flush=True)
        _columns = found
    return _columns


def columns(row: dict) -> list[dict]:
    out = []
    for name, fn in column_fns():
        try:
            c = fn(dict(row))
            if c is None:
                continue
            out.append({"name": name, "label": str(c.get("label", name)), "value": str(c.get("value", ""))})
        except Exception as e:  # noqa: BLE001 - a column never breaks the list
            print(f"cuecut hub: column {name} failed on {row.get('key')}: {e}", file=sys.stderr, flush=True)
            out.append({"name": name, "label": name, "value": "-"})
    return out


def remove(key: str) -> bool:
    with _lock:
        doc = load_register()
        gone = doc.get("pages", {}).pop(key, None) is not None
        if gone:
            save_register(doc)
    return gone


def alive(port: int | None) -> bool:
    if not port:
        return False
    try:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=0.6)
        c.request("HEAD", "/api/state", headers={PROBE_HEADER: "1"})
        ok = c.getresponse().status == 200
        c.close()
        return ok
    except OSError:
        return False


def free_port(lo: int, hi: int, taken: set[int]) -> int:
    """The first port of the pool no page and no other program holds. Both addresses a page server may bind are
    tried: on Windows a bind to 0.0.0.0 succeeds while another program listens on 127.0.0.1 at the same port, and
    the page server, binding 127.0.0.1, then fails while the hub sends the browser to that other program."""
    for p in range(lo, hi + 1):
        if p in taken:
            continue
        ok = True
        for host in ("127.0.0.1", "0.0.0.0"):
            with socket.socket() as s:
                try:
                    s.bind((host, p))
                except OSError:
                    ok = False
                    break
        if ok:
            return p
    raise RuntimeError(f"no free port in {lo}-{hi}")


class Hub:
    def __init__(self, pool: tuple[int, int], lan: bool, idle_exit: int):
        self.pool, self.lan, self.idle_exit = pool, lan, idle_exit
        self.token = lan_gate.token() if lan else None

    def listing(self) -> list[dict]:
        out = []
        pages = load_register().get("pages", {})
        # every recorded port is asked at the same time: one after another, each page that is not running cost
        # its whole timeout, and the list is read for several tabs
        ports = sorted({v["port"] for v in pages.values() if v.get("port")})
        up = {}
        if ports:
            with ThreadPoolExecutor(max_workers=min(16, len(ports))) as pool:
                up = dict(zip(ports, pool.map(alive, ports)))
        for k, v in pages.items():
            folder = Path(v["folder"])
            row = {"key": k, "title": v.get("title") or folder.name, "folder": folder.name, "ready": v.get("ready"),
                   "submitted": v.get("submitted"), "running": up.get(v.get("port"), False), "missing": not folder.is_dir(),
                   "meta": v.get("meta") or {}}
            if folder.is_dir():
                try:
                    cfg = config_mod.load(folder)
                    rf = api.Folder(cfg)
                    row["counts"] = rf.store.counts()
                    if cfg.choices:
                        row["choices"] = rf.picks.counts()
                    row["media"] = cfg.rel(cfg.media) if cfg.media else "board" if cfg.items else "remotion"
                    r = rf.round()
                    row["round"] = {k: r[k] for k in ("round", "turn", "handed_back", "taken", "added", "message",
                                                      "to_check", "open_choices", "picked_choices")}
                    row["round"]["approved"] = r["approved"] and r["approved"]["at"]
                    row["kind"] = mode_of(cfg)
                    # finished: the cut on disk is the one approved (an approval the files moved away from is not)
                    row["done"] = r["turn"] == "approved" and bool(r["approved"] and r["approved"].get("current"))
                    # the reviewer's move, and there is something to look at: a page submitted as ready, a turn
                    # the agent returned, or notes the agent marked done
                    row["needs_you"] = r["turn"] == "reviewer" and bool(v.get("ready") or r["round"] > 1
                                                                       or r["to_check"] or r["open_choices"])
                except (config_mod.ConfigError, ValueError, OSError) as e:
                    row["problem"] = str(e)
            row["columns"] = columns(row)
            out.append(row)
        out.sort(key=lambda r: r.get("submitted") or "", reverse=True)
        return out

    def stop(self, key: str) -> dict:
        """End the page server the hub started for this entry (its recorded pid), when one answers on its port.
        Notes live in the folder, so nothing is lost; the next open starts the server again."""
        with _lock:
            v = load_register().get("pages", {}).get(key)
        if not v:
            raise KeyError(key)
        if not alive(v.get("port")):
            return {"state": "stopped"}
        if not v.get("pid"):
            return {"state": "running", "error": "this server was not started by the hub"}
        try:
            os.kill(int(v["pid"]), signal.SIGTERM)  # TerminateProcess on Windows
        except OSError as e:
            return {"state": "running", "error": str(e)}
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and alive(v.get("port")):
            time.sleep(0.1)
        return {"state": "running" if alive(v.get("port")) else "stopped"}

    def open(self, key: str) -> int:
        with _lock:
            doc = load_register()
            v = doc.get("pages", {}).get(key)
            if not v:
                raise KeyError(key)
            if alive(v.get("port")):
                return v["port"]
            taken = {e.get("port") for e in doc["pages"].values() if e.get("port")}
            port = free_port(*self.pool, taken - {v.get("port")})
            cmd = [sys.executable, "-m", "cuecut", "serve", v["folder"], "--port", str(port)]
            if self.idle_exit:
                cmd += ["--idle-exit", str(self.idle_exit)]
            if self.lan:
                cmd.append("--lan")
            log = lan_gate.home() / "logs" / f"{key}.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            flags = 0x00000008 | 0x00000200 if sys.platform == "win32" else 0  # DETACHED_PROCESS | NEW_PROCESS_GROUP
            env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parent.parent))
            with log.open("a", encoding="utf-8") as f:
                proc = subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                        creationflags=flags, start_new_session=sys.platform != "win32", env=env)
            v["port"], v["pid"] = port, proc.pid
            save_register(doc)
        deadline = time.monotonic() + 60  # a Remotion page bundles before it answers
        while time.monotonic() < deadline:
            if alive(port):
                return port
            if proc.poll() is not None:
                raise RuntimeError(f"the page server exited; see {log}")
            time.sleep(0.2)
        raise RuntimeError(f"the page server did not answer within 60 s; see {log}")


def make_hub_server(hub: Hub, port: int) -> ThreadingHTTPServer:
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def send_json(self, obj, status=200):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def send_kept(self, body: bytes, ctype: str, etag: str, gz: bytes | None = None):
            """An answer the browser may keep and must ask about each time (`no-cache` with an ETag): 304 when it
            already holds this version, else the bytes, gzipped when it takes gzip. `gz` is the body compressed
            ahead of time; without it a large body is compressed here for another device only, since compressing
            costs more than this machine's loopback saves."""
            etag = f'"{etag}"'
            if (self.headers.get("If-None-Match") or "").strip() == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            takes = "gzip" in (self.headers.get("Accept-Encoding") or "").lower()
            if takes and gz is None and len(body) > GZIP_MIN and not lan_gate.is_local(self):
                gz = gzip.compress(body, compresslevel=1)
            out = gz if takes and gz is not None else body
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(out)))
            if out is not body:
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(out)

        def send_data(self, obj):
            """A protocol answer built for this request, with a version taken from its bytes: a page that asks again
            and gets the same answer receives 304 and redraws nothing."""
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_kept(body, "application/json; charset=utf-8", hashlib.sha1(body).hexdigest()[:20])

        def send_page(self, f: Path):
            """A file of the page. hub.html carries the manifest (window.__HUB_BOOT__), so the page draws its tabs
            without a request of its own."""
            body = f.read_bytes()
            if f.name == "hub.html":
                boot = json.dumps({"manifest": hubproto.manifest()}).replace("</", "<\\/")
                body = body.replace(BOOT_MARK, b"<script>window.__HUB_BOOT__=" + boot.encode("ascii") + b"</script>\n"
                                    + BOOT_MARK, 1)
            ctype = ("text/html; charset=utf-8" if f.suffix == ".html" else
                     "text/javascript; charset=utf-8" if f.suffix == ".js" else "text/css; charset=utf-8")
            self.send_kept(body, ctype, hashlib.sha1(body).hexdigest()[:20])

        def stream(self):
            """GET /hub/api/stream: server-sent events. One `data:` line of {answer name: version} at the start and
            whenever a version changes (hubproto.versions, asked once a second), so the page reads an answer when
            it changed instead of on a timer. 404 when the provider reports no versions."""
            v = hubproto.versions()
            if v is None:
                return self.send_json({"error": "this hub has no change stream"}, 404)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            last, beat = None, time.monotonic()
            try:
                while True:
                    if v != last:
                        self.wfile.write(b"data: " + json.dumps(v).encode("utf-8") + b"\n\n")
                        self.wfile.flush()
                        last, beat = v, time.monotonic()
                    elif time.monotonic() - beat > STREAM_BEAT:  # also how a closed page is noticed
                        self.wfile.write(b": keep\n\n")
                        self.wfile.flush()
                        beat = time.monotonic()
                    time.sleep(STREAM_POLL)
                    v = hubproto.versions() or {}
            except OSError:
                pass  # the page closed

        def do_GET(self):
            if not lan_gate.admit(self, hub.token):
                return
            path = urlparse(self.path).path
            if path in ("/", "/index.html") or path.startswith("/_desk/"):
                f = WEB / ("hub.html" if path in ("/", "/index.html") else path[len("/_desk/"):])
                f = f.resolve()
                if not f.is_relative_to(WEB) or not f.is_file():
                    return self.send_json({"error": "not found"}, 404)
                return self.send_page(f)
            if path == "/hub/api/list":
                return self.send_json({"pages": hub.listing()})
            # the hub protocol (docs/HUB.md): what the page's tabs and detail panel read
            if path == "/hub/api/manifest":
                return self.send_data(hubproto.manifest())
            qs = parse_qs(urlparse(self.path).query)
            if path in ("/hub/api/tasks", "/hub/api/pages", "/hub/api/progress", "/hub/api/flow", "/hub/api/summary"):
                name = path.rsplit("/", 1)[1]
                # a provider's prepared answer goes out as it is, unless the register's own folders belong in it
                if name in ("progress", "flow") or not load_register().get("pages"):
                    full = name in ("tasks", "flow") and (qs.get("full") or [""])[0] not in ("", "0")
                    hit = hubproto.raw(name + (".full" if full else ""))
                    if hit:
                        return self.send_kept(hit["body"], "application/json; charset=utf-8", hit["etag"], hit["gzip"])
                if name == "tasks":
                    return self.send_data(hubproto.tasks(hub.listing()))
                if name == "pages":
                    return self.send_data(hubproto.pages(hub.listing()))
                if name == "summary":
                    return self.send_data(hubproto.summary(hub.listing()))
                return self.send_data(hubproto.progress() if name == "progress" else hubproto.flow())
            if path == "/hub/api/stream":
                return self.stream()
            if path == "/hub/api/resources":
                return self.send_json(hubproto.resources())
            if path == "/hub/api/item":
                return self.send_json(hubproto.item((qs.get("id") or [""])[0]))
            if path == "/hub/api/doc":
                return self.send_json(hubproto.doc((qs.get("id") or [""])[0], (qs.get("name") or [""])[0]))
            if path.startswith("/hub/open/"):
                key = unquote(path[len("/hub/open/"):])
                host = (self.headers.get("Host") or "127.0.0.1").rsplit(":", 1)[0]
                try:
                    p = hub.open(key)
                except KeyError:
                    return self.open_provider_page(key, host)
                except RuntimeError as e:
                    return self.send_json({"error": str(e)}, 500)
                return self.redirect(f"http://{host}:{p}/")
            if not self.provider_route(b""):
                self.send_json({"error": "not found"}, 404)

        def redirect(self, location: str):
            self.send_response(302)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def request_info(self, body: bytes) -> dict:
            u = urlparse(self.path)
            return {"method": self.command, "path": unquote(u.path), "query": u.query,
                    "headers": {k: v for k, v in self.headers.items()}, "body": body, "local": lan_gate.is_local(self)}

        def open_provider_page(self, key: str, host: str):
            """/hub/open/<key> for a key the register lacks: the provider's own page (hubproto.open_page)."""
            res = hubproto.open_page(key, self.request_info(b""))
            if res is None:
                return self.send_json({"error": f"no page {key}"}, 404)
            if "location" in res:
                return self.redirect(res["location"])
            if "port" in res:
                return self.redirect(f"http://{host}:{res['port']}{res['path']}" + (f"?{res['query']}" if res["query"] else ""))
            if "error" in res:
                return self.send_json({"error": res["error"]}, 503)
            return self.send_answer(res)

        def provider_route(self, body: bytes) -> bool:
            """Hand a request the hub does not answer itself to the provider's http(); False when it declined."""
            res = hubproto.http(self.request_info(body))
            if res is None:
                return False
            self.send_answer(res)
            return True

        def send_answer(self, res: dict):
            """A provider's response, normalised by hubproto._response."""
            self.send_response(res["status"])
            for k, v in res["headers"].items():
                if k.lower() not in ("content-length", "connection", "transfer-encoding"):
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(res["body"])))
            if not any(k.lower() == "cache-control" for k in res["headers"]):
                self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(res["body"])

        def do_POST(self):
            if not lan_gate.admit(self, hub.token):
                return
            if hubproto.changes_local() and not lan_gate.is_local(self):
                self.close_connection = True  # the body is not read
                return self.send_json({"error": "changes are accepted from this machine only"}, 403)
            path = urlparse(self.path).path
            n = int(self.headers.get("Content-Length") or 0)
            if path not in ("/hub/api/remove", "/hub/api/stop", "/hub/api/action"):
                if not self.provider_route(self.rfile.read(n) if n else b""):
                    self.send_json({"error": "not found"}, 404)
                return
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
                key = body.get("key", "")
            except (json.JSONDecodeError, AttributeError):
                return self.send_json({"error": "body must be a JSON object"}, 400)
            if path == "/hub/api/action":
                res = hubproto.action(body)
                return self.send_json(res, 400 if res.get("error") else 200)
            if path == "/hub/api/remove":
                return self.send_json({"removed": remove(key)})
            try:
                self.send_json(hub.stop(key))
            except KeyError:
                res = hubproto.stop_page(key)  # a provider's own page
                self.send_json(res if res is not None else {"error": f"no page {key}"}, 200 if res is not None else 404)

    srv = ThreadingHTTPServer(("0.0.0.0" if hub.lan else "127.0.0.1", port), H)
    srv.daemon_threads = True
    return srv


def run(port: int, pool: tuple[int, int], lan: bool, idle_exit: int) -> None:
    hub = Hub(pool, lan, idle_exit)
    srv = make_hub_server(hub, port)
    print(f"CueCut hub\n  http://127.0.0.1:{port}/\n  register: {register_path()}", flush=True)
    if lan:
        for ip in lan_gate.addresses():
            print(f"  http://{ip}:{port}/?token={hub.token}", flush=True)
    hubproto.start()  # the provider's background work, once the address is bound
    if hubproto.provider_error():
        print(f"  {hubproto.provider_error()}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        hubproto.stop()
        srv.server_close()
