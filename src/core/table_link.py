"""A table's address in the forms people meet it in, and the link its QR code holds. Imports no UI.

The QR code on the DM's Tables screen is an ordinary web link to the game server's own page (`join_page`,
served by server/main.py), so any phone's camera can open it. That page's button is an `APP_SCHEME` link,
which opens the phone app with the address filled in (mobile/links.py). Nothing joins by itself: whoever
opened the link still types their name and presses Connect."""
from __future__ import annotations

import ipaddress
from urllib.parse import parse_qs, urlsplit

APP_SCHEME = "demonsanddespair"  # as in src/mobile/join_link.xml and the server's join page
_SCHEMES = {"ws": "ws", "http": "ws", "wss": "wss", "https": "wss"}


def table_address(text: str) -> str | None:
    """The ws(s):// address meant by `text`: that address itself, the server's web address, just its name
    ("my-table.onrender.com"), the join page or the app link. None if it's none of them."""
    text = text.strip()
    try:
        if text.lower().startswith(f"{APP_SCHEME}:"):
            text = parse_qs(urlsplit(text).query).get("table", [""])[0]
        if any(c.isspace() or not c.isprintable() for c in text):
            return None
        if "://" not in text:
            text = f"{'ws' if _is_local(urlsplit(f'//{text}').hostname) else 'wss'}://{text}"
        parts = urlsplit(text)
        scheme, port = _SCHEMES.get(parts.scheme), parts.port  # (.port raises for a bad one)
    except ValueError:
        return None
    if scheme is None or not parts.hostname:
        return None
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    path = parts.path.rstrip("/")
    return f"{scheme}://{host}{f':{port}' if port else ''}{'/ws' if path in ('', '/join') else path}"


def join_page(address: str, *, this_computer: str | None = None) -> str:
    """The web page to open on a phone to join the table at `address` (one from table_address).
    `this_computer` is this computer's address on its network, used in place of "localhost", which on a
    phone would mean the phone."""
    parts = urlsplit(address)
    netloc = parts.netloc
    if this_computer and _is_loopback(parts.hostname):
        netloc = this_computer + (f":{parts.port}" if parts.port else "")
    return f"{'https' if parts.scheme == 'wss' else 'http'}://{netloc}/join"


def _is_loopback(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


def _is_local(host: str | None) -> bool:
    """On this computer or the home network, where the server has no TLS."""
    if _is_loopback(host):
        return True
    try:
        return ipaddress.ip_address(host or "").is_private
    except ValueError:
        return False
