"""The brief: review.json `brief`, background shown beside the work (0.4.8).
Run: python -m unittest discover -s tests"""
import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

import test_core  # noqa: F401 - sets CUECUT_HOME to a scratch folder before cuecut reads it
from cuecut import config
from cuecut.server import make_server


class BriefTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "script"
        self.folder.mkdir()
        (self.folder / "script.md").write_text("# One\n\nFirst line.\n\nSecond line.\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, **doc):
        (self.folder / "review.json").write_text(json.dumps({"cues": "script.md", **doc}), encoding="utf-8")

    def test_absent_is_empty_and_rows_keep_their_order(self):
        self.write()
        self.assertEqual(config.load(self.folder).brief, [])
        rows = [{"label": "Topic", "text": "Why a pendulum stands upside down"}, {"label": "Due", "text": "Fri\n2026-12-11"},
                {"label": "Hooks"}]
        self.write(brief=rows)
        self.assertEqual(config.load(self.folder).brief, [*rows[:2], {"label": "Hooks", "text": ""}])

    def test_bad_shapes_are_refused(self):
        for bad in ({"label": "x"}, [{"text": "no label"}], [{"label": "x", "text": 3}], ["text"]):
            self.write(brief=bad)
            with self.assertRaises(config.ConfigError) as e:
                config.load(self.folder)
            self.assertIn("brief", str(e.exception))

    def test_the_page_gets_it(self):
        self.write(brief=[{"label": "Topic", "text": "pendulum"}])
        srv, _app = make_server(config.load(self.folder), port=0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{srv.server_address[1]}/api/config"
            c = json.loads(urllib.request.urlopen(url, timeout=10).read())
            self.assertEqual(c["brief"], [{"label": "Topic", "text": "pendulum"}])
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
