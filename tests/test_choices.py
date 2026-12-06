"""Tests of choices: the agent's offer of candidates, the reviewer's picks, and how they meet the round and the page.
Run: python -m unittest discover -s tests"""
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import test_core  # noqa: F401 - sets CUECUT_HOME to a scratch folder before cuecut reads it
from cuecut import api, choices, events, hooks
from cuecut.server import make_server
from test_core import write_wav

OFFER = {"slots": [
    {"id": "A1", "t": 0.05, "t2": 0.1, "label": "opening", "need": "a wide shot", "placeholder": True,
     "candidates": [{"id": "c1", "title": "first", "kind": "image", "thumb": "cand/a.svg", "preview": "cand/a.svg"},
                    {"id": "c2", "title": "second", "kind": "video", "preview": "https://example.org/b.mp4",
                     "recommended": True}]},
    {"id": "B2", "t": 0.15, "label": "settled one", "settled": "x", "candidates": [{"id": "x", "title": "in use"}]},
    {"id": "C3", "t": 0.12, "label": "nothing found", "why": "searched three libraries"},
]}


class ChoicesFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        write_wav(self.dir / "take.wav", seconds=0.2)
        (self.dir / "cand").mkdir()
        (self.dir / "cand" / "a.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
        self.offer(OFFER)
        (self.dir / "review.json").write_text(json.dumps({"media": "take.wav", "choices": "offer.json"}),
                                              encoding="utf-8")
        self.f = api.open_folder(self.dir)

    def tearDown(self):
        self.tmp.cleanup()

    def offer(self, doc):
        (self.dir / "offer.json").write_text(json.dumps(doc), encoding="utf-8")

    def states(self):
        return {s["id"]: s["state"] for s in self.f.choices()}


class OfferTest(ChoicesFolder):
    def test_states_and_order(self):
        self.assertEqual([s["id"] for s in self.f.choices()], ["A1", "C3", "B2"])
        self.assertEqual(self.states(), {"A1": "open", "B2": "settled", "C3": "none"})

    def test_a_bad_slot_is_dropped_and_named(self):
        self.offer({"slots": [OFFER["slots"][0], {"id": "bad id!", "t": 1}, {"id": "Z", "t": -1}]})
        slots, problem = self.f.picks.slots()
        self.assertEqual([s["id"] for s in slots], ["A1"])
        self.assertIn("slots[1]", problem)

    def test_no_offer_file_yet(self):
        (self.dir / "offer.json").unlink()
        self.assertEqual(self.f.choices(), [])
        self.assertEqual(self.f.round()["open_choices"], 0)

    def test_a_folder_without_choices(self):
        (self.dir / "review.json").write_text(json.dumps({"media": "take.wav"}), encoding="utf-8")
        f = api.open_folder(self.dir)
        self.assertEqual(f.choices(), [])
        self.assertTrue(f.round()["approve_allowed"])


class PickTest(ChoicesFolder):
    def test_pick_writes_both_feeds_and_waits_for_the_agent(self):
        self.f.picks.pick("A1", "c2")
        self.assertEqual(self.states()["A1"], "picked")
        self.assertEqual(self.f.pending_picks(), [{"slot": "A1", "candidate": "c2"}])
        ev = list(self.f.events())[-1]
        self.assertEqual(ev["kind"], "choice.picked")
        self.assertEqual(ev["data"]["slot"], "A1")
        self.assertEqual(events.check(ev), [])
        self.assertIn("PICK A1", self.f.store.log.read_text(encoding="utf-8"))
        # the agent applies it and says so in its offer
        doc = json.loads(json.dumps(OFFER))
        doc["slots"][0]["settled"] = "c2"
        self.offer(doc)
        self.assertEqual(self.states()["A1"], "settled")
        self.assertEqual(self.f.pending_picks(), [])

    def test_a_new_pick_on_a_settled_slot_is_the_agents_move_again(self):
        doc = json.loads(json.dumps(OFFER))
        doc["slots"][1]["candidates"].append({"id": "y", "title": "other"})
        self.offer(doc)
        self.f.picks.pick("B2", "y")
        self.assertEqual(self.states()["B2"], "picked")

    def test_withdraw_and_refusals(self):
        self.f.picks.pick("A1", "c1")
        self.f.picks.pick("A1", None)
        self.assertEqual(self.states()["A1"], "open")
        ev = list(self.f.events())[-1]
        self.assertEqual((ev["kind"], ev["data"]["previous"]), ("choice.cleared", "c1"))
        self.assertEqual(events.check(ev), [])
        with self.assertRaises(choices.ChoiceError):
            self.f.picks.pick("A1", "nope")
        with self.assertRaises(choices.ChoiceError):
            self.f.picks.pick("ZZ", "c1")

    def test_a_pick_the_offer_dropped_is_kept_and_flagged(self):
        self.f.picks.pick("A1", "c1")
        doc = json.loads(json.dumps(OFFER))
        doc["slots"][0]["candidates"] = doc["slots"][0]["candidates"][1:]
        self.offer(doc)
        a1 = next(s for s in self.f.choices() if s["id"] == "A1")
        self.assertTrue(a1["pick"]["gone"])

    def test_a_dropped_pick_on_a_settled_slot_does_not_block_approval(self):
        # the reviewer keeps what the cut shows; the agent replaces that candidate with the same picture under a
        # new id and settles on it. Only the reviewer can change a pick, so counting it as waiting would block for good
        doc = json.loads(json.dumps(OFFER))
        doc["slots"][0]["candidates"].append({"id": "keep", "title": "what the cut shows"})
        self.offer(doc)
        self.f.picks.pick("A1", "keep")
        self.assertEqual(self.states()["A1"], "picked")
        doc["slots"][0]["candidates"] = [{"id": "lib1", "title": "the same picture, registered"}]
        doc["slots"][0]["settled"] = "lib1"
        self.offer(doc)
        a1 = next(s for s in self.f.choices() if s["id"] == "A1")
        self.assertEqual(a1["state"], "settled")
        self.assertTrue(a1["pick"]["gone"])
        self.assertEqual(self.f.pending_picks(), [])
        self.assertEqual(self.f.round()["picked_choices"], 0)

    def test_a_dropped_pick_on_an_unsettled_slot_still_waits(self):
        self.f.picks.pick("A1", "c1")
        doc = json.loads(json.dumps(OFFER))
        doc["slots"][0]["candidates"] = doc["slots"][0]["candidates"][1:]
        self.offer(doc)
        self.assertEqual(self.states()["A1"], "picked")


class RoundTest(ChoicesFolder):
    def test_open_and_picked_choices_block_an_approval(self):
        r = self.f.round()
        self.assertEqual((r["open_choices"], r["picked_choices"]), (1, 0))
        self.assertFalse(r["approve_allowed"])
        with self.assertRaises(api.RoundError):
            self.f.rounds.approve()
        self.f.picks.pick("A1", "c1")
        self.assertFalse(self.f.round()["approve_allowed"])

    def test_handback_carries_the_picks_and_a_new_pick_hands_back_again(self):
        self.f.picks.pick("A1", "c1")
        state, made = self.f.rounds.handback()
        self.assertTrue(made)
        ev = [e for e in self.f.events() if e["kind"] == "round.handback"][-1]
        self.assertEqual(ev["data"]["picks"], [{"slot": "A1", "candidate": "c1"}])
        self.assertEqual(self.f.rounds.handback()[1], False)  # nothing changed
        self.f.picks.pick("A1", "c2")
        self.assertEqual(self.f.round()["added"], 1)
        self.assertTrue(self.f.rounds.handback()[1])


class PageTest(ChoicesFolder):
    def setUp(self):
        super().setUp()
        self.srv, _ = make_server(self.f.config, port=0, folder=self.f)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def req(self, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, method="POST" if data else "GET",
                                   headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(r, timeout=5) as resp:
                return resp.status, json.loads(resp.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    def test_offer_urls_and_pick(self):
        code, body = self.req("/api/choices")
        self.assertEqual(code, 200)
        a1 = next(s for s in body["slots"] if s["id"] == "A1")
        self.assertEqual(a1["candidates"][0]["thumbUrl"], "/files/cand/a.svg")
        self.assertEqual(a1["candidates"][1]["previewUrl"], "https://example.org/b.mp4")
        code, _ = self.req("/api/choices", {"slot": "A1", "candidate": "c1"})
        self.assertEqual(code, 403)  # not from the page
        code, slot = self.req("/api/choices", {"slot": "A1", "candidate": "c1"}, {"X-CueCut-Reviewer": "page"})
        self.assertEqual((code, slot["state"]), (200, "picked"))
        code, _ = self.req("/api/choices", {"slot": "A1", "candidate": "zz"}, {"X-CueCut-Reviewer": "page"})
        self.assertEqual(code, 400)
        self.assertTrue(self.req("/api/config")[1]["choices"])


class ChoiceDirsTest(ChoicesFolder):
    def test_an_outside_file_shows_only_from_a_trusted_choice_dir(self):
        lib = tempfile.TemporaryDirectory()
        self.addCleanup(lib.cleanup)
        pic = Path(lib.name) / "p.png"
        pic.write_bytes(b"\x89PNG")
        cfg = self.f.config
        self.assertIsNone(choices.url_for(cfg, str(pic), choices.choice_dirs(cfg)))
        (self.dir / "review.json").write_text(json.dumps({"media": "take.wav", "choices": "offer.json",
                                                          "choice_dirs": [lib.name]}), encoding="utf-8")
        cfg = api.open_folder(self.dir).config
        self.assertTrue(hooks.untrusted(cfg))
        self.assertIsNone(choices.url_for(cfg, str(pic), choices.choice_dirs(cfg)))
        hooks.trust(cfg)
        self.addCleanup(hooks.revoke, cfg)
        dirs = choices.choice_dirs(cfg)
        url = choices.url_for(cfg, str(pic), dirs)
        self.assertEqual(url, "/choice-files/0/p.png")
        self.assertEqual(choices.choice_file(dirs, "0", "p.png"), pic.resolve())
        self.assertIsNone(choices.choice_file(dirs, "0", "../x"))
        self.assertIsNone(choices.url_for(cfg, "../outside.png", dirs))

    def test_a_folder_trusted_before_keeps_its_trust(self):
        cfg = self.f.config
        cfg.hooks = [{"on": ["*"], "run": ["true"]}]
        sig = hooks.signature(cfg)
        self.assertEqual(sig, hooks.signature(cfg))  # choice_dirs empty: the signature is the one from before
        cfg.choice_dirs = ["/somewhere"]
        self.assertNotEqual(sig, hooks.signature(cfg))


class BundleWatchTest(ChoicesFolder):
    def test_a_rewritten_offer_does_not_rebuild_the_bundle(self):
        import os
        from cuecut import remotion
        from cuecut.config import Remotion
        (self.dir / "Entry.tsx").write_text("export {};", encoding="utf-8")
        rem = Remotion(entry=self.dir / "Entry.tsx", props=None, node_modules=None)
        offer = self.dir / "offer.json"
        os.utime(self.dir / "Entry.tsx", ns=(10**18, 10**18))
        os.utime(offer, ns=(2 * 10**18, 2 * 10**18))
        self.assertEqual(remotion.newest_source(rem)[0], 2 * 10**18)  # without ignore the offer looks like source
        self.assertEqual(remotion.newest_source(rem, ignore=[self.f.config.choices])[0], 10**18)


if __name__ == "__main__":
    unittest.main()
