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
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from server.manager import ConnectionManager

manager = ConnectionManager()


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


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    name: str | None = None

    try:
        # First message must identify the client.
        data = await ws.receive_json()
        if data.get("type") != "identify" or not data.get("name", "").strip():
            await ws.send_json({"type": "error", "content": "First message must be {type: identify, name: <str>}"})
            await ws.close()
            return

        name = data["name"].strip()
        if not await manager.register(name, ws):
            await ws.send_json({"type": "error", "content": f"Name '{name}' is already taken."})
            await ws.close()
            return

        while True:
            msg = await ws.receive_json()
            msg_type = msg.get("type")

            if msg_type == "pong":
                pass  # keepalive response, nothing to do

            elif msg_type == "chat":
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
