"""Unit and HTTP tests. Run: python -m unittest discover -s tests"""
import json
import math
import os
import struct
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import wave
from pathlib import Path
from unittest import mock

from cuecut import config, media, rounds
from cuecut.notes import NoteError, NoteStore
from cuecut.rounds import RoundError
from cuecut.server import make_server


def write_wav(p: Path, seconds=2.0, rate=8000, amp=0.5):
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(amp * 32767 * math.sin(2 * math.pi * 220 * i / rate)))
                               for i in range(int(seconds * rate))))


SRT = """1
00:00:00,200 --> 00:00:01,000
Hello there, world.

2
00:00:01,100 --> 00:00:01,900
Second line.
"""


class NotesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = NoteStore(Path(self.tmp.name) / ".review", "t")

    def tearDown(self):
        self.tmp.cleanup()

    def test_lifecycle_and_log(self):
        a = self.store.create(1.5, "too early")
        b = self.store.create(4, "", t2=2, suggest="new words")
        self.assertEqual((a["id"], b["id"]), ("n0001", "n0002"))
        self.assertEqual((b["t"], b["t2"]), (2.0, 4.0))  # a reversed range is put in order
        self.store.update("n0001", status="doing")
        self.store.update("n0001", reply="fixed", status="done")
        self.store.delete("n0002")
        self.assertEqual([n["id"] for n in self.store.list()], ["n0001"])
        self.assertEqual(self.store.counts()["done"], 1)
        kinds = [ln.split()[1] for ln in self.store.log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(kinds, ["NEW", "NEW", "UPD", "UPD", "DEL"])
        self.assertEqual(self.store.create(9, "later")["id"], "n0003")  # the deleted n0002 is not given again

    def test_refusals(self):
        with self.assertRaises(NoteError):
            self.store.create(1, "   ")
        with self.assertRaises(NoteError):
            self.store.create(-1, "x")
        n = self.store.create(1, "x")
        with self.assertRaises(NoteError):
            self.store.update(n["id"], status="finished")
        with self.assertRaises(NoteError):
            self.store.update(n["id"], id="n9")
        with self.assertRaises(KeyError):
            self.store.update("n0042", text="y")

    def test_concurrent_writers(self):
        threads = [threading.Thread(target=self.store.create, args=(i, f"note {i}")) for i in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        ids = [n["id"] for n in self.store.list()]
        self.assertEqual(len(ids), 20)
        self.assertEqual(len(set(ids)), 20)


class RoundTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        write_wav(d / "take.wav", seconds=0.2)
        self.cfg = config.load(d)
        self.store = NoteStore(self.cfg.state_dir, "t")
        self.round = rounds.for_config(self.cfg, self.store)

    def tearDown(self):
        self.tmp.cleanup()

    def kinds(self):
        return [ln.split()[1] for ln in self.store.log.read_text(encoding="utf-8").splitlines()]

    def test_hand_back_work_return_approve(self):
        self.assertEqual(self.round.state()["turn"], "reviewer")
        note = self.store.create(0.1, "too loud")
        with self.assertRaises(RoundError):  # an open note blocks the approval
            self.round.approve()
        state, made = self.round.handback()
        self.assertEqual((made, state["turn"], state["taken"]), (True, "agent", None))
        self.assertFalse(self.round.handback()[1])  # pressing twice changes nothing
        self.assertEqual(self.round.wait(timeout=0)[0], "handback")  # the agent is given it once ...
        self.assertEqual(self.round.wait(timeout=0)[0], "timeout")   # ... and not again
        late = self.store.create(0.15, "one more")
        self.assertEqual(self.round.state()["added"], 1)
        self.assertTrue(self.round.handback()[1])  # a note added since makes a new hand-back
        self.assertEqual(self.round.wait(timeout=0)[0], "handback")
        for n in (note, late):
            self.store.update(n["id"], status="done", reply="fixed")
        state = self.round.ready("v02 rendered")
        self.assertEqual((state["round"], state["turn"], state["message"], state["to_check"]),
                         (2, "reviewer", "v02 rendered", 2))
        state = self.round.approve()
        self.assertEqual((state["turn"], state["approved"]["current"], len(state["approved"]["cut"])),
                         ("approved", True, 12))
        self.assertEqual(self.round.wait(timeout=0)[0], "approved")
        with self.assertRaises(RoundError):
            self.round.handback()
        self.assertEqual([k for k in self.kinds() if k not in ("NEW", "UPD")],
                         ["HANDBACK", "PICKUP", "HANDBACK", "PICKUP", "READY", "APPROVED"])

    def test_approval_names_the_files_and_ends_when_they_change(self):
        state = self.round.approve()
        f = state["approved"]["files"]
        self.assertEqual([x["path"] for x in f], ["take.wav"])
        self.assertEqual(f[0]["sha256"], rounds.sha256_file(self.cfg.media))
        write_wav(self.cfg.media, seconds=0.3)  # a new render
        state = self.round.state()
        self.assertEqual((state["turn"], state["approved"]["current"], state["approve_allowed"]),
                         ("reviewer", False, True))
        self.assertEqual(self.round.approve()["turn"], "approved")
        self.assertEqual(self.round.reopen()["turn"], "reviewer")

    def test_wait_wakes_on_hand_back(self):
        got = []
        th = threading.Thread(target=lambda: got.append(self.round.wait(timeout=10, poll=0.05)[0]))
        th.start()
        self.store.create(0.1, "x")
        self.round.handback()
        th.join(5)
        self.assertEqual(got, ["handback"])
        self.assertIsNotNone(self.round.state()["taken"])


class MediaTest(unittest.TestCase):
    def test_srt_vtt_json(self):
        cues = media.parse_srt_vtt(SRT)
        self.assertEqual([(c["start"], c["end"]) for c in cues], [(0.2, 1.0), (1.1, 1.9)])
        vtt = "WEBVTT\n\nintro\n00:01.000 --> 00:02.500 align:start\n<v Ann>Hi</v>\n"
        self.assertEqual(media.parse_srt_vtt(vtt), [{"id": "intro", "start": 1.0, "end": 2.5, "text": "Hi"}])
        js = media.parse_json_cues({"segments": [{"start": 0, "end": 1, "text": " a "}]})
        self.assertEqual(js[0]["text"], "a")

    def test_wav_peaks(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.wav"
            write_wav(p, seconds=2.0)
            pk = media.peaks(p)
            self.assertAlmostEqual(pk["duration"], 2.0, places=2)
            self.assertEqual(len(pk["peaks"]), 100)
            self.assertTrue(120 < max(pk["peaks"]) < 135)  # amplitude 0.5 -> about 127
            self.assertEqual(pk["clips"], [])


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        write_wav(d / "take.wav")
        (d / "take.srt").write_text(SRT, encoding="utf-8")
        cls.cfg = config.load(d)
        cls.srv, cls.app = make_server(cls.cfg, port=0)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmp.cleanup()

    def req(self, path, method="GET", body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(r) as resp:
                return resp.status, resp.read(), resp.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    def test_config_found_sidecar(self):
        s, b, _ = self.req("/api/config")
        c = json.loads(b)
        self.assertEqual((s, c["mode"], c["cues"]), (200, "audio", "take.srt"))
        self.assertEqual(len(json.loads(self.req("/api/cues")[1])), 2)

    def test_notes_api(self):
        s, b, _ = self.req("/api/notes", "POST", {"t": 0.5, "text": "louder"})
        self.assertEqual(s, 201)
        nid = json.loads(b)["id"]
        s, b, _ = self.req(f"/api/notes/{nid}", "PATCH", {"status": "done", "reply": "ok"})
        self.assertEqual((s, json.loads(b)["status"]), (200, "done"))
        self.assertEqual(self.req("/api/notes", "POST", {"t": "x", "text": "a"})[0], 400)
        self.assertEqual(self.req("/api/notes/n9999", "DELETE")[0], 404)
        self.assertEqual(self.req(f"/api/notes/{nid}", "DELETE")[0], 200)

    def test_files_range_and_containment(self):
        s, b, h = self.req("/files/take.wav", headers={"Range": "bytes=0-9"})
        self.assertEqual((s, len(b)), (206, 10))
        self.assertTrue(h["Content-Range"].startswith("bytes 0-9/"))
        self.assertEqual(self.req("/files/../secret.txt")[0], 404)
        self.assertEqual(self.req("/files/%2e%2e/secret.txt")[0], 404)
        self.req("/api/notes", "POST", {"t": 0.1, "text": "x"})
        self.assertEqual(self.req("/files/.review/notes.json")[0], 404)

    def test_refuses_other_sites(self):
        host = self.base[len("http://"):]
        note = {"t": 1, "text": "from another site"}
        post = lambda headers: self.req("/api/notes", "POST", note, headers)[0]  # noqa: E731
        # another website posting a note: sent as text/plain it needs no preflight, so the server must refuse it
        self.assertEqual(post({"Origin": "https://evil.example", "Content-Type": "text/plain"}), 403)
        self.assertEqual(post({"Origin": "null"}), 403)
        self.assertEqual(post({"Sec-Fetch-Site": "cross-site"}), 403)
        self.assertEqual(self.req("/api/notes/n0001", "DELETE", headers={"Origin": "https://evil.example"})[0], 403)
        self.assertFalse(any(n["text"] == note["text"] for n in self.app.store.list()))
        # the page itself, and a command-line client that sends no Origin
        self.assertEqual(post({"Origin": f"http://{host}"}), 201)
        self.assertEqual(post({}), 201)
        # DNS rebinding: a foreign name that resolves to this machine
        self.assertEqual(self.req("/files/take.srt", headers={"Host": "evil.example:8791"})[0], 403)
        self.assertEqual(self.req("/api/notes", headers={"Host": "evil.example"})[0], 403)
        for ok in ("localhost:8791", "review.localhost", "127.0.0.1:8791", "[::1]:8791", "192.168.1.20:8791"):
            self.assertEqual(self.req("/files/take.srt", headers={"Host": ok})[0], 200, ok)
        with mock.patch.dict(os.environ, {"CUECUT_ALLOW_HOSTS": "desk.example, other.example"}):
            self.assertEqual(self.req("/files/take.srt", headers={"Host": "desk.example"})[0], 200)
            self.assertEqual(post({"Host": "desk.example", "Origin": "https://desk.example"}), 201)

    def test_round_api(self):
        page = {"X-CueCut-Reviewer": "page"}
        act = lambda action, headers=page: self.req("/api/round", "POST", {"action": action}, headers)  # noqa: E731
        for n in self.app.store.list("open,doing"):  # other tests leave notes behind
            self.app.store.update(n["id"], status="checked")
        nid = json.loads(self.req("/api/notes", "POST", {"t": 0.3, "text": "round"})[1])["id"]
        self.assertEqual(act("handback", {})[0], 403)  # not from the page
        self.assertEqual(act("approve")[0], 409)       # a note is open
        s, b, _ = act("handback")
        self.assertEqual((s, json.loads(b)["turn"]), (201, "agent"))
        self.assertEqual(act("handback")[0], 200)
        self.assertEqual(json.loads(self.req("/api/round")[1])["open_notes"], 1)
        self.req(f"/api/notes/{nid}", "PATCH", {"status": "done"})
        s, b, _ = act("approve")
        self.assertEqual((s, json.loads(b)["turn"]), (201, "approved"))
        self.assertEqual(act("reopen")[0], 200)
        self.assertEqual(act("publish")[0], 400)
        self.assertEqual(self.req("/files/.review/round.json")[0], 404)
        self.assertNotEqual(json.loads(self.req("/api/state")[1])["round"], 0)

    def test_page_and_assets(self):
        self.assertEqual(self.req("/")[0], 200)
        self.assertEqual(self.req("/_desk/app.js")[0], 200)
        self.assertEqual(self.req("/_desk/../server.py")[0], 404)


class ConfigTest(unittest.TestCase):
    def test_refuses_outside_and_empty(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(config.ConfigError):
                config.load(d)
            (Path(d) / "review.json").write_text('{"media": "../x.mp4"}', encoding="utf-8")
            with self.assertRaises(config.ConfigError):
                config.load(d)


if __name__ == "__main__":
    unittest.main()
