"""A demo hub provider (docs/HUB.md): made-up projects that show every part of the hub page.

    ~/.cuecut/config.json:  {"hub": {"title": "Demo hub", "provider": "/path/to/examples/hub_provider.py:Demo"}}
    cuecut hub

Progress gets four projects with three stages and two destinations, the detail panel gets fields you can edit, a
stage you can mark and a document, and Resources gets a small queue. Everything lives in memory; a real provider
reads and writes its own records.
"""
import time

STAGES = [("script", "Script"), ("edit", "Edit"), ("mix", "Mix")]
STATE_LABEL = {"todo": "not started", "wip": "in progress", "wait": "waiting for you", "done": "done", "skip": "skipped"}


class Demo:
    def __init__(self):
        self.projects = {
            "p1": {"number": 1, "title": "Pilot", "sub": "Why we started", "stages": ["done", "done", "done"],
                   "published": "2026-01-05", "plays": {"web": 1520, "podcast": 830}},
            "p2": {"number": 2, "title": "Second episode", "sub": "A longer interview", "stages": ["done", "wait", "todo"],
                   "planned": "2026-01-19", "plays": {}},
            "p3": {"number": None, "title": "Ideas list", "sub": "Not scheduled yet", "stages": ["wip", "todo", "todo"],
                   "planned": None, "plays": {}},
            "p4": {"number": 3, "title": "Third episode", "sub": "Recorded on location", "stages": ["done", "done", "wait"],
                   "scheduled": "2026-01-26", "plays": {}},
        }
        self.queue = [{"id": "j1", "label": "Render p4 final mix", "priority": 3}]
        self.marks = {}

    # ---------------------------------------------------------------- tasks and progress
    def tasks(self):
        todo = [{"group": "review", "label": p["title"], "sub": f"#{p['number'] or '—'}", "item": k,
                 "text": f"{STAGES[i][1]} waits for you"}
                for k, p in self.projects.items() for i, s in enumerate(self.state(k)) if s == "wait"]
        doing = [{"group": "work", "label": p["title"], "item": k, "text": f"{STAGES[i][1]} in progress"}
                 for k, p in self.projects.items() for i, s in enumerate(self.state(k)) if s == "wip"]
        done = [{"group": "shipped", "label": p["title"], "item": k, "text": "published"}
                for k, p in self.projects.items() if p.get("published")]
        return {"generated": time.time(), "groups": {"review": "Review", "work": "Work", "shipped": "Published"},
                "urgent": ["review"], "buckets": {"todo": todo, "doing": doing, "done": done}}

    def state(self, k):
        return [self.marks.get((k, s[0]), st) for s, st in zip(STAGES, self.projects[k]["stages"])]

    def when(self, p):
        if p.get("published"):
            return {"date": p["published"], "label": "published", "tone": "done"}
        if p.get("scheduled"):
            return {"date": p["scheduled"], "label": "scheduled", "tone": "scheduled"}
        if p.get("planned"):
            return {"date": p["planned"], "label": "planned", "tone": "planned"}
        return None

    def progress(self):
        rows = []
        for k, p in self.projects.items():
            w = self.when(p)
            rows.append({"id": k, "number": {"text": f"#{p['number']}"} if p["number"] else None,
                         "title": p["title"], "sub": p["sub"], "when": w,
                         "cells": {s[0]: {"state": st, "short": STATE_LABEL[st]} for s, st in zip(STAGES, self.state(k))},
                         "routes": {r: ({"value": p["plays"][r], "tip": f"{p['plays'][r]} plays"} if r in p["plays"]
                                        else {"label": "scheduled", "tone": "scheduled"} if p.get("scheduled") else {})
                                    for r in ("web", "podcast")},
                         "filters": ["active"] if not p.get("published") else ["shipped"],
                         "sort": (w or {}).get("date") or "9999"})
        return {"generated": time.time(), "columns": [{"key": k, "label": lb} for k, lb in STAGES],
                "routes": [{"key": "web", "label": "Web"}, {"key": "podcast", "label": "Podcast"}],
                "filters": [{"key": "active", "label": "Active"}, {"key": "shipped", "label": "Published"}], "rows": rows,
                "lists": [{"key": "season", "title": "Season 1", "subtitle": "3 episodes",
                           "sections": [{"title": "", "items": [{"item": k, "label": f"#{p['number']}", "title": p["title"]}
                                                                for k, p in self.projects.items() if p["number"]]}]}]}

    # ---------------------------------------------------------------- detail panel
    def item(self, k):
        p = self.projects.get(k)
        if not p:
            return {"ok": False, "message": f"no project {k}"}
        return {"ok": True, "title": p["title"], "sub": p["sub"], "sections": [
            {"type": "fields", "title": "Order", "fields": [
                {"label": "Number", "edit": {"action": "number", "kind": "number", "value": p["number"], "clear": True}}]},
            {"type": "steps", "title": "Next", "items": [
                {"who": "you", "tone": "wait", "text": f"{STAGES[i][1]}: review it"} for i, s in enumerate(self.state(k)) if s == "wait"]},
            {"type": "cards", "title": "Destinations", "cards": [
                {"title": r, "pill": {"text": str(p["plays"].get(r, "—")), "tone": "done" if r in p["plays"] else ""},
                 "lines": [{"text": f"plays {p['plays'][r]}" if r in p["plays"] else "not published"}]} for r in ("web", "podcast")]},
            {"type": "stages", "title": "Stages", "edit": {"action": "stage", "options": [[s, STATE_LABEL[s]] for s in STATE_LABEL]},
             "stages": [{"key": s[0], "label": s[1], "state": st, "state_label": STATE_LABEL[st],
                         "marked": (k, s[0]) in self.marks} for s, st in zip(STAGES, self.state(k))]},
            {"type": "docs", "title": "Notes", "docs": [{"name": "notes.md", "kind": "note", "mtime": time.time() - 3600,
                                                         "heading": "Production notes"}]}]}

    def doc(self, k, name):
        return {"text": f"# {self.projects[k]['title']}\n\n- recorded\n- edited\n\n| step | who |\n|---|---|\n| mix | you |\n"}

    def action(self, body):
        a, k = body.get("action"), body.get("item")
        if a == "number":
            self.projects[k]["number"] = body.get("value")
            return {"ok": True}
        if a == "stage":
            v = body.get("value") or {}
            if v.get("state"):
                self.marks[(k, body.get("target"))] = v["state"]
            else:
                self.marks.pop((k, body.get("target")), None)
            return {"ok": True}
        if a == "job-priority":
            for j in self.queue:
                if j["id"] == body.get("target"):
                    j["priority"] = int(body.get("value"))
            return {"ok": True}
        if a == "job-cancel":
            self.queue = [j for j in self.queue if j["id"] != body.get("target")]
            return {"ok": True}
        return {"error": f"unknown action {a}"}

    # ---------------------------------------------------------------- resources
    def resources(self):
        return [{"title": "Render queue", "sub": "demo", "sections": [{"title": f"Waiting {len(self.queue)}", "items": [
            {"label": j["label"], "right": f"P{j['priority']}",
             "select": {"action": "job-priority", "target": j["id"], "value": j["priority"], "options": [[1, "P1"], [2, "P2"], [3, "P3"]]},
             "buttons": [{"action": "job-cancel", "target": j["id"], "label": "Cancel", "confirm": "Cancel this job?"}]}
            for j in self.queue], "empty": "Nothing queued"}]}]
