"""Tests of the integration API: the event feed. Run: python -m unittest discover -s tests"""
import io
import json
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from cuecut import cli, config, events, rounds
from cuecut.notes import NoteStore

from test_core import write_wav


class Folder(unittest.TestCase):
    """A review folder with a short recording, its notes and its round."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        write_wav(self.dir / "take.wav", seconds=0.2)
        self.cfg = config.load(self.dir)
        self.store = NoteStore(self.cfg.state_dir, "t", self.cfg.folder)
        self.round = rounds.for_config(self.cfg, self.store)

    def tearDown(self):
        self.tmp.cleanup()

    def feed(self, since=0):
        return list(events.read(self.cfg.state_dir, since))

    def cli(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(list(argv))
        return code, out.getvalue()


class EventFeedTest(Folder):
    def one_of_each(self):
        n = self.store.create(0.1, "too loud", suggest="quieter")
        self.round.handback()
        self.round.take("wait")
        self.store.update(n["id"], status="done", reply="-3 dB")
        self.round.ready("v02")
        self.round.approve()
        self.round.reopen()
        gone = self.store.create(0.15, "never mind")
        self.store.delete(gone["id"])
        return n

    def test_every_kind_is_written_valid_and_in_order(self):
        n = self.one_of_each()
        feed = self.feed()
        self.assertEqual([e["kind"] for e in feed],
                         ["note.created", "round.handback", "round.pickup", "note.updated", "round.ready",
                          "round.approved", "round.reopened", "note.created", "note.deleted"])
        for e in feed:
            self.assertEqual(events.check(e), [], e)
            self.assertEqual(e["folder"], self.dir.resolve().as_posix())
        self.assertEqual([e["seq"] for e in feed], list(range(1, len(feed) + 1)))
        self.assertEqual(feed[0]["data"]["suggest"], "quieter")
        self.assertEqual(feed[1]["data"], {"open": [n["id"]]})
        self.assertEqual(feed[2]["data"], {"by": "wait"})
        self.assertEqual(feed[3]["data"], {"changed": {"status": "done", "reply": "-3 dB"}})
        self.assertEqual((feed[4]["round"], feed[4]["data"]), (2, {"message": "v02"}))
        self.assertEqual([f["path"] for f in feed[5]["data"]["files"]], ["take.wav"])
        self.assertEqual(feed[7]["round"], 2)  # a note event carries the round it happened in
        # the person's feed got the same changes
        self.assertEqual(len(self.store.log.read_text(encoding="utf-8").splitlines()), len(feed))

    def test_since_and_the_cli(self):
        self.one_of_each()
        self.assertEqual([e["seq"] for e in self.feed(since=7)], [8, 9])
        code, out = self.cli("notes", str(self.dir), "tail", "--json", "--since", "5")
        self.assertEqual(code, 0)
        self.assertEqual([json.loads(ln)["seq"] for ln in out.splitlines()], [6, 7, 8, 9])
        code, out = self.cli("notes", str(self.dir), "start", "n0001")
        self.assertEqual(self.feed(since=9)[0]["kind"], "note.updated")

    def test_seq_survives_a_new_store_and_a_long_feed(self):
        for i in range(300):  # more than the 8 KB the last line is looked for in at first
            self.store.create(0.1, f"note {i} " + "x" * 40)
        other = NoteStore(self.cfg.state_dir, "t", self.cfg.folder)
        other.create(0.1, "from another writer")
        self.assertEqual(events.last_seq(self.cfg.state_dir / events.FILE), 301)

    def test_a_line_being_written_is_not_read(self):
        self.store.create(0.1, "complete")
        with (self.cfg.state_dir / events.FILE).open("a", encoding="utf-8") as f:
            f.write('{"v": 1, "seq": 2, "kin')
        self.assertEqual([e["seq"] for e in self.feed()], [1])

    def test_listeners_run_after_the_lock_is_released(self):
        seen = []

        def listener(ev):
            # the lock is free: a listener may write to the folder itself
            seen.append((ev["kind"], self.store.lockfile.exists()))
            if ev["kind"] == "round.handback":
                self.store.create(0.12, "written by a listener")

        self.store.listeners.append(listener)
        self.store.create(0.1, "x")
        self.round.handback()
        self.assertEqual(seen, [("note.created", False), ("round.handback", False), ("note.created", False)])

    def test_a_failing_listener_does_not_undo_the_change(self):
        self.store.listeners.append(lambda ev: 1 / 0)
        self.store.create(0.1, "kept")
        self.assertEqual(len(self.store.list()), 1)

    def test_concurrent_writers_keep_seq_unique(self):
        def write(k):
            s = NoteStore(self.cfg.state_dir, "t", self.cfg.folder)
            for i in range(10):
                s.create(0.1, f"{k}-{i}")

        threads = [threading.Thread(target=write, args=(k,)) for k in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(e["seq"] for e in self.feed()), list(range(1, 41)))


class ApiTest(Folder):
    CONTRACT = ["API_VERSION", "STATUSES", "ConfigError", "NoteError", "RoundError", "Folder", "open_folder",
                "lan_token"]
    FOLDER_METHODS = ["path", "title", "state_dir", "notes", "note", "add", "start", "reply", "set_status", "round",
                      "ready", "wait", "events", "last_seq", "serve"]

    def test_the_contract_names_exist(self):
        from cuecut import api
        self.assertEqual(api.API_VERSION, 1)
        for name in self.CONTRACT:
            self.assertTrue(hasattr(api, name), name)
        for name in self.FOLDER_METHODS:
            self.assertTrue(hasattr(api.Folder, name), name)

    def test_an_agent_round_through_the_api(self):
        from cuecut import api
        self.store.create(0.1, "too loud")
        self.round.handback()
        f = api.open_folder(self.dir)
        self.assertEqual(f.path, self.dir.resolve())
        self.assertEqual(f.round()["turn"], "agent")
        n = f.notes("open")[0]
        f.start(n["id"])  # starting on a note picks the hand-back up
        self.assertIsNotNone(f.round()["taken"])
        self.assertEqual(f.reply(n["id"], "-3 dB", done=True)["status"], "done")
        self.assertEqual(f.ready("v02")["turn"], "reviewer")
        kinds = [e["kind"] for e in f.events(since=2)]
        self.assertEqual(kinds, ["round.pickup", "note.updated", "note.updated", "round.ready"])
        self.assertEqual(f.last_seq(), 6)
        with self.assertRaises(KeyError):
            f.start("n9999")
        self.assertEqual(f.wait(timeout=0)[0], "timeout")

    def test_the_page_server_writes_through_a_given_folder(self):
        from cuecut import api
        from cuecut.server import make_server
        f = api.open_folder(self.dir)
        srv, app = make_server(f.config, port=0, folder=f)
        try:
            self.assertIs(app.store, f.store)
            self.assertIs(app.rounds, f.rounds)
        finally:
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
