"""Make a demo board: four generated pictures, each with a strip under it, and a review.json in board mode.

    python examples/make_board_demo.py board_demo
    cuecut serve board_demo
    python examples/make_board_demo.py pick_demo --pick     # pick mode: six covers, pick three in rank order

Standard library only: the pictures are gradients written as PNG by hand, nothing is downloaded.
"""
import json
import struct
import sys
import zlib
from pathlib import Path


def png(path: Path, w: int, h: int, color) -> None:
    rows = []
    for y in range(h):
        row = bytearray([0])
        for x in range(w):
            k = 0.55 + 0.45 * (x / max(w - 1, 1)) * (1 - 0.5 * y / max(h - 1, 1))
            row += bytes(int(c * k) for c in color)
        rows.append(bytes(row))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    data += chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b"")
    path.write_bytes(data)


def pick_demo(out: Path) -> int:
    """Pick mode: six cover candidates under two headings, each with a few lines, pick three in rank order."""
    (out / "covers").mkdir(parents=True, exist_ok=True)
    colors = [(90, 169, 255), (237, 197, 109), (199, 146, 234), (95, 174, 116), (224, 108, 108), (120, 200, 200)]
    items = []
    for i, c in enumerate(colors, 1):
        cid = f"c{i:02d}"
        png(out / "covers" / f"{cid}.png", 640, 360, c)
        items.append({"id": cid, "label": f"#{i} Cover {cid}", "group": "Title A" if i <= 3 else "Title B",
                      "fields": [{"label": "Direction", "value": ["close-up", "diagram", "contrast"][i % 3]},
                                 {"label": "Words", "value": f"Big words {i}"}],
                      "images": [f"covers/{cid}.png"]})
    doc = {"title": "Demo covers", "items": items, "pick": {"count": 3, "ranked": True}, "sizes": [240, 120]}
    (out / "review.json").write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out}: {len(items)} candidates, pick 3. Review it with: cuecut serve {out}")
    return 0


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "board_demo")
    if "--pick" in sys.argv[2:]:
        return pick_demo(out)
    (out / "frames").mkdir(parents=True, exist_ok=True)
    colors = [(90, 169, 255), (237, 197, 109), (199, 146, 234), (95, 174, 116)]
    labels = ["Opening", "The question", "A worked example", "Closing"]
    items = []
    for i, (c, label) in enumerate(zip(colors, labels), 1):
        fid = f"f{i:02d}"
        png(out / "frames" / f"{fid}.png", 640, 360, c)
        png(out / "frames" / f"{fid}_strip.png", 640, 80, tuple(int(v * 0.7) for v in c))
        items.append({"id": fid, "label": label, "sub": f"0:{12 * i:02d}",
                      "images": [f"frames/{fid}.png", f"frames/{fid}_strip.png"]})
    (out / "review.json").write_text(json.dumps({"title": "Demo board", "items": items}, indent=2) + "\n",
                                     encoding="utf-8")
    print(f"wrote {out}: {len(items)} items. Review it with: cuecut serve {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
