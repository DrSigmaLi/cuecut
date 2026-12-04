"""The request gate of both servers: who may talk to a page server or the hub.

Two checks, in this order, on every request (`admit`).

1. The request must come from the page itself, not from another website open in the same browser. Notes are
   instructions an agent acts on, so a foreign page must not be able to write one or read the review folder.
   - A loopback client must address the server as `localhost`, `*.localhost` or an IP address. A browser sends the
     name it was given in `Host`, so a website that points its own domain at 127.0.0.1 (DNS rebinding) is refused.
     Names listed in CUECUT_ALLOW_HOSTS (comma-separated) also pass, for a reverse proxy on this machine.
   - A request that changes something (anything but GET and HEAD) is refused when its `Origin` is not the address
     it was sent to, or when the browser marks it `Sec-Fetch-Site: cross-site`. Command-line clients send neither
     header and pass.

2. With --lan a server listens on every interface. Loopback clients always pass. Any other client must open the
   printed `?token=` link once; that sets a one-year cookie and redirects to the same URL without the token.
   Anything else gets 403. One token per user, kept in the CueCut home folder (see `home()`), so a device that
   opened one page at an address can open every page this machine serves at that address. The cookie belongs to
   that address, so a rebinding domain does not carry it.
"""
from __future__ import annotations

import hmac
import ipaddress
import os
import secrets
import socket
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlsplit

COOKIE = "cuecut"
READS = ("GET", "HEAD")


def home() -> Path:
    """Per-user state: CUECUT_HOME, else ~/.cuecut."""
    return Path(os.environ.get("CUECUT_HOME") or Path.home() / ".cuecut")


def token() -> str:
    f = home() / "lan_token"
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(secrets.token_urlsafe(18), encoding="ascii")
    return f.read_text(encoding="ascii").strip()


def addresses() -> list[str]:
    """This machine's non-loopback IPv4 addresses."""
    try:
        ips = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        ips = []
    return sorted({ip for ip in ips if not ip.startswith(("127.", "169.254."))})


def is_local(handler) -> bool:
    return handler.client_address[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1")


def _hostname(netloc: str) -> str:
    """'Example:8791' -> 'example', '[::1]:8791' -> '::1'; '' when it cannot be read."""
    try:
        return (urlsplit("//" + netloc.strip()).hostname or "").rstrip(".")
    except ValueError:
        return ""


def _is_ip(name: str) -> bool:
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


def allowed_hosts() -> set[str]:
    return {h.strip().lower() for h in os.environ.get("CUECUT_ALLOW_HOSTS", "").split(",") if h.strip()}


def foreign(handler) -> str | None:
    """Why this request does not come from the page itself, or None when it may."""
    host = handler.headers.get("Host") or ""
    name = _hostname(host)
    if host and is_local(handler) and not (_is_ip(name) or name == "localhost" or name.endswith(".localhost")
                                           or name in allowed_hosts()):
        return f"this server is not {name or host!r}: open it as localhost or by IP address " \
               "(CUECUT_ALLOW_HOSTS adds a name)"
    if handler.command not in READS:
        origin = handler.headers.get("Origin")
        if origin is not None and urlsplit(origin).netloc.lower() != host.strip().lower() \
                and _hostname(urlsplit(origin).netloc) not in allowed_hosts():
            return "a request that changes notes must come from the page itself, not from another site"
        if (handler.headers.get("Sec-Fetch-Site") or "").lower() == "cross-site":
            return "a request that changes notes must come from the page itself, not from another site"
    return None


def _refuse(handler, why: str) -> None:
    body = f"forbidden: {why}\n".encode("utf-8")
    handler.send_response(403)
    handler.send_header("Content-Type", "text/plain; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Connection", "close")  # the request body, if any, was not read
    handler.end_headers()
    handler.close_connection = True
    if handler.command != "HEAD":
        handler.wfile.write(body)


def admit(handler, tok: str | None) -> bool:
    """Call before dispatching. True = go on; False = this function already answered (302 or 403)."""
    why = foreign(handler)
    if why:
        _refuse(handler, why)
        return False
    if not tok or is_local(handler):
        return True
    url = urlparse(handler.path)
    query = parse_qsl(url.query, keep_blank_values=True)
    given = dict(query).get("token", "")
    if given and hmac.compare_digest(given, tok):
        rest = urlencode([(k, v) for k, v in query if k != "token"])
        handler.send_response(302)
        handler.send_header("Set-Cookie", f"{COOKIE}={tok}; Max-Age=31536000; Path=/; HttpOnly; SameSite=Lax")
        handler.send_header("Location", url.path + (f"?{rest}" if rest else ""))
        handler.send_header("Content-Length", "0")
        handler.end_headers()
        return False
    jar = SimpleCookie()
    try:
        jar.load(handler.headers.get("Cookie") or "")
    except Exception:
        pass
    if hmac.compare_digest(jar[COOKIE].value if COOKIE in jar else "", tok):
        return True
    _refuse(handler, "open the ?token= link the server printed at start, once per device")
    return False
