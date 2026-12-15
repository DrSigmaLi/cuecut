"""The hub protocol, version 1 (docs/HUB.md): what `cuecut hub` answers for the page's tabs, and the provider that
can add to it.

Built from the register's rows (hub.Hub.listing): Tasks from each folder's round, Pages from the folders, Resources
from this machine. Progress, the detail panel, documents and actions come only from a provider named in the home
config (`"hub": {"provider": "module:attr"}` or `"path/to/file.py:attr"`), which runs in this process like a hook.

Since 0.3.0 a provider may also run its own background work (`start()` when the hub starts, `stop()` when it ends),
answer any request the hub does not answer itself (`http(request)`), and add labels and defaults to the manifest
(`manifest()`). In the home config, `"changes": "local"` refuses every POST from another device, and
`"local_resources": false` leaves the built-in card of this machine out of Resources.

A provider may also hand over answers it has prepared ahead of time (`raw(name)`: the bytes, a version and
optionally the gzip, sent as they are), say when they change (`versions()`, behind GET /hub/api/stream) and give
the Tasks tab's count on its own (`summary()`).
"""
from __future__ import annotations

import ctypes
import hashlib
import importlib
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import hooks

PROTOCOL = 1
KIND = {"video": {"en": "Video", "zh": "视频"}, "audio": {"en": "Audio", "zh": "音频"},
        "text": {"en": "Text", "zh": "文稿"}, "remotion": {"en": "Remotion", "zh": "Remotion"},
        "board": {"en": "Board", "zh": "画面板"}}


def zh(en: str, zh_: str) -> dict:
    return {"en": en, "zh": zh_}


# ---------------------------------------------------------------- provider
_provider = {"spec": None, "obj": None, "error": "", "started": False}
_plock = threading.Lock()


def hub_config() -> dict:
    """The "hub" object of the home config ({} when there is none)."""
    try:
        cfg = hooks.home_config()
    except Exception:  # noqa: BLE001  a broken home config must not take the hub down
        return {}
    v = cfg.get("hub") if isinstance(cfg, dict) else None
    return v if isinstance(v, dict) else {}


def provider():
    """The configured provider object, loaded once per spec; None when there is none or it failed (the error is kept
    in provider_error())."""
    spec = hub_config().get("provider")
    with _plock:
        if spec == _provider["spec"]:
            return _provider["obj"]
        old, started = _provider["obj"], _provider["started"]
        obj = _load(spec)
    if started:  # the home config named another provider while the hub runs
        _lifecycle(old, "stop")
        _lifecycle(obj, "start")
    return obj


def _load(spec) -> object | None:
    """Load the provider `spec` names into _provider (the caller holds _plock)."""
    _provider.update(spec=spec, obj=None, error="")
    if not spec:
        return None
    try:
        target, _, attr = str(spec).rpartition(":")
        if not target:
            raise ValueError('expected "module:attr" or "path/to/file.py:attr"')
        if target.endswith(".py") or os.sep in target or "/" in target:
            path = Path(os.path.expanduser(target)).resolve()
            m_spec = importlib.util.spec_from_file_location(f"cuecut_hub_provider_{abs(hash(path))}", path)
            mod = importlib.util.module_from_spec(m_spec)
            m_spec.loader.exec_module(mod)
        else:
            mod = importlib.import_module(target)
        obj = getattr(mod, attr)
        _provider["obj"] = obj() if isinstance(obj, type) else obj
    except Exception as e:  # noqa: BLE001
        _provider["error"] = f"hub provider {spec}: {type(e).__name__}: {e}"
        print(_provider["error"], file=sys.stderr)
    return _provider["obj"]


def _lifecycle(obj, name: str) -> None:
    """obj.<name>() when it has one; an error is printed, never raised: a provider that fails to start or stop does
    not take the hub down."""
    fn = getattr(obj, name, None) if obj is not None else None
    if callable(fn):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            print(f"hub provider {name}: {type(e).__name__}: {e}", file=sys.stderr)


def start() -> None:
    """Called once when the hub starts: load the provider now rather than on the first request, and call its
    start(). A provider the home config names later is started when it is loaded."""
    with _plock:
        _provider["started"] = True
    _lifecycle(provider(), "start")


def stop() -> None:
    """Called when the hub ends: the provider's stop()."""
    with _plock:
        started, obj = _provider["started"], _provider["obj"]
        _provider["started"] = False
    if started:
        _lifecycle(obj, "stop")


def provider_error() -> str:
    return _provider["error"]


def call(name: str, *args, default=None):
    """provider.<name>(*args), or default when there is no provider, no such method, or it raised."""
    p = provider()
    fn = getattr(p, name, None) if p is not None else None
    if not callable(fn):
        return default
    try:
        return fn(*args)
    except Exception as e:  # noqa: BLE001  one broken method never breaks the page
        print(f"hub provider {name}: {type(e).__name__}: {e}", file=sys.stderr)
        return default


# ---------------------------------------------------------------- routes
def changes_local() -> bool:
    """The home config's `"changes": "local"`: a POST is accepted from this machine only."""
    return hub_config().get("changes") == "local"


def manifest() -> dict:
    """The config's title and lang win over the provider's manifest(); the provider adds labels and defaults."""
    hc = hub_config()
    own = call("manifest", default=None)
    own = own if isinstance(own, dict) else {}
    out = {"protocol": PROTOCOL, "title": hc.get("title") or own.get("title") or "CueCut hub",
           "lang": hc.get("lang") or own.get("lang") or "",
           "tabs": (["flow"] if callable(getattr(provider(), "flow", None)) else []) + ["tasks", "progress", "pages", "resources"],
           "extra_tabs": call("extra_tabs", default=[]) or []}
    for k in ("labels", "defaults"):
        if isinstance(own.get(k), dict):
            out[k] = own[k]
    if provider_error():
        out["error"] = provider_error()
    return out


def _round_text(r: dict) -> dict:
    n = r.get("round")
    if r.get("turn") == "agent":
        return zh(f"round {n} handed back" + (", picked up" if r.get("taken") else ", not picked up yet"),
                  f"第 {n} 轮已交回 · " + ("agent 已接手" if r.get("taken") else "等 agent 接手"))
    if r.get("turn") == "wip":
        return zh(f"round {n} · in progress", f"第 {n} 轮 · 制作中")
    if r.get("turn") == "approved":
        return zh(f"round {n} approved", f"第 {n} 轮已通过")
    en, cn = "", ""
    if r.get("to_check"):
        en, cn = en + f" · {r['to_check']} to check", cn + f" · {r['to_check']} 条待确认"
    if r.get("open_choices"):
        en, cn = en + f" · {r['open_choices']} to pick", cn + f" · {r['open_choices']} 处待选"
    return zh(f"round {n} · your move{en}", f"第 {n} 轮 · 轮到你{cn}")


def tasks(rows: list[dict]) -> dict:
    """The register's folders by whose move it is, then whatever the provider adds."""
    buckets = {"todo": [], "doing": [], "done": []}
    for r in rows:
        rd = r.get("round")
        if not rd:
            continue
        b = "done" if r.get("done") else "todo" if r.get("needs_you") else "doing" if rd.get("turn") in ("agent", "wip") else None
        if not b:
            continue
        buckets[b].append({"group": "rounds", "label": r["title"], "sub": r.get("folder", ""), "text": _round_text(rd),
                           "ref": rd.get("message") or "", "open": f"/hub/open/{r['key']}",
                           "at": rd.get("approved") or rd.get("handed_back") or r.get("submitted") or ""})
    out = {"generated": time.time(), "computing": False, "groups": {}, "urgent": ["rounds"], "buckets": buckets}
    extra = call("tasks", default=None)
    if isinstance(extra, dict):
        for k in ("todo", "doing", "done"):
            buckets[k].extend((extra.get("buckets") or {}).get(k) or [])
        out["groups"].update(extra.get("groups") or {})
        out["urgent"] = list(dict.fromkeys(out["urgent"] + list(extra.get("urgent") or [])))
        for k in ("generated", "computing", "note", "error"):
            if k in extra:
                out[k] = extra[k]
        if isinstance(extra.get("group_order"), list):  # the To do 'By kind' order; the register's rounds lead
            out["group_order"] = list(dict.fromkeys(["rounds", *extra["group_order"]]))
    return out


def pages(rows: list[dict]) -> dict:
    out = []
    for r in rows:
        counts, rd = r.get("counts") or {}, r.get("round")
        lines = []
        if counts:
            lines.append({"text": zh(f"open {counts.get('open', 0)} · doing {counts.get('doing', 0)} · done "
                                     f"{counts.get('done', 0)}", f"待处理 {counts.get('open', 0)} · 处理中 "
                                     f"{counts.get('doing', 0)} · 已处理 {counts.get('done', 0)}"), "tone": "muted"})
        ch = r.get("choices")
        if ch and any(ch.values()):
            lines.append({"text": zh(f"choices: to pick {ch['open']} · picked {ch['picked']} · in the cut {ch['settled']}",
                                     f"候选：待选 {ch['open']} · 已选待套用 {ch['picked']} · 已用上 {ch['settled']}"),
                          "tone": "wait" if ch["open"] else "muted"})
        if rd:
            lines.append({"text": _round_text(rd), "tone": "wait" if r.get("needs_you") else "done" if r.get("done") else "muted"})
        for c in r.get("columns") or []:
            lines.append({"text": f"{c['label']}: {c['value']}", "tone": "muted"})
        if r.get("problem") or r.get("missing"):
            lines.append({"text": r.get("problem") or zh("folder missing", "文件夹不存在"), "tone": "bad"})
        chips = [{"text": zh("ready", "可审"), "tone": "done"} if r.get("ready") else {"text": zh("in progress", "制作中"), "tone": "wip"}]
        chips += [{"text": f"{k}: {v}", "tone": "muted"} for k, v in (r.get("meta") or {}).items()]
        out.append({"key": r["key"], "group": r["key"], "group_title": r["title"], "group_sub": r.get("folder", ""),
                    "title": KIND.get(r.get("kind"), r.get("kind") or "—"), "label": r.get("media") or "",
                    "when": r.get("submitted") or "", "filter": r.get("kind") or "", "chips": chips, "lines": lines,
                    "state": "running" if r.get("running") else "stopped",
                    "open": None if r.get("missing") else f"/hub/open/{r['key']}"})
    kinds = [k for k in KIND if any(p["filter"] == k for p in out)]
    filters = [{"key": k, "label": KIND[k]} for k in kinds]
    # the provider's own pages (since 0.3.1): rows of the same shape after the register's, opened and stopped
    # through open_page() and stop_page() below; a key the register holds stays the register's
    extra = call("pages", default=None)
    if isinstance(extra, list):
        extra = {"pages": extra}
    if isinstance(extra, dict):
        mine = {p["key"] for p in out}
        out += [p for p in extra.get("pages") or [] if isinstance(p, dict) and p.get("key") not in mine]
        seen = {f["key"] for f in filters}
        filters += [f for f in extra.get("filters") or [] if isinstance(f, dict) and f.get("key") not in seen]
    return {"pages": out, "filters": filters}


def open_page(key: str, request: dict) -> dict | None:
    """The provider's open_page(key, request) for a key the register does not hold, as one of
    {"location": url} (the hub redirects there), {"error": text} (503), or a response {status, headers, body}
    (for example a page saying it is starting); None when the provider does not know the key.

    The provider may answer {"url": "..."} (absolute, or a path on the hub), or {"port": n, "path": "/",
    "query": "..."} for a page served on this machine (the hub keeps the host name the browser used), or
    {"error": "..."}, or a full response like http()'s."""
    v = call("open_page", key, request, default=None)
    if not isinstance(v, dict):
        return None
    if v.get("url"):
        return {"location": str(v["url"])}
    if v.get("port"):
        try:
            port = int(v["port"])
        except (TypeError, ValueError):
            return {"error": f"the hub provider gave a bad port for {key}"}
        path, query = str(v.get("path") or "/"), str(v.get("query") or "").lstrip("?")
        return {"port": port, "path": path if path.startswith("/") else "/" + path, "query": query}
    if v.get("error"):
        return {"error": str(v["error"])}
    return _response(v)


def stop_page(key: str) -> dict | None:
    """The provider's stop_page(key) for a key the register does not hold: {state, error?}; None when the provider
    does not know the key."""
    v = call("stop_page", key, default=None)
    return v if isinstance(v, dict) else None


def resources() -> dict:
    cards = [] if hub_config().get("local_resources") is False else [local_card()]
    cards += [c for c in (call("resources", default=[]) or []) if isinstance(c, dict)]
    return {"cards": cards}


def item(id_: str) -> dict:
    v = call("item", id_, default=None)
    return v if isinstance(v, dict) else {"ok": False, "message": zh("No details for this item.", "这一项没有详情。")}


def doc(id_: str, name: str) -> dict:
    v = call("doc", id_, name, default=None)
    return v if isinstance(v, dict) else {"error": "no such document"}


def action(body: dict) -> dict:
    v = call("action", body, default=None)
    return v if isinstance(v, dict) else {"error": f"no handler for action {body.get('action')!r}"}


def http(request: dict) -> dict | None:
    """The provider's answer to a request the hub does not answer itself, as {status, headers, body} with body in
    bytes; None when there is no provider or no http(), when it declined (None), or when it raised.

    `request` is {method, path, query, headers, body, local}: path unquoted, query the raw query string, body the
    request's bytes (b"" for a GET), local true when the request comes from this machine. The provider answers
    {status (default 200), headers, body}, body as bytes, str (text/plain) or a dict or list (JSON)."""
    v = call("http", request, default=None)
    return _response(v) if isinstance(v, dict) else None


def _response(v: dict) -> dict:
    """A provider's {status, headers, body} as the hub sends it: body in bytes, a Content-Type for str and JSON."""
    body = v.get("body", b"")
    headers = {str(k): str(x) for k, x in (v.get("headers") or {}).items()}
    if isinstance(body, (dict, list)):
        body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers.setdefault("Content-Type", "application/json; charset=utf-8")
    elif isinstance(body, str):
        body = body.encode("utf-8")
        headers.setdefault("Content-Type", "text/plain; charset=utf-8")
    elif body is None:
        body = b""
    elif not isinstance(body, (bytes, bytearray)):
        print(f"hub provider: a body must be bytes, str, dict or list, not {type(body).__name__}", file=sys.stderr)
        return {"status": 500, "headers": {"Content-Type": "text/plain; charset=utf-8"},
                "body": b"the hub provider answered with a body of the wrong type\n"}
    try:
        status = int(v.get("status") or 200)
    except (TypeError, ValueError):
        status = 500
    return {"status": status, "headers": headers, "body": bytes(body)}


def progress() -> dict:
    v = call("progress", default=None)
    return v if isinstance(v, dict) else {}


# ---------------------------------------------------------------- prepared answers, the count, the change stream
RAW = ("tasks", "tasks.full", "flow", "flow.full", "progress", "pages", "summary")


def raw(name: str) -> dict | None:
    """The provider's prepared answer for one of RAW (docs/HUB.md "Prepared answers"), as {"body": bytes,
    "etag": str, "gzip": bytes or None}; None when it has no raw() or none for this name. The hub sends the bytes
    as they are, so a provider that prepares its answers ahead of time pays nothing per request."""
    v = call("raw", name, default=None)
    if not isinstance(v, dict) or not isinstance(v.get("body"), (bytes, bytearray)):
        return None
    body = bytes(v["body"])
    gz = v.get("gzip")
    return {"body": body, "etag": str(v.get("etag") or "") or hashlib.sha1(body).hexdigest()[:20],
            "gzip": bytes(gz) if isinstance(gz, (bytes, bytearray)) and gz else None}


def versions() -> dict | None:
    """The provider's versions(): {answer name: version text}, what GET /hub/api/stream reports when it changes.
    None when the provider has none; the hub then has no stream and the page asks on a timer."""
    v = call("versions", default=None)
    return {str(k): str(x) for k, x in v.items()} if isinstance(v, dict) else None


def summary(rows: list[dict]) -> dict:
    """What the page needs before it has read the task list: `todo`, the count on the Tasks tab (the to-dos of an
    urgent group), and the state of the count. The register's folders waiting for the reviewer, plus the provider's
    summary() when it has one; else counted from the whole task list."""
    own = sum(1 for r in rows if r.get("round") and r.get("needs_you") and not r.get("done"))
    extra = call("summary", default=None)
    if isinstance(extra, dict):
        return {**extra, "todo": own + int(extra.get("todo") or 0)}
    t = tasks(rows)
    urgent = set(t.get("urgent") or [])
    return {"todo": sum(1 for x in t["buckets"]["todo"] if x.get("group") in urgent),
            "generated": t.get("generated"), "computing": bool(t.get("computing")), "error": t.get("error") or ""}


def flow() -> dict:
    """The Overview tab: the provider's flow (docs/HUB.md "Overview"), or {} so the page hides the tab."""
    v = call("flow", default=None)
    return v if isinstance(v, dict) else {}


# ---------------------------------------------------------------- this machine
_cpu_prev: list = []


def cpu_percent() -> float | None:
    """CPU use since the previous call; None on the first call or where it cannot be read."""
    now = None
    try:
        if sys.platform == "win32":
            idle, kern, user = (ctypes.c_ulonglong() for _ in range(3))
            if ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user)):
                now = (idle.value, kern.value + user.value)
        elif Path("/proc/stat").is_file():
            f = [int(x) for x in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:]]
            now = (f[3] + (f[4] if len(f) > 4 else 0), sum(f))
    except (OSError, ValueError, AttributeError):
        now = None
    if now is None:
        return None
    prev = _cpu_prev[:] if _cpu_prev else None
    _cpu_prev[:] = now
    if not prev or now[1] == prev[1]:
        return None
    return round(100.0 * (1 - (now[0] - prev[0]) / (now[1] - prev[1])), 1)


def memory() -> tuple[int, int] | None:
    """(used, total) bytes, or None."""
    try:
        if sys.platform == "win32":
            class MEM(ctypes.Structure):
                _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            ("avail", ctypes.c_ulonglong), ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong),
                            ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("ae", ctypes.c_ulonglong)]
            m = MEM()
            m.len = ctypes.sizeof(MEM)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                return m.total - m.avail, m.total
        elif Path("/proc/meminfo").is_file():
            kv = {ln.split(":")[0]: int(ln.split()[1]) * 1024 for ln in Path("/proc/meminfo").read_text().splitlines() if ln.split()[1:]}
            return kv["MemTotal"] - kv.get("MemAvailable", kv.get("MemFree", 0)), kv["MemTotal"]
    except (OSError, ValueError, KeyError, AttributeError):
        pass
    return None


def disks() -> list[tuple[str, int, int]]:
    """[(name, free, total)] for the fixed drives (Windows) or the root and home file systems."""
    out = []
    if sys.platform == "win32":
        try:
            mask = ctypes.windll.kernel32.GetLogicalDrives()
            for i in range(26):
                if mask & (1 << i):
                    root = f"{chr(65 + i)}:\\"
                    if ctypes.windll.kernel32.GetDriveTypeW(root) == 3:  # DRIVE_FIXED
                        u = shutil.disk_usage(root)
                        if u.total < 2 ** 50:  # a cloud or virtual mount reports a placeholder size of 1 PiB or more
                            out.append((root[:2], u.free, u.total))
        except (OSError, AttributeError):
            pass
    else:
        seen = set()
        for p in ("/", str(Path.home())):
            try:
                st = os.stat(p).st_dev
                if st in seen:
                    continue
                seen.add(st)
                u = shutil.disk_usage(p)
                out.append((p, u.free, u.total))
            except OSError:
                pass
    return out


_gpu = {"at": 0.0, "value": []}


def gpus() -> list[dict]:
    """NVIDIA GPUs through nvidia-smi, read at most every 5 s; [] when it is not on the PATH."""
    if time.time() - _gpu["at"] < 5:
        return _gpu["value"]
    _gpu["at"] = time.time()
    exe = shutil.which("nvidia-smi")
    if not exe:
        _gpu["value"] = []
        return []
    try:
        res = subprocess.run([exe, "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3,
                             creationflags=0x08000000 if sys.platform == "win32" else 0)  # CREATE_NO_WINDOW
        rows = []
        for ln in res.stdout.strip().splitlines():
            name, util, used, total = [x.strip() for x in ln.split(",")]
            rows.append({"name": name, "util": float(util), "used": float(used), "total": float(total)})
        _gpu["value"] = rows
    except (OSError, ValueError, subprocess.SubprocessError):
        _gpu["value"] = []
    return _gpu["value"]


def _gb(b: float) -> str:
    return f"{b / 1073741824:.1f} GB" if b < 1e11 else f"{b / 1073741824:.0f} GB"


def local_card() -> dict:
    meters = []
    c = cpu_percent()
    meters.append({"label": "CPU", "frac": (c or 0) / 100, "text": "—" if c is None else f"{c}%"})
    m = memory()
    if m:
        meters.append({"label": zh("Memory", "内存"), "frac": m[0] / m[1], "text": f"{_gb(m[0])} / {_gb(m[1])}"})
    for name, free, total in disks():
        meters.append({"label": name, "frac": (total - free) / total if total else 0,
                       "text": zh(f"{_gb(free)} free", f"剩 {_gb(free)}")})
    for g in gpus():
        meters.append({"label": "GPU", "frac": g["util"] / 100, "text": f"{g['util']:.0f}%"})
        meters.append({"label": zh("VRAM", "显存"), "frac": g["used"] / g["total"] if g["total"] else 0,
                       "text": f"{g['used'] / 1024:.1f} / {g['total'] / 1024:.0f} GB"})
    sub = ", ".join(g["name"] for g in gpus())
    return {"title": socket.gethostname(), "sub": sub, "meters": meters}
