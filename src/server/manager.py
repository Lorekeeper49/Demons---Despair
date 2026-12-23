"""
Connection manager for the Demons & Despair game server.

All messages are JSON dicts with a required "type" field.

Current message types (server → client):
  system      {"type": "system", "content": str}
  client_list {"type": "client_list", "clients": [str, ...]}
  chat        {"type": "chat", "from": str, "to": [str], "content": str, "timestamp": str}
  roll_request {"type": "roll_request", "to": [player], "id": str, "request": {...}}   the DM asks for a roll
  roll_ack     {"type": "roll_ack",     "to": [dm], "id": str}                         that player's app has it
  roll_result  {"type": "roll_result",  "to": [dm], "id": str, "value": int}
  roll_cancel  {"type": "roll_cancel",  "to": [player], "id": str}

Future message types (add routing in websocket_endpoint, handle in desktop/network.py):
  show_image  {"type": "show_image", "to": [...], "url": str, "title": str}
  lock_tab    {"type": "lock_tab",   "to": [...], "character_id": str, "tab": str}
  unlock_tab  {"type": "unlock_tab", "to": [...], "character_id": str, "tab": str}
  play_sound  {"type": "play_sound", "to": [...], "src": str}
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from fastapi import WebSocket


class ConnectionManager:
    def __init__(self) -> None:
        # name → WebSocket
        self._clients: dict[str, WebSocket] = {}
        self._lock = asyncio.Lock()

    @property
    def client_names(self) -> list[str]:
        return list(self._clients.keys())

    async def register(self, name: str, ws: WebSocket) -> bool:
        """
        Register a named client. Returns False if name is already taken.
        Does NOT call ws.accept() — caller must do that first.
        """
        async with self._lock:
            if name in self._clients:
                return False
            self._clients[name] = ws
        await self._broadcast_system(f"{name} connected.")
        await self._broadcast_client_list()
        return True

    async def unregister(self, name: str) -> None:
        async with self._lock:
            self._clients.pop(name, None)
        await self._broadcast_system(f"{name} disconnected.")
        await self._broadcast_client_list()

    async def route(self, sender: str, msg: dict) -> None:
        """
        Route an outgoing message from sender to its recipients.
        If msg["to"] is empty or missing, broadcast to everyone.
        Stamps "from" and "timestamp" fields before delivery.
        """
        msg = {
            **msg,
            "from": sender,
            "timestamp": datetime.now().strftime("%H:%M"),
        }
        targets: list[str] = msg.get("to") or []
        if targets:
            await self._send_many(targets, msg)
        else:
            await self._broadcast(msg)

    # ── Internal helpers ──────────────────────────────────────────────────────

    async def _send_one(self, name: str, msg: dict) -> None:
        ws = self._clients.get(name)
        if ws:
            try:
                await ws.send_json(msg)
            except Exception:
                pass

    async def _send_many(self, names: list[str], msg: dict) -> None:
        await asyncio.gather(*[self._send_one(n, msg) for n in names])

    async def _broadcast(self, msg: dict) -> None:
        await self._send_many(list(self._clients), msg)

    async def _broadcast_system(self, content: str) -> None:
        await self._broadcast({"type": "system", "content": content})

    async def _broadcast_client_list(self) -> None:
        await self._broadcast({
            "type": "client_list",
            "clients": self.client_names,
        })

    async def ping_all(self) -> None:
        """Send an application-level ping to keep Render's proxy from closing idle connections."""
        dead: list[str] = []
        async with self._lock:
            targets = list(self._clients.items())
        for name, ws in targets:
            try:
                await ws.send_json({"type": "ping"})
            except Exception:
                dead.append(name)
        for name in dead:
            await self.unregister(name)
