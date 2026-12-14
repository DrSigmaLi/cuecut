"""What a review folder is: a folder, optionally with a review.json, plus command-line overrides.

review.json (every key optional; paths are relative to the folder, or to `root` when it is set):
    {
      "title":   "Episode 12, rough cut",
      "root":    "../..",                  # a parent folder the paths below are relative to (default: this folder)
      "media":   "cut_v03.mp4",            # the video or audio file the page plays
      "audio":   "narration.wav",          # the file the waveform is drawn from (default: media)
      "cues":    "cut_v03.srt",            # subtitle lines: .srt, .vtt or .json
      "cue_offset": 0.0,                   # seconds added to every cue time
      "audio_offset": 0.0,                 # where in the cut the audio file starts (Remotion mode): shifts the waveform
      "lang":    "en",                     # "en" counts words per second, "zh" characters per second
      "ui_lang": "zh",                     # "en" or "zh": the page's language until the viewer picks one (default: lang)
      "state_dir": ".review",              # where notes.json and events.log live (always relative to this folder)
      "hooks": [...],                      # commands run when something happens (hooks.py); need `cuecut trust`
      "gates": [...],                      # commands that can refuse `ready` or an approval; need `cuecut trust`
      "choices": "choices.json",           # the agent's offer of candidates for spots in the cut (choices.py)
      "choice_dirs": ["/media/library"],   # folders outside the review folder an offer may show; need `cuecut trust`
      "items": [                           # board mode: pictures to review instead of a cut (below)
        {"id": "f01", "label": "Opening", "sub": "0:12", "images": ["frames/f01.png", "strips/f01.png"]}
      ],
      "remotion": {                        # play a Remotion composition instead of a media file
        "entry": "remotion/Review.tsx",    #   module exporting component, fps, width, height, durationInFrames
        "props": "props.json",             #   input props, reloaded live when the file changes
        "node_modules": "remotion/node_modules"   # optional; found by walking up from the entry otherwise
      }
    }

With no review.json the folder's newest video (else audio) file is played and a subtitle file with the same stem is
used for cues.

Text mode: a review.json that names `cues` and neither `media` nor `remotion` reviews a script that has no recording
yet. `cues` may then also be a .txt or .md file (one line per cue, a Markdown heading starting a section); cues without
times get them from their length at a speaking pace.

Board mode: a review.json that names `items` and neither `media` nor `remotion` reviews a set of pictures, for example
the frames of a storyboard. Each item has an `id` (unique), an optional `label` and `sub`, and one or more `images`.
The page shows the items one under another; a note is written on an item (its `cue` is the item's id, its `t` the
item's position). An item with no open note passes, and Approve passes the whole board; the approval records every
image's sha256.

Quick tags: each item of a board (not a pick) has one-click tags beside + Note. A tag writes a note on the item with
the tag's key as its `category` and its label as the text (or "label: text" when the note field holds text); clicking
it again while that note is still open takes it back. Without `tags` the page offers its own five (redo, weak, simple,
busy, wrong, labelled in the page's language); `"tags": [{"key": "redo", "label": "Redo"}, ...]` replaces them and
`"tags": []` shows none. A key is 1 to 24 of a-z 0-9 _ -.

Pick mode: a board whose review.json also names `"pick": {"count": 3, "ranked": true}` asks the reviewer to choose
`count` of the items, in rank order (titles, covers, takes). An item may then have no image and carry `fields`
([{label, value}] lines) and a `group` (a heading items are listed under). `"sizes": [240, 120]` also shows each
item's first picture at those widths. Approve needs exactly `count` picks, is not held back by notes, and records the
ranked picks with each pick's notes; a hand-back needs a note.

Brief (0.4.8): `"brief": [{"label": "Topic", "text": "..."}, ...]` is background the reviewer reads beside the work
(what it is about, when it is due, what it promises). The page shows it in a tab of its own, in order, the text as
written (line breaks kept); it is shown, never reviewed, and takes no part in the approval.

`root` is for a review folder kept inside a larger project: the page plays and serves the project's files, while the
notes, the round and the configuration stay in the review folder. Several review folders (one per language version,
say) can then share one project, each with its own notes. `root` must be the review folder or one of its parents.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

VIDEO = {".mp4", ".webm", ".mov", ".m4v", ".mkv"}
AUDIO = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac", ".opus"}
CUES = (".srt", ".vtt", ".cues.json")
TEXT = {".txt", ".md"}  # a script as cues (text mode): one line per cue


class ConfigError(ValueError):
    pass


@dataclass
class Remotion:
    entry: Path
    props: Path | None
    node_modules: Path | None


@dataclass
class Config:
    folder: Path  # the review folder: review.json and the state folder live here; `cuecut notes <folder>` names it
    root: Path    # where media paths resolve and what /files/ serves; the folder itself unless review.json sets root
    title: str
    media: Path | None
    audio: Path | None
    cues: Path | None
    cue_offset: float
    audio_offset: float
    lang: str | None
    state_dir: Path
    remotion: Remotion | None
    watched: list[Path] = field(default_factory=list)
    hooks: list[dict] = field(default_factory=list)  # as review.json gives them; run only once trusted (hooks.py)
    gates: list[dict] = field(default_factory=list)
    choices: Path | None = None  # the agent's offer file (choices.py); it may not exist yet
    choice_dirs: list[str] = field(default_factory=list)  # as review.json gives them; used only once trusted
    items: list[dict] = field(default_factory=list)  # board mode: {id, label, sub, group, fields, images: [Path]}
    pick: dict | None = None  # pick mode: {count, ranked}
    sizes: list[int] = field(default_factory=list)  # widths each item's first picture is also shown at
    brief: list[dict] = field(default_factory=list)  # background shown beside the work: [{label, text}]
    tags: list[dict] | None = None  # board quick tags [{key, label}]; None: the page's own set
    ui_lang: str | None = None  # "en" or "zh": the interface language until the viewer picks one; None: from lang

    def interface_lang(self) -> str | None:
        """The page's interface language until the viewer picks one: `ui_lang`, else `lang` when the page has it."""
        return next((x for x in (self.ui_lang, self.lang) if x in ("en", "zh")), None)

    def rel(self, p: Path | None) -> str | None:
        return p.relative_to(self.root).as_posix() if p else None


def inside(root: Path, rel: str, what: str) -> Path:
    p = (root / rel).resolve()
    if not p.is_relative_to(root):
        raise ConfigError(f"{what} must be inside the review folder (or its root): {rel}")
    return p


def _newest(folder: Path, exts: set[str]) -> Path | None:
    files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in exts]
    return max(files, key=lambda p: p.stat().st_mtime) if files else None


def _sidecar(media: Path) -> Path | None:
    for ext in CUES:
        p = media.with_name(media.stem + ext)
        if p.is_file():
            return p
    return None


def load(folder: str | Path, **over) -> Config:
    folder = Path(folder).resolve()
    if not folder.is_dir():
        raise ConfigError(f"not a folder: {folder}")
    cfg_file = folder / "review.json"
    doc = json.loads(cfg_file.read_text(encoding="utf-8")) if cfg_file.is_file() else {}
    doc.update({k: v for k, v in over.items() if v is not None})

    root = folder
    if doc.get("root"):
        root = (folder / doc["root"]).resolve()
        if not root.is_dir() or not folder.is_relative_to(root):
            raise ConfigError(f"root must be the review folder or one of its parents: {doc['root']}")

    rem = None
    r = doc.get("remotion")
    if r:
        entry = inside(root, r["entry"], "remotion.entry")
        if not entry.is_file():
            raise ConfigError(f"remotion.entry not found: {r['entry']}")
        props = inside(root, r["props"], "remotion.props") if r.get("props") else None
        nm = (root / r["node_modules"]).resolve() if r.get("node_modules") else None
        rem = Remotion(entry, props, nm)

    pick = pick_rule(doc.get("pick"))
    items = board_items(root, doc.get("items"), pick=bool(pick))
    if pick and not items:
        raise ConfigError("pick needs items to pick from")
    if pick and pick["count"] > len(items):
        raise ConfigError(f"pick.count {pick['count']} is more than the {len(items)} items")
    sizes = doc.get("sizes") or []
    if not (isinstance(sizes, list) and all(isinstance(s, int) and 16 <= s <= 2000 for s in sizes)):
        raise ConfigError("sizes must be a list of widths in pixels (16 to 2000)")
    media = inside(root, doc["media"], "media") if doc.get("media") else None
    if media is None and rem is None and not doc.get("cues") and not items:
        media = _newest(folder, VIDEO) or _newest(folder, AUDIO)
        if media is None:
            raise ConfigError(f"nothing to play in {folder}: add a video or audio file, or a review.json")
    if media is not None and not media.is_file():
        raise ConfigError(f"media not found: {media}")
    audio = inside(root, doc["audio"], "audio") if doc.get("audio") else media
    cues = inside(root, doc["cues"], "cues") if doc.get("cues") else (_sidecar(media) if media else None)
    if cues is not None and not cues.is_file():
        raise ConfigError(f"cues not found: {cues}")
    state_dir = (folder / doc.get("state_dir", ".review")).resolve()

    cfg = Config(folder=folder, root=root, title=doc.get("title") or folder.name, media=media, audio=audio, cues=cues,
                 cue_offset=float(doc.get("cue_offset", 0) or 0),
                 audio_offset=float(doc.get("audio_offset", 0) or 0), lang=doc.get("lang"), state_dir=state_dir,
                 remotion=rem)
    cfg.items = items
    cfg.pick, cfg.sizes = pick, list(sizes)
    cfg.brief = brief_rows(doc.get("brief"))
    cfg.tags = tag_rows(doc.get("tags"))
    if doc.get("ui_lang") not in (None, "en", "zh"):
        raise ConfigError(f"ui_lang must be \"en\" or \"zh\", not {doc.get('ui_lang')!r}")
    cfg.ui_lang = doc.get("ui_lang")
    cfg.watched = [p for p in (media, audio, cues, rem and rem.props, rem and rem.entry, cfg_file) if p]
    cfg.watched += [p for it in items for p in it["images"]]
    cfg.hooks = entries(doc.get("hooks"), "hooks")
    cfg.gates = entries(doc.get("gates"), "gates")
    if doc.get("choices"):
        cfg.choices = inside(root, doc["choices"], "choices")
    dirs = doc.get("choice_dirs") or []
    if not (isinstance(dirs, list) and all(isinstance(d, str) for d in dirs)):
        raise ConfigError("choice_dirs must be a list of folder paths")
    cfg.choice_dirs = list(dirs)
    return cfg


def board_items(root: Path, raw, pick: bool = False) -> list[dict]:
    """Check review.json's `items` (board mode): a list of {id, label?, sub?, group?, fields?, images: [path, ...]}.
    An image may be missing on disk (the page shows a gap); it must lie inside the root. With `pick` an item may have
    no image (a text candidate) and carry `fields`, [{label, value}] lines shown under it."""
    if raw is None:
        return []
    if not isinstance(raw, list) or not raw:
        raise ConfigError("items must be a non-empty list")
    out, seen = [], set()
    for i, it in enumerate(raw):
        where = f"items[{i}]"
        if not isinstance(it, dict):
            raise ConfigError(f"{where} must be an object")
        iid = it.get("id")
        if not isinstance(iid, str) or not iid.strip():
            raise ConfigError(f"{where}: id must be a non-empty string")
        if iid in seen:
            raise ConfigError(f"{where}: id {iid!r} is used twice")
        seen.add(iid)
        imgs = it.get("images", [] if pick else None)
        if not (isinstance(imgs, list) and (imgs or pick) and all(isinstance(x, str) for x in imgs)):
            raise ConfigError(f"{where}: images must be a non-empty list of paths")
        for k in ("label", "sub", "group"):
            if it.get(k) is not None and not isinstance(it[k], str):
                raise ConfigError(f"{where}: {k} must be a string")
        fields = it.get("fields") or []
        if not (isinstance(fields, list) and all(isinstance(f, dict) and isinstance(f.get("label", ""), str)
                                                 and isinstance(f.get("value", ""), str) for f in fields)):
            raise ConfigError(f"{where}: fields must be a list of {{label, value}} strings")
        out.append({"id": iid, "label": it.get("label") or iid, "sub": it.get("sub") or "",
                    "group": it.get("group") or "",
                    "fields": [{"label": f.get("label", ""), "value": f.get("value", "")} for f in fields],
                    "images": [inside(root, x, f"{where}.images") for x in imgs]})
    return out


def brief_rows(raw) -> list[dict]:
    """review.json's `brief`: [{"label": str, "text": str}], shown beside the work. [] when absent."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ConfigError('brief must be a list: [{"label": "Topic", "text": "..."}]')
    out = []
    for i, row in enumerate(raw):
        if not (isinstance(row, dict) and isinstance(row.get("label"), str) and isinstance(row.get("text", ""), str)):
            raise ConfigError(f"brief[{i}] must be {{\"label\": text, \"text\": text}}")
        out.append({"label": row["label"], "text": row.get("text", "")})
    return out


TAG_KEY = re.compile(r"[a-z0-9_-]{1,24}")


def tag_rows(raw) -> list[dict] | None:
    """review.json's `tags`: [{"key": "redo", "label": "Redo"}], a board's quick tags. None when absent (the page
    offers its own); [] shows none."""
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise ConfigError('tags must be a list: [{"key": "redo", "label": "Redo"}]')
    out, seen = [], set()
    for i, row in enumerate(raw):
        key = row.get("key") if isinstance(row, dict) else None
        label = row.get("label") if isinstance(row, dict) else None
        if not (isinstance(key, str) and TAG_KEY.fullmatch(key) and isinstance(label, str) and label.strip()):
            raise ConfigError(f"tags[{i}] must be {{\"key\": 1-24 of a-z 0-9 _ -, \"label\": text}}")
        if key in seen:
            raise ConfigError(f"tags[{i}]: key {key!r} is used twice")
        seen.add(key)
        out.append({"key": key, "label": label.strip()})
    return out


def pick_rule(raw) -> dict | None:
    """review.json's `pick`: {"count": k (1 or more), "ranked": true}. None when the folder picks nothing."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ConfigError("pick must be an object: {\"count\": 3, \"ranked\": true}")
    count = raw.get("count", 1)
    if not (isinstance(count, int) and not isinstance(count, bool) and count >= 1):
        raise ConfigError("pick.count must be a whole number, 1 or more")
    return {"count": count, "ranked": bool(raw.get("ranked", True))}


HOOK_KEYS = {"on", "run", "timeout"}
GATE_KEYS = {"name", "before", "run", "timeout"}
GATE_STEPS = ("ready", "approve")


def entries(raw, what: str, source: str = "review.json") -> list[dict]:
    """Check a `hooks` or `gates` list. `run` is an argv list, never a shell string."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ConfigError(f"{source}: {what} must be a list")
    out = []
    for i, e in enumerate(raw):
        where = f"{source}: {what}[{i}]"
        if not isinstance(e, dict):
            raise ConfigError(f"{where} must be an object")
        extra = set(e) - (HOOK_KEYS if what == "hooks" else GATE_KEYS)
        if extra:
            raise ConfigError(f"{where}: unknown key {', '.join(sorted(extra))}")
        run = e.get("run")
        if not (isinstance(run, list) and run and all(isinstance(x, str) for x in run)):
            raise ConfigError(f"{where}: run must be a non-empty list of strings (argv, no shell)")
        t = e.get("timeout")
        if t is not None and not (isinstance(t, (int, float)) and t > 0):
            raise ConfigError(f"{where}: timeout must be a positive number of seconds")
        key, allowed = ("on", None) if what == "hooks" else ("before", GATE_STEPS)
        vals = e.get(key)
        if not (isinstance(vals, list) and vals and all(isinstance(x, str) for x in vals)):
            raise ConfigError(f"{where}: {key} must be a non-empty list of strings")
        if allowed and set(vals) - set(allowed):
            raise ConfigError(f"{where}: {key} takes {' and '.join(allowed)}")
        if what == "gates" and not isinstance(e.get("name"), str):
            raise ConfigError(f"{where}: name must be a string")
        out.append(dict(e))
    return out
