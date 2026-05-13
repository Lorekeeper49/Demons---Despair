import flet as ft
import asyncio
import socket
import json
import platform
from modifiables import *

# ── Network constants ────────────────────────────────────────────────────────
LAN_PORT      = 45678
BROADCAST_ADDR = "255.255.255.255"
BUFFER_SIZE   = 4096


# ── UDP protocol ─────────────────────────────────────────────────────────────

class _LANProtocol(asyncio.DatagramProtocol):
    """Receives UDP datagrams and pushes decoded messages onto a queue."""

    def __init__(self, queue: asyncio.Queue):
        self._queue = queue

    def connection_made(self, transport):
        sock = transport.get_extra_info("socket")
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)

    def datagram_received(self, data: bytes, addr):
        try:
            msg = json.loads(data.decode("utf-8"))
            msg["_addr"] = addr[0]
            self._queue.put_nowait(msg)
        except Exception:
            pass

    def error_received(self, exc):
        pass


# ── Messenger ─────────────────────────────────────────────────────────────────

class LANMessenger:
    """Sends and receives JSON messages over UDP broadcast."""

    def __init__(self, username: str = None):
        self.username: str       = username or platform.node() or "Player"
        self._queue: asyncio.Queue = asyncio.Queue()
        self._transport           = None
        self._running             = False
        self.last_message         = None

    async def start(self):
        """Bind the UDP socket and mark as running. Call once."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(("", LAN_PORT))

        loop = asyncio.get_event_loop()
        self._transport, _ = await loop.create_datagram_endpoint(
            lambda: _LANProtocol(self._queue),
            sock=sock,
        )
        self._running = True

    def send(self, text: str):
        """Broadcast a message to every device on the LAN."""
        if not self._transport:
            return
        payload = json.dumps(
            {"sender": self.username, "text": text}, ensure_ascii=False
        ).encode("utf-8")
        self._transport.sendto(payload, (BROADCAST_ADDR, LAN_PORT))

    async def receive_loop(self, on_message):
        """Yield received messages to *on_message* until stop() is called."""
        while self._running:
            msg = await self._queue.get()
            if msg is None:          # shutdown sentinel
                break
            self.last_message = msg
            await on_message(msg)

    def stop(self):
        self._running = False
        self._queue.put_nowait(None) # unblock receive_loop
        if self._transport:
            self._transport.close()
            self._transport = None


# ── Screen ────────────────────────────────────────────────────────────────────

def TablesScreen(page: ft.Page):
    messenger = LANMessenger()

    # ── message list ──────────────────────────────────────────────────────────
    messages_col = ft.Column(
        scroll=ft.ScrollMode.AUTO,
        expand=True,
        spacing=2,
        auto_scroll=True,
    )

    def append_bubble(msg: dict):
        sender   = msg.get("sender", "?")
        text     = msg.get("text",   "")
        is_self  = sender == messenger.username

        messages_col.controls.append(
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text(sender, size=10, color="#888888", italic=True),
                        ft.Text(text,   size=13, color="white"),
                    ],
                    spacing=1,
                    tight=True,
                ),
                bgcolor="#2a1a1a" if is_self else "#1a1a2a",
                border_radius=8,
                padding=ft.padding.symmetric(horizontal=10, vertical=6),
                margin=ft.margin.only(
                    left=60 if is_self else 0,
                    right=0 if is_self else 60,
                ),
            )
        )
        page.update()

    # ── input row ─────────────────────────────────────────────────────────────
    chat_input = ft.TextField(
        hint_text=t("lan_message_hint"),
        expand=True,
        color="white",
        hint_style=ft.TextStyle(color="#555555"),
        border_color="#333333",
        focused_border_color="red",
        text_size=13,
        on_submit=lambda e: _send(e),
    )

    def _send(e=None):
        text = (chat_input.value or "").strip()
        if not text:
            return
        messenger.send(text)
        # Echo to own list immediately (our broadcast comes back too, but
        # this avoids the round-trip delay for the sender).
        append_bubble({"sender": messenger.username, "text": text})
        chat_input.value = ""
        chat_input.update()

    # ── username field ────────────────────────────────────────────────────────
    username_field = ft.TextField(
        value=messenger.username,
        label=t("lan_username"),
        color="white",
        label_style=ft.TextStyle(color="#888888"),
        border_color="#333333",
        focused_border_color="red",
        text_size=13,
        width=180,
        on_change=lambda e: setattr(messenger, "username", e.control.value),
    )

    # ── status indicator ──────────────────────────────────────────────────────
    status_text = ft.Text(t("lan_connecting"), color="#888888", size=11, italic=True)

    # ── navigation ────────────────────────────────────────────────────────────
    async def go_back(e):
        messenger.stop()
        page.go("/")

    # ── background tasks ──────────────────────────────────────────────────────
    async def _run():
        try:
            await messenger.start()
            status_text.value = t("lan_connected").format(port=LAN_PORT)
            status_text.color = "#66cc66"
            status_text.update()
            await messenger.receive_loop(append_bubble)
        except OSError as exc:
            status_text.value = t("lan_error").format(error=exc)
            status_text.color  = "red"
            status_text.update()

    page.run_task(_run)

    # ── layout ────────────────────────────────────────────────────────────────
    return ft.View(
        [
            # top bar
            ft.Row(
                [
                    ft.IconButton(
                        ft.Icons.ARROW_BACK,
                        on_click=go_back,
                        icon_color="white",
                        tooltip="Back",
                    ),
                    ft.Text(
                        t("tables"),
                        color="white",
                        size=18,
                        weight="bold",
                        font_family="Cinzel",
                        expand=True,
                    ),
                    username_field,
                ],
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            ft.Divider(color="#2a2a2a", height=1),
            # message area
            ft.Container(
                content=messages_col,
                expand=True,
                border=ft.border.all(1, "#1e1e1e"),
                border_radius=8,
                padding=8,
                bgcolor="#080808",
            ),
            ft.Container(height=6),
            # send row
            ft.Row(
                [
                    chat_input,
                    ft.IconButton(
                        ft.Icons.SEND_ROUNDED,
                        on_click=_send,
                        icon_color="red",
                        tooltip="Send",
                    ),
                ],
            ),
            # status line
            ft.Container(
                content=status_text,
                padding=ft.padding.only(left=4, bottom=2),
            ),
        ],
        "/tables",
        bgcolor="#000000",
        padding=ft.padding.all(16),
    )
