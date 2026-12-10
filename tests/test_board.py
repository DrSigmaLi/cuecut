"""Board mode: a review.json with `items` reviews pictures; notes sit on items; the approval records every picture.
Run: python -m unittest discover -s tests"""
import io
import json
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path

import test_core  # noqa: F401 - sets CUECUT_HOME to a scratch folder before cuecut reads it
from cuecut import api, cli, config, hub
from cuecut.server import make_server, mode_of

DEMO = Path(__file__).resolve().parents[1] / "examples" / "make_board_demo.py"


class BoardFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.folder = self.root / "board"
        subprocess.run([sys.executable, str(DEMO), str(self.folder)], check=True, capture_output=True)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, doc):
        (self.folder / "review.json").write_text(json.dumps(doc), encoding="utf-8")

    def test_config_and_mode(self):
        cfg = config.load(self.folder)
        self.assertEqual(mode_of(cfg), "board")
        self.assertEqual([it["id"] for it in cfg.items], ["f01", "f02", "f03", "f04"])
        self.assertEqual(len(cfg.items[0]["images"]), 2)
        self.assertIn(cfg.items[3]["images"][1], cfg.watched)

    def test_bad_items_are_refused(self):
        for bad, why in [([], "non-empty"), ([{"id": "a", "images": ["x.png"]}, {"id": "a", "images": ["y.png"]}], "twice"),
                         ([{"id": "a", "images": []}], "images"), ([{"id": "a", "images": ["../../x.png"]}], "inside"),
                         ([{"images": ["x.png"]}], "id")]:
            self.write({"items": bad})
            with self.assertRaises(config.ConfigError, msg=why) as e:
                config.load(self.folder)
            self.assertIn(why, str(e.exception))

    def test_a_missing_picture_is_a_gap_not_an_error(self):
        self.write({"items": [{"id": "a", "images": ["frames/gone.png"]}]})
        self.assertEqual(mode_of(config.load(self.folder)), "board")

    def test_round_approval_records_every_picture(self):
        f = api.open_folder(self.folder)
        n = f.add(1, "redo the title", cue="f02")
        self.assertEqual(n["cue"], "f02")
        f.reply(n["id"], "done", done=True)
        f.set_status(n["id"], "checked")
        state = f.rounds.approve()
        paths = [x["path"] for x in state["approved"]["files"]]
        self.assertEqual(len(paths), 8)
        self.assertIn("frames/f04_strip.png", paths)
        (self.folder / "frames" / "f03.png").write_bytes(b"changed")
        self.assertFalse(f.round()["approved"]["current"])  # a picture changed: the approval no longer counts

    def test_cli_names_the_item(self):
        f = api.open_folder(self.folder)
        f.add(2, "arrow", cue="f03")
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["notes", str(self.folder), "list"])
        self.assertIn("item f03", out.getvalue())

    def test_cli_prints_a_tag(self):
        f = api.open_folder(self.folder)
        f.add(1, "Too simple", cue="f02", category="simple")
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["notes", str(self.folder), "list"])
        self.assertIn("[open] #simple  Too simple", out.getvalue())

    def test_tags(self):
        self.assertIsNone(config.load(self.folder).tags)  # absent: the page offers its own set
        doc = json.loads((self.folder / "review.json").read_text(encoding="utf-8"))
        self.write({**doc, "tags": [{"key": "redo", "label": " Redo "}, {"key": "too-flat", "label": "Too flat"}]})
        self.assertEqual(config.load(self.folder).tags,
                         [{"key": "redo", "label": "Redo"}, {"key": "too-flat", "label": "Too flat"}])
        self.write({**doc, "tags": []})
        self.assertEqual(config.load(self.folder).tags, [])
        for bad, why in [({"key": "redo"}, "tags[0]"), ([{"key": "Redo", "label": "x"}], "tags[0]"),
                         ([{"key": "a", "label": ""}], "tags[0]"),
                         ([{"key": "a", "label": "x"}, {"key": "a", "label": "y"}], "twice")]:
            self.write({**doc, "tags": bad})
            with self.assertRaises(config.ConfigError, msg=why) as e:
                config.load(self.folder)
            self.assertIn(why if why == "twice" else "tags", str(e.exception))

    def test_the_page_and_its_config(self):
        srv, _app = make_server(config.load(self.folder), port=0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            html = urllib.request.urlopen(base + "/", timeout=10).read().decode()
            self.assertIn("board.js", html)
            c = json.loads(urllib.request.urlopen(base + "/api/config", timeout=10).read())
            self.assertEqual((c["mode"], c["items"][1]["id"], len(c["items"][1]["images"])), ("board", "f02", 2))
            self.assertIn("tags", c)
            self.assertIsNone(c["tags"])
            img = urllib.request.urlopen(base + c["items"][0]["images"][0], timeout=10)
            self.assertEqual(img.headers["Content-Type"], "image/png")
            self.assertEqual(urllib.request.urlopen(base + "/_desk/board.js", timeout=10).status, 200)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_hub_row(self):
        api.submit(self.folder, ready=True)
        row = next(r for r in hub.Hub((8701, 8702), False, 0).listing() if r["folder"] == "board")
        self.assertEqual((row["kind"], row["media"]), ("board", "board"))


if __name__ == "__main__":
    unittest.main()
