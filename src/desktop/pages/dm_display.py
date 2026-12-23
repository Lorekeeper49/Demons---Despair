"""
DM Display window — a second browser window the DM can put on a projector or
second monitor. Content is pushed from the Tables operation window in real time.

NOT COMPATIBLE WITH MOBILE — this page is desktop / DM only.
Mobile builds should exclude this module entirely.
"""
from __future__ import annotations

import html
import os
import webbrowser

from nicegui import Client, app, ui

from desktop.theme import apply_global_styles

# ── Shared push state ─────────────────────────────────────────────────────────
# The open display windows by client id. push_content() redraws all of them. _current holds the last
# pushed payload so a freshly opened window shows it immediately rather than starting blank.

_windows: dict[str, tuple[Client, ui.element]] = {}
_current: dict = {"type": "clear"}


async def push_content(content: dict) -> None:
    """
    Push display content to every open display window.
    Called from the Tables and DM Operator screens.

    content shapes:
        {"type": "clear"}
        {"type": "text",  "text": str}
        {"type": "image", "url": str, "caption": str}
        {"type": "both",  "text": str, "url": str, "caption": str}
    """
    global _current
    _current = content
    for _, wrapper in list(_windows.values()):
        _render(wrapper, content)


async def push_fields(text: str | None, url: str | None, caption: str | None = "") -> None:
    """Push what's typed in the text / image / caption fields, saying so if there's nothing to push or
    nowhere for it to show."""
    text, url, caption = ((value or "").strip() for value in (text, url, caption))
    if text and url:
        content = {"type": "both", "text": text, "url": url, "caption": caption}
    elif url:
        content = {"type": "image", "url": url, "caption": caption}
    elif text:
        content = {"type": "text", "text": text}
    else:
        ui.notify("Type some text or an image address to show first.", type="warning")
        return
    await push_content(content)
    if not display_client_count():
        ui.notify("No display window is open: it'll show this once you open one.", type="info")


def display_client_count() -> int:
    return sum(client.has_socket_connection for client, _ in _windows.values())


def open_display_window() -> None:
    """Open the display in a browser window of its own."""
    if app.native.main_window is not None:  # the desktop window can't open tabs: use the real browser
        webbrowser.open(f"http://127.0.0.1:{os.environ.get('PORT', 8080)}/dm_display")
    else:
        ui.navigate.to("/dm_display", new_tab=True)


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

    # Kept until the window is really gone (not just reconnecting), and show what's on now.
    _windows[client.id] = (client, content_wrapper)
    client.on_delete(lambda: _windows.pop(client.id, None))
    _render(content_wrapper, _current)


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
            _image_block(content.get("url", ""), content.get("caption", ""))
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
    # A plain <img>: Quasar's image has no size of its own in this centred column, so it showed nothing.
    ui.element("img").props(f'src="{html.escape(url)}"').style(
        "max-width: 90vw; max-height: 80vh; min-height: 0; object-fit: contain;"
    )
    if caption:
        ui.label(caption).style(
            "color: #aaa; font-size: 18px; margin-top: 16px; text-align: center;"
        )
