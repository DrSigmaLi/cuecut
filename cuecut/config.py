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
      "state_dir": ".review",              # where notes.json and events.log live (always relative to this folder)
      "hooks": [...],                      # commands run when something happens (hooks.py); need `cuecut trust`
      "gates": [...],                      # commands that can refuse `ready` or an approval; need `cuecut trust`
      "choices": "choices.json",           # the agent's offer of candidates for spots in the cut (choices.py)
      "choice_dirs": ["/media/library"],   # folders outside the review folder an offer may show; need `cuecut trust`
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

`root` is for a review folder kept inside a larger project: the page plays and serves the project's files, while the
notes, the round and the configuration stay in the review folder. Several review folders (one per language version,
say) can then share one project, each with its own notes. `root` must be the review folder or one of its parents.
"""
from __future__ import annotations

import json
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

    media = inside(root, doc["media"], "media") if doc.get("media") else None
    if media is None and rem is None and not doc.get("cues"):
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
    cfg.watched = [p for p in (media, audio, cues, rem and rem.props, rem and rem.entry, cfg_file) if p]
    cfg.hooks = entries(doc.get("hooks"), "hooks")
    cfg.gates = entries(doc.get("gates"), "gates")
    if doc.get("choices"):
        cfg.choices = inside(root, doc["choices"], "choices")
    dirs = doc.get("choice_dirs") or []
    if not (isinstance(dirs, list) and all(isinstance(d, str) for d in dirs)):
        raise ConfigError("choice_dirs must be a list of folder paths")
    cfg.choice_dirs = list(dirs)
    return cfg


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
