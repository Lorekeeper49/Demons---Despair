"""
Desktop-side WebSocket client — singleton that persists across page navigations.

Usage:
    from desktop.network import network

    err = await network.connect("wss://your-app.onrender.com/ws", name="DM")
    if err:
        ui.notify(err, type="negative")

    await network.send_chat("Hello!")
    await network.disconnect()

UI callbacks (set by the active page):
    network.on_client_list = lambda clients: refresh_ui()
    network.on_message     = lambda msg:     append_to_log(msg)
    network.on_status      = lambda up:      show_connected(up)

App-wide handlers (set once, whatever page is showing — see desktop/roll_calls.py):
    network.handlers["roll_request"] = lambda msg: ...
    network.watchers.append(lambda: ...)   # who's connected changed, or the connection went
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import Callable

_log = logging.getLogger(__name__)

_ANSWER_TIMEOUT = 10  # seconds the server gets to accept a name


class NetworkClient:
    def __init__(self) -> None:
        self.name: str = ""
        self.connected: bool = False
        self.available_clients: list[str] = []  # everyone else currently on the server
        self.recipients: set[str] = set()       # current send targets (empty = broadcast to all)
        self.messages: list[dict] = []           # full log for display

        # Replaced on each page visit so stale references don't accumulate.
        self.on_client_list: Callable[[list[str]], None] | None = None
        self.on_message: Callable[[dict], None] | None = None
        self.on_status: Callable[[bool], None] | None = None
        # Not tied to a page: message type -> handler, and who to tell when the connections change.
        self.handlers: dict[str, Callable[[dict], None]] = {}
        self.watchers: list[Callable[[], None]] = []

        self._ws = None
        self._listen_task: asyncio.Task | None = None

    # ── Connection lifecycle ──────────────────────────────────────────────────

    async def connect(self, url: str, name: str) -> str | None:
        """
        Connect to the game server. Returns an error string or None on success.
        Accepts both ws:// (local dev) and wss:// (Render / TLS) URLs.
        """
        import websockets  # type: ignore

        if self.connected:
            await self.disconnect()

        try:
            self._ws = await websockets.connect(url)
        except Exception as exc:
            return str(exc)

        self.name = name
        try:
            await self._ws.send(json.dumps({"type": "identify", "name": name}))
            # The server answers every accepted name with a message, and a refused one with an error.
            first = json.loads(await asyncio.wait_for(self._ws.recv(), _ANSWER_TIMEOUT))
        except Exception as exc:
            await self.disconnect()
            return str(exc) or "the server didn't answer"
        if first.get("type") == "error":
            await self.disconnect()
            return str(first.get("content"))

        self.connected = True
        self._handle(first)
        self._listen_task = asyncio.create_task(self._listen())
        return None

    async def disconnect(self) -> None:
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
        self.available_clients = []
        self.recipients.clear()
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

    @property
    def missing_recipients(self) -> list[str]:
        """Picked recipients who aren't connected (any more)."""
        return sorted(self.recipients - set(self.available_clients))

    async def send_chat(self, content: str) -> str | None:
        """Send to the picked recipients, or everyone if none are picked. Returns an error string or None."""
        if not content.strip():
            return None
        if self.missing_recipients:
            # Never fall back to sending a private message to whoever's left.
            return f"{', '.join(self.missing_recipients)} isn't connected"
        msg = {
            "type": "chat",
            "to": sorted(self.recipients),
            "content": content.strip(),
        }
        error = await self.send(msg)
        if error:
            return error
        # The server echoes a broadcast to everyone, the sender included (dropped in _handle); this is ours.
        msg = {**msg, "from": self.name, "timestamp": datetime.now().strftime("%H:%M"), "_sent": True}
        self._record(msg)
        self._call(self.on_message, msg)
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
            self.available_clients = []
            msg = {"type": "system", "content": "Lost connection to server."}
            self._record(msg)
            self._call(self.on_message, msg)
            self._connections_changed()

    def _handle(self, msg: dict) -> None:
        msg_type = msg.get("type")
        if msg_type == "client_list":
            self.available_clients = [c for c in msg.get("clients", []) if c != self.name]
            self._connections_changed()
        elif msg_type in ("chat", "system", "error"):
            if msg_type == "chat" and msg.get("from") == self.name:
                return  # our own broadcast coming back: send_chat already logged it
            if msg_type == "error":
                msg = {"type": "system", "content": f"Server: {msg.get('content')}"}
            self._record(msg)
            self._call(self.on_message, msg)
        elif msg_type in self.handlers:
            self._call(self.handlers[msg_type], msg)

    def _connections_changed(self) -> None:
        self._call(self.on_client_list, self.available_clients)
        self._call(self.on_status, self.connected)
        for watcher in self.watchers:
            self._call(watcher)

    def _record(self, msg: dict) -> None:
        self.messages.append(msg)

    @staticmethod
    def _call(callback: Callable | None, *args) -> None:
        """Run a callback; one that fails (a page that's gone, say) must not take the connection down."""
        if callback is None:
            return
        try:
            callback(*args)
        except Exception:
            _log.exception("a network callback failed")


# Singleton — imported by all pages that need network access.
network = NetworkClient()
