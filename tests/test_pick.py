"""Pick mode: a board whose review.json names `pick`; the reviewer ranks k items, Approve records them with their notes.
Run: python -m unittest discover -s tests"""
import io
import json
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path

import test_core  # noqa: F401 - sets CUECUT_HOME to a scratch folder before cuecut reads it
from cuecut import api, cli, config, events
from cuecut.server import make_server

DEMO = Path(__file__).resolve().parents[1] / "examples" / "make_board_demo.py"


class PickFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "covers"
        subprocess.run([sys.executable, str(DEMO), str(self.folder), "--pick"], check=True, capture_output=True)
        self.f = api.open_folder(self.folder)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, **doc):
        base = json.loads((self.folder / "review.json").read_text(encoding="utf-8"))
        (self.folder / "review.json").write_text(json.dumps({**base, **doc}), encoding="utf-8")

    def test_config(self):
        cfg = config.load(self.folder)
        self.assertEqual((cfg.pick, cfg.sizes), ({"count": 3, "ranked": True}, [240, 120]))
        self.assertEqual((cfg.items[0]["group"], cfg.items[0]["fields"][1]["label"]), ("Title A", "Words"))
        good = (self.folder / "review.json").read_text(encoding="utf-8")
        for bad, why in [({"pick": {"count": 0}}, "count"), ({"pick": {"count": 9}}, "more than"),
                         ({"sizes": [5]}, "sizes"), ({"pick": "three"}, "object")]:
            (self.folder / "review.json").write_text(good, encoding="utf-8")
            self.write(**bad)
            with self.assertRaises(config.ConfigError) as e:
                config.load(self.folder)
            self.assertIn(why, str(e.exception))

    def test_a_text_candidate_has_no_image(self):
        self.write(items=[{"id": "t1", "label": "A title", "fields": [{"label": "Promise", "value": "x"}]},
                          {"id": "t2", "label": "Another"}], pick={"count": 1})
        self.assertEqual(config.load(self.folder).items[0]["images"], [])
        f = api.open_folder(self.folder)
        f.ranked.set(["t2"])
        st = f.rounds.approve()  # the items' text is what is approved: review.json is among the files
        self.assertEqual(st["approved"]["picks"], [{"id": "t2", "rank": 1, "notes": []}])
        self.assertIn("review.json", [x["path"] for x in st["approved"]["files"]])

    def test_a_round_reached_without_the_api_is_still_in_pick_mode(self):
        from cuecut import rounds
        r = rounds.for_config(config.load(self.folder))
        self.assertIsNotNone(r.ranked)
        with self.assertRaises(api.RoundError):
            r.handback()  # no note

    def test_picks_are_checked(self):
        r = self.f.ranked
        for bad in (["c01", "c01"], ["nope"], ["c01", "c02", "c03", "c04"], "c01"):
            with self.assertRaises(api.NoteError):
                r.set(bad)
        r.set(["c03", "c01"])
        self.assertEqual(self.f.picks_ranked(), ["c03", "c01"])
        kinds = [e["kind"] for e in self.f.events()]
        self.assertEqual(kinds.count("pick.ranked"), 1)

    def test_the_round(self):
        f = self.f
        f.ranked.set(["c03", "c01"])
        st = f.round()
        self.assertEqual((st["pick"], st["approve_allowed"]), ({"count": 3, "picks": ["c03", "c01"]}, False))
        with self.assertRaises(api.RoundError):
            f.rounds.approve()  # two of three
        with self.assertRaises(api.RoundError):
            f.rounds.handback()  # no note
        f.ranked.set(["c03", "c01", "c05"])
        n = f.add(0, "words bigger", cue="c01")
        st, made = f.rounds.handback()
        self.assertTrue(made)
        hb = [e for e in f.events() if e["kind"] == "round.handback"][-1]
        self.assertEqual((hb["data"]["open"], hb["data"]["ranked"]), ([n["id"]], ["c03", "c01", "c05"]))
        f.ready("bigger words on c01")
        self.assertTrue(f.round()["approve_allowed"])  # the open note does not hold Approve back
        st = f.rounds.approve()
        self.assertEqual(st["approved"]["picks"][1], {"id": "c01", "rank": 2, "notes": ["words bigger"]})
        with self.assertRaises(api.NoteError):
            f.ranked.set(["c02"], approved=True)
        ev = [e for e in f.events() if e["kind"] == "round.approved"][-1]
        self.assertEqual([p["id"] for p in ev["data"]["picks"]], ["c03", "c01", "c05"])
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["notes", str(self.folder), "wait", "--timeout", "0"])
        self.assertIn("RANK 2 c01  notes: words bigger", out.getvalue())

    def test_a_page_note_hands_back_alone_and_rides_with_an_approval(self):
        f = self.f
        n = f.add(0, "none of these works: the faces are too small", cue=None)  # on the whole page, no item
        self.assertEqual(f.round()["open_notes"], 1)
        st, made = f.rounds.handback()  # a page note alone is enough to hand back
        self.assertTrue(made)
        hb = [e for e in f.events() if e["kind"] == "round.handback"][-1]
        self.assertEqual(hb["data"]["open"], [n["id"]])
        f.ready("new set")
        f.ranked.set(["c01", "c02", "c03"])
        st = f.rounds.approve()
        self.assertEqual(st["approved"]["page_notes"], ["none of these works: the faces are too small"])
        ev = [e for e in f.events() if e["kind"] == "round.approved"][-1]
        self.assertEqual(ev["data"]["page_notes"], ["none of these works: the faces are too small"])
        f.rounds.reopen()
        f.set_status(n["id"], "checked")
        self.assertNotIn("page_notes", f.rounds.approve()["approved"])  # a closed page note is not recorded

    def test_http(self):
        srv, _app = make_server(config.load(self.folder), port=0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"

        def post(path, body, reviewer=True):
            h = {"Content-Type": "application/json", **({"X-CueCut-Reviewer": "page"} if reviewer else {})}
            req = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers=h, method="POST")
            try:
                return 200, json.loads(urllib.request.urlopen(req, timeout=10).read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())
        try:
            c = json.loads(urllib.request.urlopen(base + "/api/config", timeout=10).read())
            self.assertEqual((c["pick"]["count"], c["sizes"], c["items"][3]["group"]), (3, [240, 120], "Title B"))
            self.assertEqual(post("/api/picks", {"picks": ["c02"]}, reviewer=False)[0], 403)
            self.assertEqual(post("/api/picks", {"picks": ["c02", "c04"]}), (200, {"picks": ["c02", "c04"], "count": 3}))
            self.assertEqual(post("/api/picks", {"picks": ["zz"]})[0], 400)
            got = json.loads(urllib.request.urlopen(base + "/api/picks", timeout=10).read())
            self.assertEqual(got["picks"], ["c02", "c04"])
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
