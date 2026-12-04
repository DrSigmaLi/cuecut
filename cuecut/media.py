"""Cues (subtitle lines) and waveform peaks.

Cues are read from SRT, WebVTT or JSON. JSON may be a list of cues or an object with a `cues`, `sentences` or
`segments` list (Whisper's output works as is). A cue is {id, start, end, text}; `vstart`/`vend` (the voiced part
inside the cue), `approx` (times estimated, not aligned) and `section` (the heading it stands under) are passed through
when present.

A script with no recording yet (text mode) is cues without times: a .txt or .md file, one line per cue, or JSON cues
with no `start`. `estimate_times` gives them times from their length at a speaking pace and marks them `approx`.

Peaks are the waveform the page draws: for each 1/RATE s bucket, the largest absolute sample as 0..255, plus the
indices of buckets that reach full scale (clipping). WAV files with integer PCM are read with the standard library;
everything else (float WAV, MP3, the audio track of a video) goes through ffmpeg when it is on PATH.
"""
from __future__ import annotations

import array
import json
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path

RATE = 50  # peak buckets per second
_TS = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})")


# ---------------------------------------------------------------------------------------------- cues
def _ts(s: str) -> float:
    m = _TS.search(s)
    if not m:
        raise ValueError(f"bad timestamp: {s!r}")
    h, mi, se, ms = m.groups()
    return int(h or 0) * 3600 + int(mi) * 60 + int(se) + int(ms.ljust(3, "0")) / 1000


def parse_srt_vtt(text: str) -> list[dict]:
    cues, n = [], 0
    for block in re.split(r"\r?\n\s*\r?\n", text.replace("﻿", "")):
        lines = [ln for ln in block.strip().splitlines() if ln.strip()]
        if not lines or lines[0].startswith(("WEBVTT", "NOTE", "STYLE", "REGION")):
            continue
        for i, ln in enumerate(lines):
            if "-->" in ln:
                a, b = ln.split("-->", 1)
                n += 1
                ident = lines[0].strip() if i == 1 and not lines[0].strip().isdigit() else f"c{n:03d}"
                body = " ".join(re.sub(r"<[^>]+>", "", x).strip() for x in lines[i + 1:])
                cues.append({"id": ident, "start": _ts(a), "end": _ts(b.split()[0]), "text": body})
                break
    return cues


def parse_json_cues(doc) -> list[dict]:
    if isinstance(doc, dict):
        for key in ("cues", "sentences", "segments"):
            if isinstance(doc.get(key), list):
                doc = doc[key]
                break
        else:
            raise ValueError("JSON cues need a list, or an object with a cues / sentences / segments list")
    out = []
    for i, c in enumerate(doc, 1):
        timed = c.get("start") is not None and c.get("end") is not None
        cue = {"id": str(c.get("id", f"c{i:03d}")), "start": float(c["start"]) if timed else None,
               "end": float(c["end"]) if timed else None, "text": str(c.get("text", "")).strip()}
        if c.get("section"):
            cue["section"] = str(c["section"])
        for k in ("vstart", "vend"):
            if c.get(k) is not None:
                cue[k] = float(c[k])
        if c.get("approx"):
            cue["approx"] = True
        out.append(cue)
    return out


def parse_text(text: str) -> list[dict]:
    """A script as cues: one per non-empty line. A Markdown heading starts a section and is no cue itself; list and
    quote markers are dropped. The cues carry no times."""
    cues, section = [], ""
    for line in text.replace("\ufeff", "").splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("#"):
            section = s.lstrip("#").strip()
            continue
        s = re.sub(r"^(?:[-*+>]\s+|\d+[.)]\s+)", "", s)
        cue = {"id": f"c{len(cues) + 1:03d}", "start": None, "end": None, "text": s}
        if section:
            cue["section"] = section
        cues.append(cue)
    return cues


PACE = {"zh": 4.5, "en": 2.6}  # characters, words per second: an unhurried narration
_HAN = re.compile(r"[\u3400-\u9fff]")


def estimate_times(cues: list[dict], lang: str | None = None) -> list[dict]:
    """Times for cues that have none: each lasts its length at a speaking pace (at least 1 s), 0.3 s apart."""
    if lang not in PACE:
        lang = "zh" if any(_HAN.search(c["text"]) for c in cues) else "en"
    t = 0.0
    for c in cues:
        n = len(_HAN.findall(c["text"])) + len(re.findall(r"[A-Za-z0-9]+", c["text"])) if lang == "zh" \
            else len(c["text"].split())
        c["start"] = round(t, 3)
        c["end"] = round(t + max(1.0, n / PACE[lang]), 3)
        c["approx"] = True
        t = c["end"] + 0.3
    return cues


def load_cues(path: Path, offset: float = 0.0, lang: str | None = None) -> list[dict]:
    raw = path.read_text(encoding="utf-8-sig")
    ext = path.suffix.lower()
    cues = parse_json_cues(json.loads(raw)) if ext == ".json" else parse_text(raw) if ext in (".txt", ".md") \
        else parse_srt_vtt(raw)
    if any(c["start"] is None for c in cues):
        estimate_times(cues, lang)
    if offset:
        for c in cues:
            for k in ("start", "end", "vstart", "vend"):
                if k in c:
                    c[k] = round(c[k] + offset, 3)
    cues.sort(key=lambda c: c["start"])
    return cues


# ---------------------------------------------------------------------------------------------- peaks
def ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def _peaks_from_samples(samples, rate: int, full: int) -> dict:
    step = max(1, rate // RATE)
    peaks, clips = bytearray(), []
    n = len(samples)
    for b, i in enumerate(range(0, n, step)):
        chunk = samples[i:i + step]
        m = max(max(chunk), -min(chunk)) if chunk else 0
        peaks.append(min(255, int(m * 255 / full)))
        if m >= full * 0.995:
            clips.append(b)
    return {"rate": RATE, "duration": n / rate, "peaks": list(peaks), "clips": clips}


def _wav_peaks(path: Path) -> dict | None:
    try:
        w = wave.open(str(path), "rb")
    except (wave.Error, EOFError):
        return None  # float or extensible WAV the wave module refuses
    with w:
        ch, width, rate, frames = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        if width not in (2, 4):
            return None
        data = w.readframes(frames)
    samples = array.array("h" if width == 2 else "i")
    samples.frombytes(data)
    if sys.byteorder == "big":
        samples.byteswap()
    if ch > 1:  # keep the louder channel per frame
        mono = array.array(samples.typecode, (max(samples[i:i + ch], key=abs) for i in range(0, len(samples), ch)))
        samples = mono
    full = 32767 if width == 2 else 2147483647
    return _peaks_from_samples(samples, rate, full)


def _ffmpeg_peaks(path: Path) -> dict | None:
    exe = ffmpeg()
    if not exe:
        return None
    rate = 8000
    r = subprocess.run([exe, "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"],
                       capture_output=True)
    if r.returncode or not r.stdout:
        return None
    samples = array.array("h")
    samples.frombytes(r.stdout[: len(r.stdout) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    return _peaks_from_samples(samples, rate, 32767)


_cache: dict = {}


def peaks(path: Path) -> dict | None:
    """Waveform of a media file, cached by path and mtime. None when the file has no readable audio."""
    key = (str(path), path.stat().st_mtime_ns)
    if key not in _cache:
        res = _wav_peaks(path) if path.suffix.lower() == ".wav" else None
        _cache.clear()  # one file per server at a time; keep memory flat across reloads
        _cache[key] = res or _ffmpeg_peaks(path)
    return _cache[key]
