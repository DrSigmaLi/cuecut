"""What a review folder is: a folder, optionally with a review.json, plus command-line overrides.

review.json (every key optional; paths are relative to the folder):
    {
      "title":   "Episode 12, rough cut",
      "media":   "cut_v03.mp4",            # the video or audio file the page plays
      "audio":   "narration.wav",          # the file the waveform is drawn from (default: media)
      "cues":    "cut_v03.srt",            # subtitle lines: .srt, .vtt or .json
      "cue_offset": 0.0,                   # seconds added to every cue time
      "lang":    "en",                     # "en" counts words per second, "zh" characters per second
      "state_dir": ".review",              # where notes.json and events.log live
      "remotion": {                        # play a Remotion composition instead of a media file
        "entry": "remotion/Review.tsx",    #   module exporting component, fps, width, height, durationInFrames
        "props": "props.json",             #   input props, reloaded live when the file changes
        "node_modules": "remotion/node_modules"   # optional; found by walking up from the entry otherwise
      }
    }

With no review.json the folder's newest video (else audio) file is played and a subtitle file with the same stem is
used for cues.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

VIDEO = {".mp4", ".webm", ".mov", ".m4v", ".mkv"}
AUDIO = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac", ".opus"}
CUES = (".srt", ".vtt", ".cues.json")


class ConfigError(ValueError):
    pass


@dataclass
class Remotion:
    entry: Path
    props: Path | None
    node_modules: Path | None


@dataclass
class Config:
    folder: Path
    title: str
    media: Path | None
    audio: Path | None
    cues: Path | None
    cue_offset: float
    lang: str | None
    state_dir: Path
    remotion: Remotion | None
    watched: list[Path] = field(default_factory=list)

    def rel(self, p: Path | None) -> str | None:
        return p.relative_to(self.folder).as_posix() if p else None


def inside(folder: Path, rel: str, what: str) -> Path:
    p = (folder / rel).resolve()
    if not p.is_relative_to(folder):
        raise ConfigError(f"{what} must be inside the review folder: {rel}")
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

    rem = None
    r = doc.get("remotion")
    if r:
        entry = inside(folder, r["entry"], "remotion.entry")
        if not entry.is_file():
            raise ConfigError(f"remotion.entry not found: {r['entry']}")
        props = inside(folder, r["props"], "remotion.props") if r.get("props") else None
        nm = (folder / r["node_modules"]).resolve() if r.get("node_modules") else None
        rem = Remotion(entry, props, nm)

    media = inside(folder, doc["media"], "media") if doc.get("media") else None
    if media is None and rem is None:
        media = _newest(folder, VIDEO) or _newest(folder, AUDIO)
        if media is None:
            raise ConfigError(f"nothing to play in {folder}: add a video or audio file, or a review.json")
    if media is not None and not media.is_file():
        raise ConfigError(f"media not found: {media}")
    audio = inside(folder, doc["audio"], "audio") if doc.get("audio") else media
    cues = inside(folder, doc["cues"], "cues") if doc.get("cues") else (_sidecar(media) if media else None)
    if cues is not None and not cues.is_file():
        raise ConfigError(f"cues not found: {cues}")
    state_dir = (folder / doc.get("state_dir", ".review")).resolve()

    cfg = Config(folder=folder, title=doc.get("title") or folder.name, media=media, audio=audio, cues=cues,
                 cue_offset=float(doc.get("cue_offset", 0) or 0), lang=doc.get("lang"), state_dir=state_dir,
                 remotion=rem)
    cfg.watched = [p for p in (media, audio, cues, rem and rem.props, rem and rem.entry, cfg_file) if p]
    return cfg
