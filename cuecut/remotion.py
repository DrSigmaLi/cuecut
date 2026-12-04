"""Bundle a user's Remotion composition into the page with esbuild.

The page plays the composition live in @remotion/player, so a note is made on the real template, not on a render.
The user's entry module must export:

    export const component: React.ComponentType<any>;
    export const fps: number;
    export const width: number;
    export const height: number;
    export const durationInFrames: number | ((props: any) => number);

react, remotion, @remotion/player and esbuild must be installed in the user's project; the bundle resolves them from
the same node_modules as the entry, so the page and the composition share one React and one remotion.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from .config import Remotion

WEB = Path(__file__).resolve().parent / "web"
PLACEHOLDER = "__CUECUT_USER_ENTRY__"


class BuildError(RuntimeError):
    pass


def node_modules(rem: Remotion) -> Path:
    if rem.node_modules:
        if not rem.node_modules.is_dir():
            raise BuildError(f"node_modules not found: {rem.node_modules}")
        return rem.node_modules
    for d in rem.entry.parents:
        nm = d / "node_modules"
        if (nm / "@remotion" / "player").is_dir():
            return nm
    raise BuildError("no node_modules with @remotion/player above the entry; run `npm i remotion @remotion/player "
                     "react react-dom esbuild` in your Remotion project or set remotion.node_modules")


def esbuild(nm: Path) -> list[str]:
    native = nm / "@esbuild" / "win32-x64" / "esbuild.exe"
    if sys.platform == "win32" and native.exists():
        return [str(native)]  # the .cmd shim would push arguments through cmd.exe quoting
    b = nm / ".bin" / ("esbuild.cmd" if sys.platform == "win32" else "esbuild")
    if not b.exists():
        raise BuildError(f"esbuild not found under {nm}; `npm i -D esbuild` in your Remotion project")
    return [str(b)]


def build(rem: Remotion, out: Path) -> str:
    """Write out/remotion.js (+ assets). Returns a one-line summary."""
    nm = node_modules(rem)
    out.mkdir(parents=True, exist_ok=True)  # remotion.js is overwritten; hashed asset names keep old copies harmless
    src = (WEB / "remotion_adapter.tsx").read_text(encoding="utf-8").replace(PLACEHOLDER, rem.entry.as_posix())
    t0 = time.time()
    cmd = esbuild(nm) + [
        f"--outfile={out / 'remotion.js'}", "--sourcefile=remotion_adapter.tsx", "--loader=tsx", "--bundle",
        "--format=esm", "--jsx=automatic", "--target=chrome110", "--log-level=warning",
        "--loader:.ttf=file", "--loader:.woff=file", "--loader:.woff2=file", "--loader:.otf=file",
        "--loader:.png=file", "--loader:.jpg=file", "--loader:.svg=file",
        "--asset-names=assets/[name]-[hash]", "--public-path=/_bundle/",
        '--define:process.env.NODE_ENV="production"',
    ]
    env = dict(os.environ, NODE_PATH=str(nm))  # the adapter is read from stdin; bare imports resolve here
    r = subprocess.run(cmd, input=src, cwd=rem.entry.parent, env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode:
        raise BuildError("esbuild failed:\n" + (r.stderr or r.stdout))
    size = (out / "remotion.js").stat().st_size
    return f"remotion bundle {size / 1e6:.1f} MB in {time.time() - t0:.1f} s"


def source_stamp(rem: Remotion, ignore=()) -> int:
    """Newest mtime under the entry's folder (node_modules skipped): a change rebuilds the bundle. Files in
    `ignore` (the choices offer) are data the page reloads by itself, never source."""
    newest = 0
    props = str(rem.props) if rem.props else None  # props reload in place; they never need a rebuild
    # real paths on both sides: on Windows a temp folder can be named by its 8.3 short name on one side only
    skip = {os.path.normcase(os.path.realpath(p)) for p in ignore if p}
    for root, dirs, files in os.walk(os.path.realpath(rem.entry.parent)):
        dirs[:] = [d for d in dirs if d not in ("node_modules", ".git", ".review") and not d.startswith(".")]
        for f in files:
            full = os.path.join(root, f)
            if skip and os.path.normcase(full) in skip:
                continue
            if f.endswith((".ts", ".tsx", ".js", ".jsx", ".css")) or (f.endswith(".json") and full != props
                                                                     and f not in ("review.json", "package.json")):
                try:
                    newest = max(newest, os.stat(full).st_mtime_ns)
                except OSError:
                    pass
    return newest
