"""
DM Display window — a second browser window the DM can put on a projector or
second monitor. Content is pushed from the Tables operation window in real time.

NOT COMPATIBLE WITH MOBILE — this page is desktop / DM only.
Mobile builds should exclude this module entirely.
"""
from __future__ import annotations

import asyncio
from nicegui import ui, Client

from desktop.theme import apply_global_styles

# ── Shared push state ─────────────────────────────────────────────────────────
# Each connected display client has a queue. push_content() feeds all of them.
# _current holds the last pushed payload so a freshly opened window shows it
# immediately rather than starting blank.

_queues: dict[str, asyncio.Queue] = {}
_current: dict = {"type": "clear"}


async def push_content(content: dict) -> None:
    """
    Push display content to every open display window.
    Called from the Tables operation window.

    content shapes:
        {"type": "clear"}
        {"type": "text",  "text": str}
        {"type": "image", "url": str, "caption": str}
        {"type": "both",  "text": str, "url": str, "caption": str}
    """
    global _current
    _current = content
    for q in list(_queues.values()):
        await q.put(content)


def display_client_count() -> int:
    return len(_queues)


# ── Page ──────────────────────────────────────────────────────────────────────

@ui.page("/dm_display")
async def dm_display_page(client: Client) -> None:
    """
    The display window itself.
    Designed to be opened in a browser, dragged to a secondary monitor,
    and put into full-screen mode (F11).
    """
    apply_global_styles()
    ui.query("body").style("margin: 0; overflow: hidden; background: #000;")

    # Full-screen container
    with ui.element("div").style(
        "position: fixed; inset: 0; display: flex; flex-direction: column;"
        "align-items: center; justify-content: center; background: #000;"
    ):
        content_wrapper = ui.element("div").style(
            "width: 100%; height: 100%; display: flex; flex-direction: column;"
            "align-items: center; justify-content: center; padding: 32px;"
        )

    # Subtle live indicator in top-right corner
    ui.label("● DISPLAY").style(
        "position: fixed; top: 8px; right: 12px;"
        "color: #333; font-size: 10px; letter-spacing: 0.15em; z-index: 10;"
    )

    # Register this client's queue and show current state
    q: asyncio.Queue = asyncio.Queue()
    _queues[client.id] = q
    _render(content_wrapper, _current)

    async def update_loop() -> None:
        while True:
            content = await q.get()
            _render(content_wrapper, content)

    asyncio.create_task(update_loop())

    async def on_disconnect() -> None:
        _queues.pop(client.id, None)

    client.on_disconnect(on_disconnect)


def _render(wrapper: ui.element, content: dict) -> None:
    """Clear the wrapper and rebuild it for the given content payload."""
    wrapper.clear()
    ctype = content.get("type", "clear")

    with wrapper:
        if ctype == "clear":
            pass  # just black

        elif ctype == "text":
            _text_block(content.get("text", ""))

        elif ctype == "image":
            _image_block(content.get("url", ""), content.get("caption", ""))

        elif ctype == "both":
            _image_block(content.get("url", ""), "")
            if content.get("text"):
                _text_block(content["text"], overlay=True)


def _text_block(text: str, overlay: bool = False) -> None:
    extra = (
        "position: absolute; bottom: 48px; left: 0; right: 0; text-align: center;"
        "background: rgba(0,0,0,0.65); padding: 20px 40px;"
        if overlay else
        "text-align: center; max-width: 80vw;"
    )
    ui.label(text).classes("cinzel").style(
        f"color: white; font-size: clamp(24px, 4vw, 64px);"
        f"font-weight: bold; line-height: 1.3; {extra}"
    )


def _image_block(url: str, caption: str) -> None:
    if not url:
        return
    ui.image(url).style(
        "max-width: 90vw; max-height: 85vh; object-fit: contain;"
    )
    if caption:
        ui.label(caption).style(
            "color: #aaa; font-size: 18px; margin-top: 16px; text-align: center;"
        )
