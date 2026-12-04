"""Make a demo review folder with generated media, so the page can be tried without any footage.

    python examples/make_demo.py demo            # writes demo/narration.wav, demo/cut.srt, and demo/cut.mp4 if ffmpeg exists
    python -m cuecut serve demo --open

The audio is tone bursts, one per subtitle line, as long as the line would take to say; nothing here is real speech.
"""
import argparse
import math
import random
import shutil
import struct
import subprocess
import sys
import wave
from pathlib import Path

LINES = [
    "This is a demo cut, written by a script so you can try the page.",
    "The picture is a test pattern, and the voice is a row of tones.",
    "Each tone lasts as long as its line would take to say.",
    "Some lines are spoken faster than others.",
    "The page colours every line by its pace, so a rushed one stands out.",
    "This tone is too loud on purpose, and the waveform marks where it clips.",
    "Press N at any moment to leave a note at that exact frame.",
    "Drag on the timeline to mark a range instead of a point.",
    "An agent reads your notes from the command line,",
    "fixes the cut, and writes back what it changed.",
    "The page shows the reply by itself: watch, mark, fix, check.",
]
RATE = 22050


def fmt_srt(s: float) -> str:
    ms = int(round(s * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    sec, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", nargs="?", default="demo")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(7)

    t, cues, samples = 0.6, [], []
    for i, line in enumerate(LINES):
        words = len(line.split())
        speed = rnd.choice([2.3, 2.6, 2.8, 3.0, 3.4])  # words per second, varied so the pace colours differ
        dur = words / speed
        cues.append((t, t + dur, line))
        t += dur + rnd.choice([0.25, 0.4, 0.6, 0.9])
    total = t + 0.8
    n = int(total * RATE)
    samples = [0.0] * n
    for k, (a0, a1, _) in enumerate(cues):
        f = 180 + 25 * (k % 5)
        for i in range(int(a0 * RATE), min(n, int(a1 * RATE))):
            x = (i / RATE - a0)
            env = min(1.0, x * 20, (a1 - i / RATE) * 20) * (0.55 + 0.45 * math.sin(2 * math.pi * 4 * x) ** 2)
            samples[i] = 0.5 * env * (math.sin(2 * math.pi * f * i / RATE) + 0.3 * math.sin(2 * math.pi * 2.01 * f * i / RATE))
    # one deliberate clip, so the waveform's clipping marks have something to show
    c0 = int(cues[5][0] * RATE) + RATE // 3
    for i in range(c0, c0 + 400):
        samples[i] = max(-1.0, min(1.0, samples[i] * 3))
    wav = out / "narration.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1, min(1, s)) * 32767)) for s in samples))

    srt = "\n".join(f"{i}\n{fmt_srt(a0)} --> {fmt_srt(a1)}\n{line}\n" for i, (a0, a1, line) in enumerate(cues, 1))
    (out / "cut.srt").write_text(srt, encoding="utf-8")

    ff = shutil.which("ffmpeg")
    if ff:
        r = subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=30:duration={total:.2f}",
                            "-i", str(wav), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
                            "-c:a", "aac", "-shortest", str(out / "cut.mp4")])
        if r.returncode:
            print("ffmpeg failed; the folder still works in audio mode", file=sys.stderr)
    else:
        print("ffmpeg not on PATH: no cut.mp4, the folder opens in audio mode")
    print(f"demo written to {out.resolve()}  ({total:.1f} s, {len(cues)} lines)")
    print(f"next: python -m cuecut serve {out} --open")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
