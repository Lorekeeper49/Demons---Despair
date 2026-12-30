"""
Demons & Despair game server — deployable to Render.com.

Local dev:
    py src/server/main.py

Render starts this via:
    python -m uvicorn server.main:app --host 0.0.0.0 --port $PORT
with PYTHONPATH=src so the `server` package resolves correctly.
"""
from __future__ import annotations

import asyncio
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

# Ensure src/ is on the import path when launched directly (py src/server/main.py)
sys.path.insert(0, str(Path(__file__).parent.parent))

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse

from server.join_page import JOIN_PAGE
from server.manager import ConnectionManager

manager = ConnectionManager()

# The DM calling for a player's roll, and the player's app answering (desktop/roll_calls.py).
ROLL_TYPES = ("roll_request", "roll_cancel", "roll_ack", "roll_result")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Send a keepalive ping every 30 s so Render's proxy doesn't close idle connections.
    task = asyncio.create_task(_keepalive_loop())
    yield
    task.cancel()


async def _keepalive_loop() -> None:
    while True:
        await asyncio.sleep(30)
        await manager.ping_all()


app = FastAPI(title="Demons & Despair Server", lifespan=lifespan)


@app.get("/")
async def health() -> dict:
    """Health check endpoint — Render pings this to verify the service is up."""
    return {"status": "ok", "clients": manager.client_names}


@app.get("/join", response_class=HTMLResponse)
async def join() -> str:
    """Where a table's QR code leads: opens the phone app with this server's address filled in."""
    return JOIN_PAGE


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    name: str | None = None

    try:
        # First message must identify the client.
        data = await ws.receive_json()
        if data.get("type") != "identify" or not str(data.get("name") or "").strip():
            await ws.send_json({"type": "error", "content": "First message must be {type: identify, name: <str>}"})
            await ws.close()
            return

        wanted = str(data["name"]).strip()
        refusal = await manager.register(wanted, ws, dm=data.get("role") == "dm")
        if refusal:
            await ws.send_json({"type": "error", "content": refusal})
            await ws.close()
            return
        name = wanted  # only now is it ours: the cleanup below must not remove whoever already has it

        while True:
            msg = await ws.receive_json()
            msg_type = msg.get("type")

            if msg_type == "pong":
                pass  # keepalive response, nothing to do

            elif msg_type == "chat":
                await manager.chat(name, msg)

            elif msg_type in ROLL_TYPES and msg.get("to"):  # never a broadcast: each is one person's roll
                await manager.route(name, msg)

            # Future types — add routing here and handle in desktop/network.py:
            # elif msg_type == "show_image":
            #     await manager.route(name, msg)
            # elif msg_type in ("lock_tab", "unlock_tab"):
            #     await manager.route(name, msg)

    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        if name:
            await manager.unregister(name)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8765))
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="info")
