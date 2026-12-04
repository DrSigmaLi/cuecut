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


class HubProtocolTest(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
