from __future__ import annotations

import asyncio
import webbrowser
from datetime import datetime
from nicegui import ui, Client

from core.i18n import t
from desktop.theme import apply_global_styles
from desktop.network import network
from desktop.pages.dm_display import push_content, display_client_count

# Port must match ui.run(port=...) in main.py
_APP_PORT = 8080

_RENDER_URL_PLACEHOLDER = "wss://your-app.onrender.com/ws"


@ui.page("/tables")
async def tables_page(client: Client) -> None:
    apply_global_styles()
    ui.query("body").style("margin: 0;")

    # ── Header ────────────────────────────────────────────────────────────────

    with ui.row().classes("w-full items-center justify-between").style(
        "padding: 8px 16px 8px 8px; border-bottom: 1px solid #2a2a2a;"
    ):
        with ui.row().classes("items-center gap-2"):
            ui.button(icon="arrow_back", on_click=lambda: ui.navigate.to("/")).props(
                "flat round"
            ).style("color: white;")
            ui.label(t("tables")).classes("cinzel").style(
                "font-size: 24px; font-weight: bold; color: #cc2222;"
            )

        status_dot = ui.label("●  disconnected").style(
            "color: #555; font-size: 12px; font-style: italic;"
        )

    # ── Main layout ───────────────────────────────────────────────────────────

    with ui.column().style("flex: 1; padding: 16px; gap: 16px; min-height: 0;"):

        # ── Connection card ───────────────────────────────────────────────────

        conn_card = ui.element("div").classes("dnd-card").style("padding: 16px;")
        with conn_card:
            ui.label("Session").style(
                "color: #888; font-size: 11px; font-weight: bold; letter-spacing: 0.1em; margin-bottom: 10px;"
            )
            with ui.row().classes("items-center gap-3 w-full").style("flex-wrap: wrap;"):
                url_input = ui.input(
                    placeholder=_RENDER_URL_PLACEHOLDER,
                    value=_RENDER_URL_PLACEHOLDER,
                ).style(
                    "background: #1e1e1e; color: white; border: 1px solid #333;"
                    "border-radius: 6px; padding: 6px 10px; font-size: 13px; flex: 1; min-width: 220px;"
                ).props("outlined dense")

                name_input = ui.input(placeholder="Your name").style(
                    "background: #1e1e1e; color: white; border: 1px solid #333;"
                    "border-radius: 6px; padding: 6px 10px; font-size: 13px; width: 150px;"
                ).props("outlined dense")

                connect_btn = ui.button("Connect", on_click=lambda: asyncio.create_task(
                    _do_connect(url_input.value, name_input.value)
                )).classes("dnd-btn").style("padding: 6px 18px;")

        # ── DM Display card ──────────────────────────────────────────────────────
        # Desktop / DM only — NOT COMPATIBLE WITH MOBILE.

        with ui.element("div").classes("dnd-card").style("padding: 16px;"):
            with ui.row().classes("w-full items-center justify-between").style("margin-bottom: 12px;"):
                ui.label("DM Display").style(
                    "color: #888; font-size: 11px; font-weight: bold; letter-spacing: 0.1em;"
                )
                display_count_label = ui.label(f"{display_client_count()} window(s) open").style(
                    "color: #444; font-size: 11px; font-style: italic;"
                )
                ui.button(
                    "Open Display Window",
                    on_click=lambda: webbrowser.open(f"http://127.0.0.1:{_APP_PORT}/dm_display"),
                ).classes("dnd-btn").style("font-size: 11px; padding: 4px 12px;")

            with ui.column().style("gap: 8px; width: 100%;"):
                display_text_input = ui.input(placeholder="Text to display…").style(
                    "background: #1e1e1e; color: white; border: 1px solid #333;"
                    "border-radius: 6px; padding: 6px 10px; font-size: 13px; width: 100%;"
                ).props("outlined dense")

                display_image_input = ui.input(placeholder="Image URL (optional)…").style(
                    "background: #1e1e1e; color: white; border: 1px solid #333;"
                    "border-radius: 6px; padding: 6px 10px; font-size: 13px; width: 100%;"
                ).props("outlined dense")

                display_caption_input = ui.input(placeholder="Image caption (optional)…").style(
                    "background: #1e1e1e; color: white; border: 1px solid #333;"
                    "border-radius: 6px; padding: 6px 10px; font-size: 13px; width: 100%;"
                ).props("outlined dense")

            ui.element("div").style("height: 8px;")

            with ui.row().style("gap: 8px; flex-wrap: wrap;"):
                async def _push_display() -> None:
                    text = display_text_input.value.strip()
                    url  = display_image_input.value.strip()
                    cap  = display_caption_input.value.strip()
                    if text and url:
                        await push_content({"type": "both", "text": text, "url": url, "caption": cap})
                    elif url:
                        await push_content({"type": "image", "url": url, "caption": cap})
                    elif text:
                        await push_content({"type": "text", "text": text})
                    display_count_label.text = f"{display_client_count()} window(s) open"

                async def _clear_display() -> None:
                    await push_content({"type": "clear"})

                ui.button("Push", on_click=_push_display).classes("dnd-btn").style("padding: 6px 20px;")
                ui.button("Clear", on_click=_clear_display).classes("dnd-btn-ghost").style(
                    "padding: 6px 16px; color: #666;"
                )

        # ── Recipients row (shown when connected) ─────────────────────────────

        recipients_row = ui.element("div").style(
            "display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 8px 0;"
        )
        recipients_row.set_visibility(False)

        @ui.refreshable
        def recipient_chips() -> None:
            recipients_row.clear()
            with recipients_row:
                ui.label("To:").style("color: #888; font-size: 12px; flex-shrink: 0;")
                for c in network.available_clients:
                    selected = c in network.recipients
                    chip = ui.element("div").style(
                        f"padding: 4px 10px; border-radius: 12px; cursor: pointer; font-size: 12px;"
                        f"border: 1px solid {'#cc2222' if selected else '#333'};"
                        f"background: {'#2a0000' if selected else '#1e1e1e'};"
                        f"color: {'white' if selected else '#888'};"
                    ).on("click", lambda _, name=c: _toggle_recipient(name, recipient_chips))
                    with chip:
                        ui.label(f"{'✓ ' if selected else ''}{c}")
                if not network.available_clients:
                    ui.label("No other players connected.").style("color: #555; font-size: 12px; font-style: italic;")
                if not network.recipients:
                    ui.label("(broadcast to all)").style("color: #444; font-size: 11px; font-style: italic;")

        # ── Message log ───────────────────────────────────────────────────────

        log_scroll = ui.scroll_area().style(
            "flex: 1; min-height: 200px; background: #0a0a0a;"
            "border: 1px solid #1e1e1e; border-radius: 6px; padding: 8px;"
        )
        with log_scroll:
            log_col = ui.column().style("gap: 4px; width: 100%;")

        # Replay any messages already in the log (e.g. navigated away and back)
        with log_col:
            for msg in network.messages:
                _append_message_widget(msg)

        # ── Compose row ───────────────────────────────────────────────────────

        compose_row = ui.row().classes("w-full items-center gap-3").style("flex-shrink: 0;")
        compose_row.set_visibility(False)
        with compose_row:
            msg_input = ui.input(placeholder="Message…").style(
                "background: #1e1e1e; color: white; border: 1px solid #333;"
                "border-radius: 6px; padding: 6px 10px; font-size: 13px; flex: 1;"
            ).props("outlined dense")
            msg_input.on("keydown.enter", lambda: asyncio.create_task(_send(msg_input)))

            ui.button("Send", on_click=lambda: asyncio.create_task(_send(msg_input))).classes(
                "dnd-btn"
            ).style("padding: 6px 20px;")

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _set_connected(yes: bool) -> None:
        if yes:
            status_dot.text = f"●  {network.name}"
            status_dot.style("color: #44cc44; font-size: 12px; font-style: italic;")
        else:
            status_dot.text = "●  disconnected"
            status_dot.style("color: #555; font-size: 12px; font-style: italic;")
        recipients_row.set_visibility(yes)
        compose_row.set_visibility(yes)
        connect_btn.text = "Disconnect" if yes else "Connect"

    async def _do_connect(url: str, name: str) -> None:
        if network.connected:
            await network.disconnect()
            _set_connected(False)
            recipient_chips.refresh()
            return

        name = name.strip() or "Player"
        ui.notify(f"Connecting as {name}…", type="info")
        err = await network.connect(url, name)
        if err:
            ui.notify(f"Connection failed: {err}", type="negative")
            return
        _set_connected(True)
        ui.notify("Connected!", type="positive")

    async def _send(inp: ui.input) -> None:
        content = inp.value
        if not content.strip():
            return
        inp.value = ""
        await network.send_chat(content)

    def _on_message(msg: dict) -> None:
        with log_col:
            _append_message_widget(msg)
        log_scroll.scroll_to(percent=1.0)

    def _on_client_list(clients: list[str]) -> None:
        recipient_chips.refresh()

    # Register live callbacks for this page visit
    network.on_message = _on_message
    network.on_client_list = _on_client_list

    # Sync initial state if already connected
    if network.connected:
        _set_connected(True)
        recipient_chips.refresh()


def _toggle_recipient(name: str, refresh_fn) -> None:
    if name in network.recipients:
        network.recipients.discard(name)
    else:
        network.recipients.add(name)
    refresh_fn.refresh()


def _append_message_widget(msg: dict) -> None:
    msg_type = msg.get("type")
    sent = msg.get("_sent", False)

    if msg_type == "system":
        ui.label(f"◦  {msg.get('content', '')}").style(
            "color: #555; font-size: 11px; font-style: italic; padding: 2px 0;"
        )
        return

    if msg_type == "chat":
        sender = msg.get("from", "?")
        to_list: list[str] = msg.get("to", [])
        content = msg.get("content", "")
        ts = msg.get("timestamp", "")
        to_str = " → " + ", ".join(to_list) if to_list else " → all"

        with ui.element("div").style(
            "padding: 4px 8px; border-radius: 4px; margin: 1px 0;"
            + ("background: #0d1a0d;" if not sent else "background: #1a0d0d;")
        ):
            with ui.row().style("gap: 6px; align-items: baseline;"):
                ui.label(ts).style("color: #444; font-size: 10px; flex-shrink: 0;")
                ui.label(f"{sender}{to_str}").style(
                    "color: #cc2222; font-size: 12px; font-weight: bold; flex-shrink: 0;"
                )
                ui.label(content).style("color: #dddddd; font-size: 13px;")
