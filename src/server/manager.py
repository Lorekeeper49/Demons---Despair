"""
Connection manager for the Demons & Despair game server.

All messages are JSON dicts with a required "type" field.

Current message types (server → client):
  system      {"type": "system", "content": str}
  client_list {"type": "client_list", "clients": [str, ...], "dm": str | None}
  chat        {"type": "chat", "from": str, "to": [str], "content": str, "timestamp": str}
              "to" lists who gets it, and nobody else does; empty means everyone at the table
  roll_request {"type": "roll_request", "to": [player], "id": str, "request": {...}}   the DM asks for a roll
  roll_ack     {"type": "roll_ack",     "to": [dm], "id": str}                         that player's app has it
  roll_result  {"type": "roll_result",  "to": [dm], "id": str, "value": int}
  roll_cancel  {"type": "roll_cancel",  "to": [player], "id": str}
  sheets       {"type": "sheets",       "to": [dm], "characters": [...]}               the characters a player is using
  audio        {"type": "audio",        "to": [player], "kind": str, ...}             what the DM's playing
  audio_state  {"type": "audio_state",  "to": [dm], "state": str}                     whether a player hears it
               (core/table_audio.py; the files themselves are server/files.py's)
  upload_key   {"type": "upload_key", "key": str}   to the DM on joining: what their uploads must carry
  battle, battle_here, battle_ask, battle_do, battle_done, battle_end   the DM's battle on players' apps
               (core/table_battle.py has what's in them)
  sheet_change {"type": "sheet_change", "to": [player], "uid": str, "token": str, "changes": {...}}

Future message types (add routing in websocket_endpoint, handle in desktop/network.py):
  show_image  {"type": "show_image", "to": [...], "url": str, "title": str}
"""
from __future__ import annotations

import asyncio
import secrets
from datetime import datetime
from typing import TYPE_CHECKING

from server.files import FileStore

if TYPE_CHECKING:  # (only named in annotations)
    from fastapi import WebSocket

MAX_NAME = 40
# Passed on as they are, to the people they name and never to everyone: the DM calling for a player's roll and
# their app answering (desktop/roll_calls.py), the characters players bring (core/table_party.py), what the DM
# plays (core/table_audio.py) and the DM's battle (core/table_battle.py).
ROUTED_TYPES = ("roll_request", "roll_cancel", "roll_ack", "roll_result", "sheets", "sheet_change",
                "audio", "audio_state",
                "battle", "battle_here", "battle_ask", "battle_do", "battle_done", "battle_end")
MAX_CHAT = 2000  # as core/network.py's

class ConnectionManager:
    def __init__(self) -> None:
        # name → WebSocket
        self._clients: dict[str, WebSocket] = {}
        self._dm: str | None = None  # the one of them who's the DM
        self.files = FileStore()
        self.upload_key: str | None = None  # what the DM's uploads must carry
        self._lock = asyncio.Lock()

    @property
    def client_names(self) -> list[str]:
        return list(self._clients.keys())

    async def register(self, name: str, ws: WebSocket, *, dm: bool = False) -> str | None:
        """
        Register a named client. Returns why not, or None. A name must differ from everyone else's by
        more than capitals (people pick who a private message goes to by it), and there's one DM.
        Does NOT call ws.accept() — caller must do that first.
        """
        if len(name) > MAX_NAME or not name.isprintable():
            return f"A name can have up to {MAX_NAME} ordinary characters."
        async with self._lock:
            if any(name.casefold() == taken.casefold() for taken in self._clients):
                return f"Name '{name}' is already taken."
            if dm and self._dm is not None:
                return f"This table already has a DM: {self._dm}."
            self._clients[name] = ws
            if dm:
                self._dm, self.upload_key = name, secrets.token_urlsafe(32)
        await self._broadcast_system(f"{name} connected.")
        await self._broadcast_client_list()
        if dm:
            await self._send_one(name, {"type": "upload_key", "key": self.upload_key})
        return None

    async def unregister(self, name: str) -> None:
        async with self._lock:
            self._clients.pop(name, None)
            if self._dm == name:
                self._dm = self.upload_key = None
            if not self._clients:
                self.files.clear()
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

    async def chat(self, sender: str, msg: dict) -> None:
        """Deliver a chat message to exactly the people it names, or to everyone if it names nobody. One
        that isn't put right is refused, never guessed at: a guess could show it to the wrong people."""
        to, content = msg.get("to", []), msg.get("content")
        if not isinstance(to, list) or not all(isinstance(name, str) for name in to):
            problem = "that message didn't say properly who it's for, so nobody got it."
        elif not isinstance(content, str) or not content.strip() or len(content) > MAX_CHAT:
            problem = f"a message needs 1 to {MAX_CHAT} characters. Nobody got that one."
        else:
            to = list(dict.fromkeys(to))
            await self.route(sender, {"type": "chat", "to": to, "content": content})
            gone = [name for name in to if name not in self._clients]
            problem = f"{', '.join(gone)} had already left and didn't get your message." if gone else None
        if problem:
            await self._send_one(sender, {"type": "error", "content": problem})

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
            "dm": self._dm,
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
