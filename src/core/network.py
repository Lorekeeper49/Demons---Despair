"""
The connection to a table: this app's side of the game server (server/), used by the desktop and the
phone app alike. A singleton that persists across page navigations. Imports no UI.

Usage:
    from core.network import network

    err = await network.connect("wss://your-app.onrender.com/ws", name="Sam", dm=True)
    if err:
        ...  # a sentence saying why not

    await network.send_chat("Hello!")
    await network.disconnect()

Who a chat message goes to: everyone, unless someone's been unticked (`tick`, `tick_everyone`,
`is_ticked`). From then on it's only those ticked: someone who joins later isn't, so nothing meant for
a few can reach whoever turns up.

Handlers (set once, whatever page is showing — see desktop/roll_calls.py and desktop/chat.py):
    network.handlers["roll_request"] = lambda msg: ...
    network.message_watchers.append(lambda msg: ...)  # a line for the chat log
    network.watchers.append(lambda: ...)   # who's connected changed, or the connection went
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import ssl
import sys
import time
from datetime import datetime
from typing import Callable

from core.table_link import table_address

_log = logging.getLogger(__name__)
# Kivy logs everything at debug level, to a file too, and this library would put every message in it.
logging.getLogger("websockets").setLevel(logging.WARNING)

_ANSWER_TIMEOUT = 10  # seconds the server gets to accept a name
# A free Render server sleeps when nobody's on it, and takes about a minute to wake for whoever connects.
_WAKE_TIME = 120      # seconds to keep trying one that might be waking up
_WAKE_PAUSE = 3       # seconds between tries
_WAKING = (200, 429, 500, 502, 503, 504)  # what its host may answer meanwhile, in place of the server
_MAX_MESSAGE = 4 * 2 ** 20  # bytes in one message (a player's character sheets are the big ones)
MAX_CHAT = 2000       # characters in one chat message (the server refuses more)
_MAX_LOG = 500        # how many lines of chat are kept


def tls_context(url: str) -> ssl.SSLContext | None:
    """A phone's Python can't see the phone's own certificates, so wss:// and https:// there use certifi's."""
    if url.lower().startswith(("wss:", "https:")) and ("ANDROID_ARGUMENT" in os.environ or sys.platform == "ios"):
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    return None


def _tls(url: str) -> dict:
    context = tls_context(url)
    return {"ssl": context} if context else {}


async def _open(url: str):
    """Open the connection. A server on the internet (wss) that doesn't answer yet may be waking up, so
    that's tried again for a while; anything else wrong is raised at once."""
    import websockets

    waits = url.startswith("wss:")
    give_up = time.monotonic() + _WAKE_TIME
    while True:
        try:
            return await websockets.connect(url, open_timeout=60 if waits else 10, max_size=_MAX_MESSAGE,
                                            **_tls(url))
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            waking = isinstance(exc, TimeoutError) or status in _WAKING
            if not (waits and waking and time.monotonic() < give_up):
                raise
        await asyncio.sleep(_WAKE_PAUSE)


class NetworkClient:
    def __init__(self) -> None:
        self.name: str = ""
        self.url: str = ""                      # the address of the table we're at, or were last
        self.connected: bool = False
        self.at_table: bool = False             # joined one and haven't left (True while the connection's lost)
        self.available_clients: list[str] = []  # everyone else currently on the server
        self.dm: str | None = None              # which of the names at the table is the DM's, if one is
        self.is_dm: bool = False                # whether that's us
        self.messages: list[dict] = []          # the chat log
        self.unread: int = 0                    # messages from others since a chat was last on show
        # Who a message goes to: see tick().
        self.to_all: bool = True
        self.recipients: set[str] = set()       # who's ticked, when it isn't everyone
        self._unticked: set[str] = set()        # who was unticked by hand

        # message type -> handler, and who to tell of a new chat line and of a change in the connections.
        self.message_watchers: list[Callable[[dict], None]] = []
        self.handlers: dict[str, Callable[[dict], None]] = {}
        self.watchers: list[Callable[[], None]] = []

        self._ws = None
        self._listen_task: asyncio.Task | None = None

    # ── Connection lifecycle ──────────────────────────────────────────────────

    async def connect(self, url: str, name: str, *, dm: bool = False) -> str | None:
        """
        Connect to the game server. Returns an error string or None on success.
        `url` is anything core.table_link.table_address understands: ws:// (local dev), wss:// (Render /
        TLS), or the server's web address. A server that's asleep is given time to wake (_open).
        """
        try:
            import websockets  # type: ignore  # noqa: F401
        except ImportError:
            return "the 'websockets' package isn't installed for this Python"

        address = table_address(url)
        if address is None:
            return "that isn't a table's address. It looks like wss://your-app.onrender.com/ws"

        if self.connected:
            await self.disconnect()

        try:
            self._ws = await _open(address)
        except Exception as exc:
            return str(exc) or "the server didn't answer"

        self.name, self.is_dm = name, dm
        try:
            await self._ws.send(json.dumps({"type": "identify", "name": name, "role": "dm" if dm else "player"}))
            # The server answers every accepted name with a message, and a refused one with an error.
            first = json.loads(await asyncio.wait_for(self._ws.recv(), _ANSWER_TIMEOUT))
        except Exception as exc:
            await self._close()
            return str(exc) or "the server didn't answer"
        if first.get("type") == "error":
            await self._close()
            return str(first.get("content"))

        self.connected, self.at_table, self.url = True, True, address
        self._handle(first)
        self._listen_task = asyncio.create_task(self._listen())
        return None

    async def disconnect(self) -> None:
        """Leave the table. (Losing the connection, or not getting back in, keeps who was ticked: a
        private conversation mustn't go to everyone because of a dropped connection.)"""
        self.at_table = False
        await self._close()
        self.tick_everyone(True)

    async def _close(self) -> None:
        self.connected = False
        if self._listen_task:
            self._listen_task.cancel()
            self._listen_task = None
        if self._ws:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
        self.available_clients, self.dm = [], None
        self._connections_changed()

    # ── Sending ───────────────────────────────────────────────────────────────

    async def send(self, msg: dict) -> str | None:
        """Send any message. Returns an error string or None."""
        if not self._ws or not self.connected:
            return "not connected"
        try:
            await self._ws.send(json.dumps(msg))
        except Exception as exc:
            return str(exc) or "the connection is gone"
        return None

    def is_ticked(self, name: str) -> bool:
        return self.to_all or name in self.recipients

    def tick(self, name: str, on: bool) -> None:
        """Whether `name` gets what's sent next. Unticking anyone makes it only those still ticked, from
        now on; ticking everyone who was unticked again makes it everyone."""
        if self.to_all:
            if on:
                return
            self.to_all, self.recipients = False, set(self.available_clients)
        if on:
            self.recipients.add(name)
            self._unticked.discard(name)
        else:
            self.recipients.discard(name)
            self._unticked.add(name)
        if self.available_clients and not self._unticked and self.recipients >= set(self.available_clients):
            self.tick_everyone(True)
        else:
            self._connections_changed()

    def tick_everyone(self, on: bool) -> None:
        self.to_all, self.recipients = on, set()
        self._unticked = set() if on else set(self.available_clients)
        self._connections_changed()

    @property
    def missing_recipients(self) -> list[str]:
        """People ticked who aren't connected (any more)."""
        return sorted(self.recipients - set(self.available_clients))

    @property
    def people(self) -> list[str]:
        """Everyone else at the table, the DM first, and anyone ticked who's gone."""
        return sorted({*self.available_clients, *self.missing_recipients}, key=lambda n: (n != self.dm, n.casefold()))

    async def send_chat(self, content: str) -> str | None:
        """Send to whoever's ticked. Returns an error string or None."""
        content = content.strip()
        if not content:
            return None
        if len(content) > MAX_CHAT:
            return f"that's {len(content)} characters, and a message can have {MAX_CHAT}"
        if not self.connected:
            return "you're not at a table"
        if self.missing_recipients:
            # Never fall back to sending a private message to whoever's left.
            return f"{', '.join(self.missing_recipients)} isn't connected. Untick them to send it to the rest"
        if not self.available_clients:
            return "nobody else is at the table"
        if not self.to_all and not self.recipients:  # (to the server, no names means everyone)
            return "nobody's ticked. Tick who should get it"
        msg = {"type": "chat", "to": [] if self.to_all else sorted(self.recipients), "content": content}
        error = await self.send(msg)
        if error:
            return error
        # The server echoes a broadcast to everyone, the sender included (dropped in _handle); this is ours.
        msg = {**msg, "from": self.name, "timestamp": datetime.now().strftime("%H:%M"), "_sent": True}
        self._record(msg)
        return None

    # ── Internal ──────────────────────────────────────────────────────────────

    async def _listen(self) -> None:
        ws = self._ws
        try:
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if msg.get("type") == "ping":
                    # Application-level keepalive from the server; reply and move on.
                    await ws.send(json.dumps({"type": "pong"}))
                    continue
                self._handle(msg)
        except Exception as exc:
            _log.info("connection ended: %s", exc)

        if self.connected and self._ws is ws:
            self.connected = False
            self._ws = None
            self.available_clients, self.dm = [], None
            self._record({"type": "system", "content": "Lost connection to server."})
            self._connections_changed()

    def _handle(self, msg: dict) -> None:
        msg_type = msg.get("type")
        if msg_type == "client_list":
            self.available_clients = [c for c in msg.get("clients", []) if c != self.name]
            self.dm = msg.get("dm")
            self._connections_changed()
        elif msg_type in ("chat", "system", "error"):
            if msg_type == "chat" and msg.get("from") == self.name:
                return  # our own broadcast coming back: send_chat already logged it
            if msg_type == "error":
                msg = {"type": "system", "content": f"Server: {msg.get('content')}"}
            elif msg_type == "chat":
                self.unread += 1
            self._record(msg)
        elif msg_type in self.handlers:
            self._call(self.handlers[msg_type], msg)

    def _connections_changed(self) -> None:
        for watcher in list(self.watchers):
            self._call(watcher)

    def _record(self, msg: dict) -> None:
        self.messages.append(msg)
        del self.messages[:-_MAX_LOG]
        for watcher in list(self.message_watchers):
            self._call(watcher, msg)

    def addressed(self, msg: dict) -> str:
        """Who a chat message went to, in words: "everyone", or the names, us as "you"."""
        to = msg.get("to") or []
        return ", ".join("you" if name == self.name else str(name) for name in to) if to else "everyone"

    @staticmethod
    def _call(callback: Callable | None, *args) -> None:
        """Run a callback; one that fails (a page that's gone, say) must not take the connection down."""
        if callback is None:
            return
        try:
            callback(*args)
        except Exception:
            _log.exception("a network callback failed")


# Singleton — imported by everything that needs network access.
network = NetworkClient()
