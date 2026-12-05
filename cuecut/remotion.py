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

Each build also writes deps.json beside remotion.js: every file the bundle read (from esbuild's metafile,
node_modules left out). The server watches those files, so an edit to a module imported from outside the entry's
folder rebuilds the page as surely as an edit beside the entry.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from .config import Remotion

WEB = Path(__file__).resolve().parent / "web"
PLACEHOLDER = "__CUECUT_USER_ENTRY__"
ADAPTER = "remotion_adapter.tsx"  # read from web/, fed to esbuild on stdin under this name
DEPS = "deps.json"  # beside remotion.js: absolute paths of the source files the last successful build read
SOURCE_EXT = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".css", ".json")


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
    """Write out/remotion.js (+ assets, meta.json, deps.json). Returns a one-line summary."""
    nm = node_modules(rem)
    out.mkdir(parents=True, exist_ok=True)  # remotion.js is overwritten; hashed asset names keep old copies harmless
    src = (WEB / ADAPTER).read_text(encoding="utf-8").replace(PLACEHOLDER, rem.entry.as_posix())
    t0 = time.time()
    cmd = esbuild(nm) + [
        f"--outfile={out / 'remotion.js'}", f"--sourcefile={ADAPTER}", "--loader=tsx", "--bundle",
        "--format=esm", "--jsx=automatic", "--target=chrome110", "--log-level=warning",
        "--loader:.ttf=file", "--loader:.woff=file", "--loader:.woff2=file", "--loader:.otf=file",
        "--loader:.png=file", "--loader:.jpg=file", "--loader:.svg=file",
        "--asset-names=assets/[name]-[hash]", "--public-path=/_bundle/",
        '--define:process.env.NODE_ENV="production"', f"--metafile={out / 'meta.json'}",
    ]
    env = dict(os.environ, NODE_PATH=str(nm))  # the adapter is read from stdin; bare imports resolve here
    r = subprocess.run(cmd, input=src, cwd=rem.entry.parent, env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode:
        raise BuildError("esbuild failed:\n" + (r.stderr or r.stdout))
    deps = write_deps(out, rem.entry.parent)
    size = (out / "remotion.js").stat().st_size
    return f"remotion bundle {size / 1e6:.1f} MB from {len(deps)} source files in {time.time() - t0:.1f} s"


def write_deps(out: Path, cwd: Path) -> list[str]:
    """Turn esbuild's metafile into out/deps.json: the resolved input files, minus node_modules and stdin.

    esbuild names inputs relative to its working directory (the entry's folder), so a shared module two folders up
    reads "../../lib/x.tsx"; each is resolved back to an absolute path here."""
    try:
        meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    deps = set()
    for key in meta.get("inputs", {}):
        if key.startswith("<") or key == ADAPTER:
            continue  # stdin, named by --sourcefile: the adapter, which changes only with cuecut itself
        p = Path(key)
        if not p.is_absolute() and ":" in key.split("/")[0]:
            continue  # a namespaced virtual module ("dataurl:...", "file:...")
        if "node_modules" in key.replace("\\", "/").split("/"):
            continue
        deps.add(os.path.normpath(str(p if p.is_absolute() else cwd / p)))
    listed = sorted(deps)
    (out / DEPS).write_text(json.dumps(listed, indent=0), encoding="utf-8")
    return listed


def read_deps(out: Path | None) -> list[str] | None:
    if not out:
        return None
    try:
        deps = json.loads((out / DEPS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return deps if isinstance(deps, list) and deps else None


def _key(p) -> str:
    # real paths on both sides: on Windows a temp folder can be named by its 8.3 short name on one side only
    return os.path.normcase(os.path.realpath(p))


def newest_source(rem: Remotion, out: Path | None = None, ignore=()) -> tuple[int, str | None]:
    """(mtime_ns, path) of the newest source the bundle depends on."""
    return scan(rem, out, ignore)[:2]


def scan(rem: Remotion, out: Path | None = None, ignore=()) -> tuple[int, str | None, int]:
    """(newest mtime_ns, its path, number of sources found) over the files the bundle depends on.

    The list is the last build's deps.json under `out`. Without one (no build yet, or every build so far failed)
    it falls back to the source files under the entry's folder, node_modules skipped. The props file and files in
    `ignore` (the choices offer) are data the page reloads by itself, never source."""
    skip = {_key(p) for p in (rem.props, *ignore) if p}
    deps = read_deps(out)
    if deps is None:
        deps = []
        for root, dirs, files in os.walk(os.path.realpath(rem.entry.parent)):
            dirs[:] = [d for d in dirs if d not in ("node_modules", ".git", ".review") and not d.startswith(".")]
            deps += [os.path.join(root, f) for f in files
                     if f.endswith(SOURCE_EXT) and f not in ("review.json", "package.json", "package-lock.json")]
    newest, which, found = 0, None, 0
    for full in deps:
        if skip and _key(full) in skip:
            continue
        try:
            m = os.stat(full).st_mtime_ns
        except OSError:
            continue  # deleted: `found` drops, which the watcher sees; the rebuild says what broke
        found += 1
        if m > newest:
            newest, which = m, full
    return newest, which, found


def source_stamp(rem: Remotion, out: Path | None = None, ignore=()) -> tuple[int, int]:
    """What the watcher compares: the newest mtime and how many sources exist, so a deletion is a change too."""
    stamp, _, found = scan(rem, out, ignore)
    return stamp, found
