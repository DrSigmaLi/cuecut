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

# the tests never read or write the user's own CueCut home (its config.json may hold hooks)
os.environ["CUECUT_HOME"] = tempfile.mkdtemp(prefix="cuecut-test-home-")

from cuecut import config, media, rounds  # noqa: E402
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

    def test_hold_shows_the_cut_until_ready_offers_it(self):
        state = self.round.hold("music missing")
        self.assertEqual((state["round"], state["turn"], state["message"], state["approve_allowed"]),
                         (1, "wip", "music missing", False))
        self.assertEqual(self.round.hold("music missing")["turn"], "wip")  # the same hold again writes nothing
        with self.assertRaises(RoundError):  # nothing to approve before the offer, even with no note open
            self.round.approve()
        self.store.create(0.1, "seen early")  # notes on a cut in progress go back as usual
        state, made = self.round.handback()
        self.assertEqual((made, state["turn"]), (True, "agent"))
        self.assertEqual(self.round.wait(timeout=0)[0], "handback")
        for n in self.store.list("open,doing"):
            self.store.update(n["id"], status="done", reply="fixed")
        state = self.round.hold("v02, music still missing")  # handled, but still not offered
        self.assertEqual((state["round"], state["turn"], state["approve_allowed"]), (1, "wip", False))
        state = self.round.ready("offered")  # the offer: the reviewer's move; the round stays
        self.assertEqual((state["round"], state["turn"], state["message"], state["approve_allowed"]),
                         (1, "reviewer", "offered", True))
        self.round.approve()
        with self.assertRaises(RoundError):  # an approved cut is not put on hold
            self.round.hold("again")
        self.assertEqual([k for k in self.kinds() if k not in ("NEW", "UPD")],
                         ["HOLD", "HANDBACK", "PICKUP", "HOLD", "READY", "APPROVED"])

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


class RootTest(unittest.TestCase):
    """A review folder inside a project: review.json names a parent as root."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Path(self.tmp.name).resolve()
        (self.project / "audio").mkdir()
        write_wav(self.project / "audio" / "take.wav")
        (self.project / "audio" / "take.srt").write_text(SRT, encoding="utf-8")
        for name in ("en", "de"):
            d = self.project / "review" / name
            d.mkdir(parents=True)
            (d / "review.json").write_text('{"root": "../..", "media": "audio/take.wav"}', encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_paths_resolve_in_root_and_state_stays_in_the_folder(self):
        cfg = config.load(self.project / "review" / "en")
        self.assertEqual(cfg.root, self.project)
        self.assertEqual(cfg.media, self.project / "audio" / "take.wav")
        self.assertEqual(cfg.cues, self.project / "audio" / "take.srt")  # the sidecar beside the media
        self.assertEqual(cfg.rel(cfg.media), "audio/take.wav")
        self.assertEqual(cfg.state_dir, self.project / "review" / "en" / ".review")

    def test_two_review_folders_keep_their_own_notes_and_rounds(self):
        en, de = (config.load(self.project / "review" / n) for n in ("en", "de"))
        NoteStore(en.state_dir, en.title).create(0.5, "only in en")
        self.assertEqual(len(NoteStore(en.state_dir, en.title).list()), 1)
        self.assertEqual(len(NoteStore(de.state_dir, de.title).list()), 0)
        r = rounds.for_config(en)
        r.handback()
        self.assertEqual(r.state()["turn"], "agent")
        self.assertEqual(rounds.for_config(de).state()["turn"], "reviewer")

    def test_serves_root_but_no_state_folder_and_no_review_json(self):
        en = config.load(self.project / "review" / "en")
        de = config.load(self.project / "review" / "de")
        NoteStore(de.state_dir, de.title).create(0.5, "private to de")
        srv, _ = make_server(en, port=0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"

        def status(path):
            try:
                with urllib.request.urlopen(base + path) as resp:
                    return resp.status
            except urllib.error.HTTPError as e:
                return e.code
        try:
            self.assertEqual(status("/files/audio/take.wav"), 200)
            self.assertEqual(status("/files/review/de/.review/notes.json"), 404)  # another review's state folder
            self.assertEqual(status("/files/review/de/review.json"), 404)
            self.assertEqual(status("/files/review/en/review.json"), 404)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_audio_offset_shifts_the_waveform(self):
        d = self.project / "review" / "en"
        (d / "review.json").write_text('{"root": "../..", "media": "audio/take.wav", "audio_offset": 3.2}',
                                       encoding="utf-8")
        srv, app = make_server(config.load(d), port=0)
        srv.server_close()
        self.assertEqual(app.peaks_payload()["offset"], 3.2)
        srv, plain = make_server(config.load(self.project / "review" / "de"), port=0)
        srv.server_close()
        self.assertNotIn("offset", plain.peaks_payload())

    def test_root_must_be_a_parent(self):
        other = self.project / "elsewhere"
        other.mkdir()
        d = self.project / "review" / "en"
        (d / "review.json").write_text('{"root": "../../elsewhere", "media": "x.wav"}', encoding="utf-8")
        with self.assertRaises(config.ConfigError):
            config.load(d)
        (d / "review.json").write_text('{"root": "../..", "media": "../outside.wav"}', encoding="utf-8")
        with self.assertRaises(config.ConfigError):
            config.load(d)


class TextModeTest(unittest.TestCase):
    """A script with no recording: cues only."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name).resolve()
        (self.d / "script.md").write_text(
            "# Episode 13\n\n## Opening\n\nWhy do we sneeze in bright light?\n- It runs in families.\n\n"
            "## Middle\n\nOne more line here.\n", encoding="utf-8")
        (self.d / "review.json").write_text('{"cues": "script.md"}', encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_markdown_lines_become_cues_with_sections_and_estimated_times(self):
        cues = media.load_cues(self.d / "script.md")
        self.assertEqual([c["text"] for c in cues],
                         ["Why do we sneeze in bright light?", "It runs in families.", "One more line here."])
        self.assertEqual([c.get("section") for c in cues], ["Opening", "Opening", "Middle"])
        self.assertTrue(all(c["approx"] and c["end"] - c["start"] >= 1.0 for c in cues))
        self.assertAlmostEqual(cues[1]["start"], cues[0]["end"] + 0.3, places=3)
        self.assertGreater(cues[0]["end"] - cues[0]["start"], cues[1]["end"] - cues[1]["start"])  # a longer line lasts longer

    def test_json_cues_without_times_are_estimated_and_timed_ones_are_kept(self):
        (self.d / "a.json").write_text(json.dumps([{"id": "L3", "text": "一个平时好好的人，为什么会被提醒。", "section": "开场"},
                                                    {"id": "L5", "text": "别吃蚕豆。"}], ensure_ascii=False), encoding="utf-8")
        a = media.load_cues(self.d / "a.json")
        self.assertEqual([(c["id"], c.get("section")) for c in a], [("L3", "开场"), ("L5", None)])
        self.assertAlmostEqual(a[0]["end"], round(15 / 4.5, 3))  # 15 Han characters at the Chinese pace
        (self.d / "b.json").write_text('[{"start": 2, "end": 3.5, "text": "timed"}]', encoding="utf-8")
        b = media.load_cues(self.d / "b.json")
        self.assertEqual((b[0]["start"], b[0]["end"], b[0].get("approx")), (2.0, 3.5, None))

    def test_the_interface_language_comes_from_ui_lang_else_lang(self):
        def ui(doc):
            (self.d / "review.json").write_text(json.dumps({"cues": "script.md", **doc}), encoding="utf-8")
            srv, app = make_server(config.load(self.d), port=0)
            srv.server_close()
            return app.config_payload()["uiLang"]
        self.assertEqual(ui({}), None)  # the page's own default (English) until the viewer picks one
        self.assertEqual(ui({"lang": "zh"}), "zh")
        self.assertEqual(ui({"lang": "en", "ui_lang": "zh"}), "zh")
        self.assertEqual(ui({"lang": "de"}), None)
        with self.assertRaises(config.ConfigError):
            ui({"ui_lang": "fr"})

    def test_a_folder_with_cues_and_no_media_is_text_mode(self):
        cfg = config.load(self.d)
        self.assertIsNone(cfg.media)
        srv, app = make_server(cfg, port=0)
        srv.server_close()
        self.assertEqual(app.mode(), "text")
        self.assertEqual(app.config_payload()["media"], None)
        self.assertEqual(len(app.cues_payload()), 3)
        r = rounds.for_config(cfg)
        self.assertTrue(r.state()["approve_allowed"])  # the script itself is what an approval names
        self.assertEqual([f["path"] for f in r.approve()["approved"]["files"]], ["script.md"])


class ConfigTest(unittest.TestCase):
    def test_refuses_outside_and_empty(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(config.ConfigError):
                config.load(d)
            (Path(d) / "review.json").write_text('{"media": "../x.mp4"}', encoding="utf-8")
            with self.assertRaises(config.ConfigError):
                config.load(d)


class RemotionDepsTest(unittest.TestCase):
    """The watch set is what the bundle imported (esbuild's metafile), not the entry's folder."""

    def setUp(self):
        from cuecut import remotion
        self.remotion = remotion
        self.tmp = Path(tempfile.mkdtemp(prefix="cuecut-deps-"))
        (self.tmp / "review").mkdir()
        (self.tmp / "lib").mkdir()
        (self.tmp / "review" / "node_modules" / "react").mkdir(parents=True)
        self.entry = self.tmp / "review" / "Review.tsx"
        self.chart = self.tmp / "lib" / "Chart.tsx"
        self.props = self.tmp / "review" / "props.json"
        for p in (self.entry, self.chart, self.props, self.tmp / "review" / "node_modules" / "react" / "index.js"):
            p.write_text("x", encoding="utf-8")
            os.utime(p, ns=(10**18, 10**18))
        self.rem = config.Remotion(entry=self.entry, props=self.props, node_modules=None)
        self.out = self.tmp / "review" / ".review" / "bundle"
        self.out.mkdir(parents=True)
        (self.out / "meta.json").write_text(json.dumps({"inputs": {
            "<stdin>": {}, "remotion_adapter.tsx": {}, "Review.tsx": {}, "../lib/Chart.tsx": {}, "props.json": {},
            "node_modules/react/index.js": {}}}), encoding="utf-8")

    def touch(self, p: Path, ns: int):
        os.utime(p, ns=(ns, ns))

    def test_deps_resolve_outside_the_entry_folder_and_skip_node_modules(self):
        deps = self.remotion.write_deps(self.out, self.entry.parent)
        self.assertEqual(sorted(deps), sorted(os.path.normpath(str(p)) for p in (self.entry, self.chart, self.props)))
        self.assertEqual(self.remotion.read_deps(self.out), deps)

    def test_an_edit_outside_the_entry_folder_changes_the_stamp(self):
        self.remotion.write_deps(self.out, self.entry.parent)
        before = self.remotion.source_stamp(self.rem, self.out)
        self.touch(self.chart, 2 * 10**18)
        self.assertNotEqual(self.remotion.source_stamp(self.rem, self.out), before)
        self.assertEqual(self.remotion.newest_source(self.rem, self.out)[1], os.path.normpath(str(self.chart)))

    def test_props_never_count(self):
        self.remotion.write_deps(self.out, self.entry.parent)
        before = self.remotion.source_stamp(self.rem, self.out)
        self.touch(self.props, 2 * 10**18)
        self.assertEqual(self.remotion.source_stamp(self.rem, self.out), before)

    def test_a_deleted_dependency_is_a_change(self):
        self.remotion.write_deps(self.out, self.entry.parent)
        before = self.remotion.source_stamp(self.rem, self.out)
        self.chart.unlink()
        self.assertNotEqual(self.remotion.source_stamp(self.rem, self.out), before)

    def test_without_a_deps_list_the_entry_folder_is_walked(self):
        self.touch(self.chart, 2 * 10**18)  # outside the entry folder: invisible to the fallback
        newest, which = self.remotion.newest_source(self.rem, self.out)
        self.assertEqual(os.path.realpath(which), os.path.realpath(self.entry))
        self.assertEqual(newest, 10**18)

    def test_the_page_is_told_when_the_bundle_is_older_than_a_source(self):
        from cuecut.server import App
        self.remotion.write_deps(self.out, self.entry.parent)
        cfg = mock.Mock(remotion=self.rem, folder=self.tmp / "review", state_dir=self.out.parent, choices=None)
        app = App(cfg, folder=mock.Mock())
        app.built_at = 15 * 10**17
        app.source = self.remotion.newest_source(self.rem, self.out)
        self.assertIsNone(app.stale_payload())
        self.touch(self.chart, 2 * 10**18)
        app.source = self.remotion.newest_source(self.rem, self.out)
        stale = app.stale_payload()
        self.assertEqual(stale["file"], "../lib/Chart.tsx")
        self.assertEqual((stale["source"], stale["built"]), (2 * 10**12, 15 * 10**11))


if __name__ == "__main__":
    unittest.main()
