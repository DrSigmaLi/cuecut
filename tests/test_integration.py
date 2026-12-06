"""Tests of the integration API: the event feed. Run: python -m unittest discover -s tests"""
import io
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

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
                "lan_token", "submit", "GateRefused"]
    FOLDER_METHODS = ["path", "title", "state_dir", "notes", "note", "add", "start", "reply", "set_status", "round",
                      "ready", "wait", "events", "last_seq", "serve", "activity"]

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

    def test_activity_counts_only_the_reviewers_steps_since_the_last_ready(self):
        from cuecut import api
        f = api.open_folder(self.dir)
        self.assertEqual(f.activity(), {"turn": "reviewer", "kind": None, "at": None, "notes": 0, "picks": 0})
        n = f.add(0.1, "too loud")
        a = f.activity()
        self.assertEqual((a["kind"], a["notes"]), ("marked", 1))  # a note, the turn still the reviewer's
        self.round.handback()
        self.assertEqual(f.activity()["kind"], "handed_back")
        f.start(n["id"])
        f.reply(n["id"], "-3 dB", done=True)  # the agent's changes are not the reviewer's
        f.ready("v02")
        self.assertEqual(f.activity()["kind"], None)  # a ready starts the count again
        f.set_status(n["id"], "checked")  # the reviewer checking the reply is a step of theirs
        a = f.activity()
        self.assertEqual((a["kind"], a["notes"]), ("marked", 1))
        self.assertIsNotNone(a["at"])

    def test_by_reviewer_tells_the_agents_note_changes_apart(self):
        ev = lambda kind, **changed: {"kind": kind, "data": {"changed": changed}}  # noqa: E731
        self.assertFalse(events.by_reviewer(ev("note.updated", reply="done", status="done")))
        self.assertFalse(events.by_reviewer(ev("note.updated", status="doing")))
        self.assertTrue(events.by_reviewer(ev("note.updated", status="checked")))
        self.assertTrue(events.by_reviewer(ev("note.updated", text="louder")))
        self.assertTrue(events.by_reviewer({"kind": "round.approved", "data": {}}))
        self.assertFalse(events.by_reviewer({"kind": "round.ready", "data": {}}))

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


RECORDER = """import json, os, sys, time
time.sleep(float(sys.argv[2]) if len(sys.argv) > 2 else 0)
ev = json.loads(sys.stdin.read())
with open(sys.argv[1], "a", encoding="utf-8") as f:
    f.write(json.dumps({"kind": ev["kind"], "seq": ev["seq"], "env": os.environ.get("CUECUT_EVENT_KIND"),
                        "args": sys.argv[3:], "cwd": os.getcwd()}) + "\\n")
"""


def join_hooks(timeout=20):
    for t in threading.enumerate():
        if t.name.startswith("cuecut-hook-"):
            t.join(timeout)


class HookBase(Folder):
    def setUp(self):
        super().setUp()
        self.home = Path(self.tmp.name) / "_home"
        self.home.mkdir()
        self.env = mock.patch.dict(os.environ, {"CUECUT_HOME": str(self.home)})
        self.env.start()
        self.recorder = self.home / "recorder.py"
        self.recorder.write_text(RECORDER, encoding="utf-8")
        self.out = self.home / "got.jsonl"

    def tearDown(self):
        join_hooks()
        self.env.stop()
        super().tearDown()

    def hook(self, on, *extra, delay=0, timeout=None):
        e = {"on": on, "run": [sys.executable, str(self.recorder), str(self.out), str(delay), *extra]}
        if timeout:
            e["timeout"] = timeout
        return e

    def write_home(self, **doc):
        (self.home / "config.json").write_text(json.dumps(doc), encoding="utf-8")

    def write_review(self, **doc):
        (self.dir / "review.json").write_text(json.dumps({"media": "take.wav", **doc}), encoding="utf-8")

    def got(self):
        join_hooks()
        if not self.out.exists():
            return []
        return [json.loads(ln) for ln in self.out.read_text(encoding="utf-8").splitlines()]

class HookTest(HookBase):
    def test_a_home_hook_runs_with_the_event(self):
        from cuecut import api
        self.write_home(hooks=[self.hook(["round.handback"], "{kind}", "r{round}", "{folder}")])
        f = api.open_folder(self.dir)
        f.add(0.1, "too loud")
        self.assertEqual(self.got(), [])  # note.created is not one of the kinds asked for
        f.rounds.handback()
        [g] = self.got()
        self.assertEqual((g["kind"], g["env"], g["seq"]), ("round.handback", "round.handback", 2))
        self.assertEqual(g["args"][:2], ["round.handback", "r1"])
        self.assertEqual(Path(g["args"][2]), self.dir.resolve())
        self.assertEqual(Path(g["cwd"]).resolve(), self.dir.resolve())
        self.assertIn("hook home round.handback seq=2 exit=0", (self.cfg.state_dir / "hooks.log").read_text("utf-8"))

    def test_folder_hooks_run_only_when_trusted(self):
        from cuecut import api, hooks
        self.write_review(hooks=[self.hook(["*"])])
        cfg = config.load(self.dir)
        self.assertTrue(hooks.untrusted(cfg))
        api.open_folder(self.dir).add(0.1, "a")
        self.assertEqual(self.got(), [])
        code, out = self.cli("trust", str(self.dir))
        self.assertEqual(code, 0)
        self.assertIn("trusted", out)
        api.open_folder(self.dir).add(0.1, "b")
        self.assertEqual([g["kind"] for g in self.got()], ["note.created"])
        # a changed hook is not trusted any more
        self.write_review(hooks=[self.hook(["*"], "changed")])
        self.assertTrue(hooks.untrusted(config.load(self.dir)))
        api.open_folder(self.dir).add(0.1, "c")
        self.assertEqual(len(self.got()), 1)
        self.cli("trust", str(self.dir))
        self.assertEqual(self.cli("trust", str(self.dir), "--revoke")[1].strip(), "trust withdrawn")
        self.assertTrue(hooks.untrusted(config.load(self.dir)))

    def test_a_failing_or_slow_hook_changes_nothing(self):
        from cuecut import api
        self.write_home(hooks=[{"on": ["*"], "run": [sys.executable, "-c", "import sys; sys.exit(5)"]},
                               self.hook(["*"], delay=5, timeout=0.5),
                               {"on": ["*"], "run": ["no-such-program-cuecut-test"]}])
        f = api.open_folder(self.dir)
        f.add(0.1, "kept")
        join_hooks()
        self.assertEqual(len(f.notes()), 1)
        log = (self.cfg.state_dir / "hooks.log").read_text("utf-8")
        self.assertIn("exit=5", log)
        self.assertIn("killed after 0.5 s", log)
        self.assertIn("could not start", log)

    def test_the_command_line_waits_for_its_hooks(self):
        self.write_home(hooks=[self.hook(["round.ready"], delay=0.5)])
        env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
        p = subprocess.run([sys.executable, "-m", "cuecut", "notes", str(self.dir), "ready", "v2"], env=env,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(self.out.exists())  # written by the hook before the process ended
        self.assertEqual(json.loads(self.out.read_text("utf-8"))["kind"], "round.ready")

    def test_bad_entries_are_refused(self):
        for bad in ([{"on": ["*"], "run": "echo hi"}], [{"on": [], "run": ["x"]}], [{"on": ["*"], "run": ["x"], "x": 1}],
                    {"on": ["*"]}, [{"on": ["*"], "run": ["x"], "timeout": -1}]):
            self.write_review(hooks=bad)
            with self.assertRaises(config.ConfigError):
                config.load(self.dir)
        self.write_review(gates=[{"name": "g", "before": ["publish"], "run": ["x"]}])
        with self.assertRaises(config.ConfigError):
            config.load(self.dir)

    def test_the_page_says_when_a_folder_is_not_trusted(self):
        from cuecut.server import make_server
        self.write_review(hooks=[self.hook(["*"])])
        srv, app = make_server(config.load(self.dir), port=0)
        try:
            self.assertTrue(app.config_payload()["untrusted"])
        finally:
            srv.server_close()
        self.cli("trust", str(self.dir))
        srv, app = make_server(config.load(self.dir), port=0)
        try:
            self.assertFalse(app.config_payload()["untrusted"])
        finally:
            srv.server_close()


GATE = """import json, sys
p = json.loads(sys.stdin.read())
print("checked", p["step"], p["message"], sys.argv[2])
sys.exit(int(sys.argv[1]))
"""


class GateTest(HookBase):
    def gate(self, before, code, name="check"):
        script = self.home / "gate.py"
        script.write_text(GATE, encoding="utf-8")
        return {"name": name, "before": before, "run": [sys.executable, str(script), str(code), "{step}"]}

    def test_a_refusing_gate_stops_ready_and_records_why(self):
        from cuecut import api
        self.write_home(gates=[self.gate(["ready"], 0, "first"), self.gate(["ready"], 3, "layout")])
        f = api.open_folder(self.dir)
        f.add(0.1, "x")
        f.rounds.handback()
        with self.assertRaises(api.GateRefused) as cm:
            f.ready("v2")
        self.assertEqual((cm.exception.gate, cm.exception.exit_code), ("layout", 3))
        self.assertIn("checked ready v2 ready", cm.exception.output)
        self.assertEqual(f.round()["turn"], "agent")  # nothing changed
        ev = list(f.events())[-1]
        self.assertEqual((ev["kind"], ev["data"]["gate"], ev["data"]["before"], ev["data"]["exit"]),
                         ("gate.failed", "layout", "ready", 3))
        self.assertEqual(events.check(ev), [])
        code, out = self.cli("notes", str(self.dir), "round")
        self.assertEqual(code, 0)
        # the command line: exit 4
        err = io.StringIO()
        from contextlib import redirect_stderr
        with redirect_stderr(err):
            self.assertEqual(self.cli("notes", str(self.dir), "ready", "v2")[0], cli.EXIT_GATE)
        self.assertIn("gate 'layout' refused ready (exit 3)", err.getvalue())

    def test_passing_gates_let_the_step_through(self):
        from cuecut import api
        self.write_home(gates=[self.gate(["ready", "approve"], 0)])
        f = api.open_folder(self.dir)
        self.assertEqual(f.ready("v2")["turn"], "reviewer")
        self.assertEqual(f.rounds.approve()["turn"], "approved")
        log = (self.cfg.state_dir / "hooks.log").read_text("utf-8")
        self.assertIn("gate home 'check' before ready exit=0", log)
        self.assertIn("gate home 'check' before approve exit=0", log)

    def test_an_approval_refused_by_a_gate_over_http(self):
        from cuecut.server import make_server
        self.write_review(gates=[self.gate(["approve"], 1, "loudness")])
        self.cli("trust", str(self.dir))
        srv, app = make_server(config.load(self.dir), port=0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/round", method="POST",
                                         data=json.dumps({"action": "approve"}).encode(),
                                         headers={"Content-Type": "application/json", "X-CueCut-Reviewer": "page"})
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(req, timeout=30)
            body = json.loads(cm.exception.read())
            self.assertEqual((cm.exception.code, body["gate"], body["exit"]), (409, "loudness", 1))
            self.assertIn("checked approve", body["output"])
            self.assertEqual(app.rounds.state()["turn"], "reviewer")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_untrusted_folder_gates_do_not_run(self):
        from cuecut import api
        self.write_review(gates=[self.gate(["ready"], 1)])
        self.assertEqual(api.open_folder(self.dir).ready()["turn"], "reviewer")


class HubTest(HookBase):
    def listing(self):
        from cuecut import hub
        return {r["key"]: r for r in hub.Hub((8701, 8702), False, 0).listing()}

    def test_meta_is_kept_merged_and_removed(self):
        from cuecut import api
        key = api.submit(self.dir, meta={"owner": "ana", "lang": "de"})
        self.assertEqual(self.listing()[key]["meta"], {"owner": "ana", "lang": "de"})
        code, _ = self.cli("submit", str(self.dir), "--meta", "lang=", "--meta", "step=2")
        self.assertEqual(code, 0)
        self.assertEqual(self.listing()[key]["meta"], {"owner": "ana", "step": "2"})
        err = io.StringIO()
        from contextlib import redirect_stderr
        with redirect_stderr(err):
            self.assertEqual(self.cli("submit", str(self.dir), "--meta", "nokey")[0], 2)

    def test_installed_columns_are_added_and_a_failing_one_shows_a_dash(self):
        from cuecut import api, hub
        key = api.submit(self.dir, meta={"owner": "ana"})

        def owner(row):
            return {"label": "Owner", "value": row["meta"]["owner"].upper()}

        def broken(row):
            raise RuntimeError("boom")

        from contextlib import redirect_stderr
        with mock.patch.object(hub, "_columns", [("owner", owner), ("broken", broken), ("none", lambda r: None)]), \
                redirect_stderr(io.StringIO()):
            cols = self.listing()[key]["columns"]
        self.assertEqual(cols, [{"name": "owner", "label": "Owner", "value": "ANA"},
                                {"name": "broken", "label": "broken", "value": "-"}])


class HubTaskTest(HookBase):
    """The hub page's Tasks tab reads `needs_you`, the round's turn and `done`; All filters by `kind`."""

    def row(self):
        from cuecut import api, hub
        key = api.submit(self.dir, ready=True)
        return key, {r["key"]: r for r in hub.Hub((8701, 8702), False, 0).listing()}[key]

    def test_kind_and_the_three_buckets(self):
        key, r = self.row()
        self.assertEqual(r["kind"], "audio")  # take.wav
        self.assertTrue(r["needs_you"])
        self.assertFalse(r["done"])
        self.store.create(0.1, "too loud")
        self.round.handback()
        _, r = self.row()
        self.assertEqual((r["needs_you"], r["round"]["turn"], r["done"]), (False, "agent", False))
        self.round.ready("fixed")
        self.store.update(self.store.list()[0]["id"], status="checked")
        self.round.approve()
        _, r = self.row()
        self.assertTrue(r["done"])
        write_wav(self.dir / "take.wav", seconds=0.3)  # the cut changed after the approval: no longer done
        _, r = self.row()
        self.assertFalse(r["done"])

    def test_stop_without_a_server(self):
        from cuecut import hub
        key, _ = self.row()
        self.assertEqual(hub.Hub((8701, 8702), False, 0).stop(key), {"state": "stopped"})
        with self.assertRaises(KeyError):
            hub.Hub((8701, 8702), False, 0).stop("no-such-key")


class ExampleTest(HookBase):
    def test_the_example_agent_answers_a_round_and_stops_on_approval(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "agent_loop", Path(__file__).resolve().parents[1] / "examples" / "agent_loop.py")
        agent = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(agent)
        result = []
        with redirect_stdout(io.StringIO()):
            th = threading.Thread(target=lambda: result.append(agent.main(str(self.dir))))
            th.start()
            self.store.create(0.1, "too loud")
            self.round.handback()
            for _ in range(200):
                if self.round.state()["turn"] == "reviewer" and self.round.state()["round"] == 2:
                    break
                th.join(0.05)
            self.assertEqual(self.store.list()[0]["status"], "done")
            self.round.approve()
            th.join(10)
        self.assertEqual(result, [0])

    def test_the_example_hook_logs_an_event(self):
        out = self.home / "events.txt"
        script = Path(__file__).resolve().parents[1] / "examples" / "hook_log.py"
        self.write_home(hooks=[{"on": ["*"], "run": [sys.executable, str(script), str(out)]}])
        from cuecut import api
        api.open_folder(self.dir).add(0.1, "x")
        join_hooks()
        self.assertIn("note.created  round 1", out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
