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
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from typing import Callable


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
        except Exception as exc:
            await self.disconnect()
            return str(exc)

        self.connected = True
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

    # ── Sending ───────────────────────────────────────────────────────────────

    async def send_chat(self, content: str) -> None:
        if not self._ws or not content.strip():
            return
        msg = {
            "type": "chat",
            "to": list(self.recipients),
            "content": content.strip(),
        }
        await self._ws.send(json.dumps(msg))
        # Echo into own log immediately — the server forwards only, doesn't echo back.
        self._record({
            **msg,
            "from": self.name,
            "timestamp": datetime.now().strftime("%H:%M"),
            "_sent": True,
        })

    # ── Internal ──────────────────────────────────────────────────────────────

    async def _listen(self) -> None:
        try:
            async for raw in self._ws:
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue

                msg_type = msg.get("type")

                if msg_type == "ping":
                    # Application-level keepalive from the server; reply and move on.
                    try:
                        await self._ws.send(json.dumps({"type": "pong"}))
                    except Exception:
                        pass
                    continue

                if msg_type == "error":
                    self._dispatch({"type": "system", "content": f"Server: {msg.get('content')}"})
                    await self.disconnect()
                    return

                if msg_type == "client_list":
                    clients: list[str] = msg.get("clients", [])
                    self.available_clients = [c for c in clients if c != self.name]
                    self.recipients = {r for r in self.recipients if r in self.available_clients}
                    if self.on_client_list:
                        self.on_client_list(self.available_clients)
                    continue

                # chat / system / future types
                if msg_type in ("chat", "system"):
                    self._record(msg)
                self._dispatch(msg)

        except Exception:
            pass

        if self.connected:
            self.connected = False
            self._dispatch({"type": "system", "content": "Lost connection to server."})

    def _record(self, msg: dict) -> None:
        self.messages.append(msg)

    def _dispatch(self, msg: dict) -> None:
        if self.on_message:
            self.on_message(msg)


# Singleton — imported by all pages that need network access.
network = NetworkClient()
