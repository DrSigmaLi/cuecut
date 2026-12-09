"""The hub protocol (docs/HUB.md): every route through a real hub server, the demo provider, and a broken one.
Run: python -m unittest discover -s tests"""
import json
import os
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from cuecut import api, hub, hubproto

from test_core import write_wav

DEMO = Path(__file__).resolve().parents[1] / "examples" / "hub_provider.py"


class HubServer(unittest.TestCase):
    """A real hub on a free port, in a scratch home with one ready folder. No tests of its own."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.home = root / "_home"
        self.home.mkdir()
        self.env = mock.patch.dict(os.environ, {"CUECUT_HOME": str(self.home)})
        self.env.start()
        self.folder = root / "cut"
        self.folder.mkdir()
        write_wav(self.folder / "take.wav", seconds=0.2)
        api.submit(self.folder, ready=True)
        hubproto._provider.update(spec=None, obj=None, error="")
        self.srv = hub.make_hub_server(hub.Hub((8701, 8702), False, 0), 0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.env.stop()
        self.tmp.cleanup()

    def get(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=10) as r:
            return json.loads(r.read())

    def post(self, path, body):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())


class HubProtocolTest(HubServer):
    def provide(self, spec):
        (self.home / "config.json").write_text(json.dumps({"hub": {"title": "T", "provider": spec}}), encoding="utf-8")

    def test_without_a_provider(self):
        m = self.get("/hub/api/manifest")
        self.assertEqual((m["protocol"], m["title"]), (1, "CueCut hub"))
        t = self.get("/hub/api/tasks")
        self.assertEqual([x["group"] for x in t["buckets"]["todo"]], ["rounds"])  # a ready folder: the reviewer's move
        p = self.get("/hub/api/pages")
        self.assertEqual((p["pages"][0]["filter"], p["filters"][0]["key"]), ("audio", "audio"))
        self.assertEqual(self.get("/hub/api/progress"), {})
        self.assertFalse(self.get("/hub/api/item?id=x")["ok"])
        r = self.get("/hub/api/resources")
        self.assertEqual(r["cards"][0]["meters"][0]["label"], "CPU")
        self.assertEqual(self.post("/hub/api/action", {"action": "x"})[0], 400)

    def test_the_demo_provider(self):
        self.provide(f"{DEMO}:Demo")
        self.assertEqual(self.get("/hub/api/manifest")["title"], "T")
        t = self.get("/hub/api/tasks")
        self.assertIn("review", {x["group"] for x in t["buckets"]["todo"]})
        self.assertIn("rounds", {x["group"] for x in t["buckets"]["todo"]})  # the register's rounds stay
        p = self.get("/hub/api/progress")
        self.assertEqual(len(p["rows"]), 4)
        self.assertEqual(p["rows"][0]["routes"]["web"]["value"], 1520)
        it = self.get("/hub/api/item?id=p2")
        self.assertEqual([s["type"] for s in it["sections"]], ["fields", "steps", "cards", "stages", "docs"])
        self.assertIn("# Second episode", self.get("/hub/api/doc?id=p2&name=notes.md")["text"])
        self.assertEqual(self.post("/hub/api/action", {"action": "number", "item": "p2", "value": 7}), (200, {"ok": True}))
        self.assertEqual(self.post("/hub/api/action", {"action": "stage", "item": "p2", "target": "edit",
                                                       "value": {"state": "done", "note": ""}})[0], 200)
        row = next(r for r in self.get("/hub/api/progress")["rows"] if r["id"] == "p2")
        self.assertEqual((row["number"]["text"], row["cells"]["edit"]["state"]), ("#7", "done"))
        self.assertEqual(len(self.get("/hub/api/resources")["cards"]), 2)

    def test_a_broken_provider_never_breaks_the_page(self):
        bad = self.home / "bad.py"
        bad.write_text("class P:\n    def progress(self):\n        raise RuntimeError('boom')\n", encoding="utf-8")
        self.provide(f"{bad}:P")
        with mock.patch("sys.stderr"):
            self.assertEqual(self.get("/hub/api/progress"), {})
            self.assertEqual(len(self.get("/hub/api/tasks")["buckets"]["todo"]), 1)
        self.provide(f"{self.home / 'missing.py'}:P")
        with mock.patch("sys.stderr"):
            self.assertIn("hub provider", self.get("/hub/api/manifest")["error"])


ROUTES = '''
import json
from pathlib import Path
HOME = Path(__file__).parent

class P:
    def start(self):
        (HOME / "started").write_text("1")
    def stop(self):
        (HOME / "stopped").write_text("1")
    def manifest(self):
        return {"title": "from provider", "labels": {"number": "No."}, "defaults": {"hidden_tabs": ["resources"]}}
    def resources(self):
        return [{"title": "queue"}]
    def http(self, req):
        if req["path"] == "/x/text":
            return {"body": "hello " + req["query"]}
        if req["path"] == "/x/json":
            return {"status": 201, "body": {"local": req["local"], "method": req["method"]}}
        if req["path"] == "/x/echo":
            return {"body": req["body"], "headers": {"Content-Type": "application/octet-stream"}}
        if req["path"] == "/x/go":
            return {"status": 302, "headers": {"Location": "/elsewhere"}}
        if req["path"] == "/x/bad":
            return {"body": 42}
        if req["path"] == "/x/raise":
            raise RuntimeError("boom")
        return None
'''


class ProviderRoutesTest(HubServer):
    """0.3.0: start and stop, http() for every other request, the manifest merge, changes from this machine only,
    and Resources without the built-in card."""

    def provide(self, spec, **hub_cfg):
        (self.home / "config.json").write_text(json.dumps({"hub": {"provider": spec, **hub_cfg}}), encoding="utf-8")

    def raw(self, path, data=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data,
                                     method="POST" if data is not None else "GET")
        opener = urllib.request.build_opener(NoRedirect)
        try:
            with opener.open(req, timeout=10) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def setUp(self):
        super().setUp()
        (self.home / "routes.py").write_text(ROUTES, encoding="utf-8")
        self.spec = f"{self.home / 'routes.py'}:P"

    def tearDown(self):
        hubproto.stop()
        super().tearDown()

    def test_start_and_stop(self):
        self.provide(self.spec)
        hubproto.start()
        self.assertTrue((self.home / "started").exists())  # loaded at start, before any request
        hubproto.stop()
        self.assertTrue((self.home / "stopped").exists())

    def test_a_provider_named_later_is_started_when_loaded(self):
        hubproto.start()  # no provider yet
        self.provide(self.spec)
        self.get("/hub/api/manifest")
        self.assertTrue((self.home / "started").exists())

    def test_http(self):
        self.provide(self.spec)
        self.assertEqual(self.raw("/x/text?a=1")[::2], (200, b"hello a=1"))
        code, headers, body = self.raw("/x/json")
        self.assertEqual((code, json.loads(body)), (201, {"local": True, "method": "GET"}))
        self.assertTrue(headers["Content-Type"].startswith("application/json"))
        self.assertEqual(self.raw("/x/echo", b"\x00\x01")[::2], (200, b"\x00\x01"))
        code, headers, _ = self.raw("/x/go")
        self.assertEqual((code, headers["Location"]), (302, "/elsewhere"))
        self.assertEqual(self.raw("/x/none")[0], 404)  # declined
        with mock.patch("sys.stderr"):
            self.assertEqual(self.raw("/x/bad")[0], 500)
            self.assertEqual(self.raw("/x/raise")[0], 404)
        self.assertEqual(self.get("/hub/api/tasks")["buckets"]["todo"][0]["group"], "rounds")  # the hub's own first

    def test_manifest_merge(self):
        self.provide(self.spec)
        m = self.get("/hub/api/manifest")
        self.assertEqual((m["title"], m["labels"], m["defaults"]),
                         ("from provider", {"number": "No."}, {"hidden_tabs": ["resources"]}))
        self.provide(self.spec, title="mine")
        self.assertEqual(self.get("/hub/api/manifest")["title"], "mine")  # the config wins

    def test_changes_local(self):
        self.provide(self.spec, changes="local")
        self.assertEqual(self.raw("/x/echo", b"ok")[0], 200)  # this machine
        with mock.patch("cuecut.lan_gate.is_local", return_value=False):
            self.assertEqual(self.post("/hub/api/action", {"action": "x"})[0], 403)
            self.assertEqual(self.raw("/x/echo", b"ok")[0], 403)
            self.assertEqual(self.raw("/x/text")[0], 200)  # reads stay open
        self.provide(self.spec)
        with mock.patch("cuecut.lan_gate.is_local", return_value=False):
            self.assertEqual(self.raw("/x/echo", b"ok")[0], 200)  # not set: as before

    def test_local_resources_off(self):
        self.provide(self.spec, local_resources=False)
        self.assertEqual(self.get("/hub/api/resources")["cards"], [{"title": "queue"}])
        self.provide(self.spec)
        self.assertEqual(len(self.get("/hub/api/resources")["cards"]), 2)


PAGES = '''
class P:
    def __init__(self):
        self.stopped = []
    def pages(self):
        return {"pages": [{"key": "board-1", "group": "g", "group_title": "Board", "title": "Pictures",
                           "state": "running", "filter": "board", "open": "/hub/open/board-1"},
                          {"key": "cut", "title": "shadows the register's key"}],
                "filters": [{"key": "board", "label": "Boards"}, {"key": "audio", "label": "dup"}]}
    def open_page(self, key, req):
        if key == "board-1":
            return {"port": 9123, "path": "app", "query": "?t=" + ("local" if req["local"] else "lan")}
        if key == "doc":
            return {"url": "/team/doc.html"}
        if key == "slow":
            return {"body": "<p>starting</p>", "headers": {"Content-Type": "text/html; charset=utf-8"}}
        if key == "broken":
            return {"error": "would not start"}
        return None
    def stop_page(self, key):
        if key != "board-1":
            return None
        self.stopped.append(key)
        return {"state": "stopped"}
'''


class ProviderPagesTest(HubServer):
    """0.3.1: a provider's own pages on Pages, opened and stopped through the hub's routes."""

    def setUp(self):
        super().setUp()
        (self.home / "pages.py").write_text(PAGES, encoding="utf-8")
        (self.home / "config.json").write_text(json.dumps({"hub": {"provider": f"{self.home / 'pages.py'}:P"}}),
                                               encoding="utf-8")

    def open(self, key):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/hub/open/{key}")
        try:
            with urllib.request.build_opener(NoRedirect).open(req, timeout=10) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def test_listed_after_the_register(self):
        p = self.get("/hub/api/pages")
        self.assertEqual([x["key"] for x in p["pages"]], ["cut", "board-1"])  # the register's "cut" stays its own
        self.assertEqual(p["pages"][0]["filter"], "audio")
        self.assertEqual([f["key"] for f in p["filters"]], ["audio", "board"])

    def test_open(self):
        code, headers, _ = self.open("board-1")
        self.assertEqual((code, headers["Location"]), (302, "http://127.0.0.1:9123/app?t=local"))
        self.assertEqual(self.open("doc")[1]["Location"], "/team/doc.html")
        code, headers, body = self.open("slow")
        self.assertEqual((code, body), (200, b"<p>starting</p>"))
        self.assertTrue(headers["Content-Type"].startswith("text/html"))
        code, _, body = self.open("broken")
        self.assertEqual((code, json.loads(body)), (503, {"error": "would not start"}))
        self.assertEqual(self.open("nobody")[0], 404)

    def test_stop(self):
        self.assertEqual(self.post("/hub/api/stop", {"key": "board-1"}), (200, {"state": "stopped"}))
        self.assertEqual(hubproto.provider().stopped, ["board-1"])
        self.assertEqual(self.post("/hub/api/stop", {"key": "nobody"})[0], 404)
        self.assertEqual(self.post("/hub/api/stop", {"key": "cut"}), (200, {"state": "stopped"}))  # the register's


PREPARED = '''
import gzip, json

FLOW = json.dumps({"steps": [], "rows": [{"id": "a"}], "more": {"": 3}}).encode()
FULL = json.dumps({"steps": [], "rows": [{"id": "a"}, {"id": "b"}, {"id": "c"}]}).encode()

class P:
    asked = []
    version = "v1"
    def flow(self):
        return {"steps": [], "rows": [], "computed": True}
    def tasks(self):
        return {"buckets": {"todo": [{"group": "mine", "label": "x"}, {"group": "other", "label": "y"}]}, "urgent": ["mine"]}
    def raw(self, name):
        P.asked.append(name)
        if name == "flow":
            return {"body": FLOW, "etag": P.version, "gzip": gzip.compress(FLOW)}
        if name == "flow.full":
            return {"body": FULL, "etag": "full-" + P.version}
        if name == "tasks":
            return {"body": b'{"buckets": {}, "prepared": true}', "etag": "t1"}
        return None
    def versions(self):
        return {"flow": P.version}
'''


class FastAnswersTest(HubServer):
    """Answers the page re-reads: a version (ETag) and 304, gzip, the provider's prepared answers, the Tasks count on
    its own, the change stream, and the manifest written into the page."""

    def provide(self, spec):
        (self.home / "config.json").write_text(json.dumps({"hub": {"provider": spec}}), encoding="utf-8")

    def setUp(self):
        super().setUp()
        (self.home / "prepared.py").write_text(PREPARED, encoding="utf-8")
        self.spec = f"{self.home / 'prepared.py'}:P"

    def ask(self, path, **headers):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def test_unchanged_answer_is_304(self):
        status, h, body = self.ask("/hub/api/tasks")
        self.assertEqual((status, h["Cache-Control"]), (200, "no-cache"))
        self.assertTrue(json.loads(body)["buckets"]["todo"])
        self.assertEqual(self.ask("/hub/api/pages", **{"If-None-Match": self.ask("/hub/api/pages")[1]["ETag"]})[0], 304)
        status, h2, body = self.ask("/hub/api/pages", **{"If-None-Match": '"something-else"'})
        self.assertEqual((status, bool(body)), (200, True))

    def test_the_page_files(self):
        status, h, body = self.ask("/")
        self.assertIn(b"window.__HUB_BOOT__=", body)
        boot = body.split(b"window.__HUB_BOOT__=", 1)[1].split(b"</script>", 1)[0]
        self.assertEqual(json.loads(boot)["manifest"]["protocol"], 1)
        status, h, body = self.ask("/_desk/style.css")
        self.assertEqual(self.ask("/_desk/style.css", **{"If-None-Match": h["ETag"]})[0], 304)

    def test_summary(self):
        self.assertEqual(self.get("/hub/api/summary")["todo"], 1)  # the ready folder waits for the reviewer
        self.provide(self.spec)
        self.assertEqual(self.get("/hub/api/summary")["todo"], 2)  # and the provider's one urgent to-do

    def test_prepared_answers(self):
        self.provide(self.spec)
        import gzip
        status, h, body = self.ask("/hub/api/flow")
        self.assertEqual((status, h["ETag"], json.loads(body)["more"]), (200, '"v1"', {"": 3}))
        self.assertIsNone(h["Content-Encoding"])
        status, h, body = self.ask("/hub/api/flow", **{"Accept-Encoding": "gzip"})
        self.assertEqual((h["Content-Encoding"], len(json.loads(gzip.decompress(body))["rows"])), ("gzip", 1))
        self.assertEqual(self.ask("/hub/api/flow", **{"If-None-Match": '"v1"'})[0], 304)
        status, h, body = self.ask("/hub/api/flow?full=1")
        self.assertEqual((h["ETag"], len(json.loads(body)["rows"])), ('"full-v1"', 3))
        # no prepared progress: the provider's method answers; the register has a folder of its own, so its tasks
        # are merged and the prepared task list is not used
        self.assertEqual(self.get("/hub/api/progress"), {})
        t = self.get("/hub/api/tasks")
        self.assertNotIn("prepared", t)
        self.assertEqual([x["group"] for x in t["buckets"]["todo"]], ["rounds", "mine", "other"])

    def test_prepared_tasks_when_the_register_is_empty(self):
        hub.remove("cut")
        self.provide(self.spec)
        self.assertTrue(self.get("/hub/api/tasks")["prepared"])

    def test_stream(self):
        self.assertEqual(self.ask("/hub/api/stream")[0], 404)  # no provider: the page keeps its timers
        self.provide(self.spec)
        with mock.patch.object(hub, "STREAM_POLL", 0.05):
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/hub/api/stream", timeout=10) as r:
                self.assertTrue(r.headers["Content-Type"].startswith("text/event-stream"))
                self.assertEqual(json.loads(r.readline().split(b"data: ", 1)[1]), {"flow": "v1"})
                r.readline()
                hubproto.provider().__class__.version = "v2"
                self.assertEqual(json.loads(r.readline().split(b"data: ", 1)[1]), {"flow": "v2"})


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


if __name__ == "__main__":
    unittest.main()
