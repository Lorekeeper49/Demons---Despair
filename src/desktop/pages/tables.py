from __future__ import annotations

from nicegui import ui

from core.i18n import t
from desktop.chat import chat_panel
from desktop.network import network
from desktop.pages.dm_display import push_content, push_fields, display_client_count, open_display_window

_RENDER_URL_PLACEHOLDER = "wss://your-app.onrender.com/ws"


async def tables_view() -> None:
    # Scrolls as a whole page, whatever the screen it was opened from left behind (see the creator).
    ui.query("body").style("margin: 0; overflow: auto;")
    ui.query(".q-page").style("display: block; height: auto;")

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

    with ui.column().style("width: 100%; flex: 1; padding: 16px; gap: 16px; min-height: 0;"):

        # ── Connection card ───────────────────────────────────────────────────

        conn_card = ui.element("div").classes("dnd-card").style("padding: 16px; width: 100%;")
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

                dm_box = ui.checkbox("I'm the DM", value=network.is_dm).props("dense size=sm color=red-9").style(
                    "color: #ccc; font-size: 13px;").tooltip("Marks you as the DM in everyone's list. A table has one.")

                connect_btn = ui.button("Connect", on_click=lambda: (
                    _do_connect(url_input.value, name_input.value, dm_box.value)
                )).classes("dnd-btn").style("padding: 6px 18px;")

        # ── DM Display card ──────────────────────────────────────────────────────
        # Desktop / DM only — NOT COMPATIBLE WITH MOBILE.

        with ui.element("div").classes("dnd-card").style("padding: 16px; width: 100%;"):
            with ui.row().classes("w-full items-center justify-between").style("margin-bottom: 12px;"):
                ui.label("DM Display").style(
                    "color: #888; font-size: 11px; font-weight: bold; letter-spacing: 0.1em;"
                )
                display_count_label = ui.label(f"{display_client_count()} window(s) open").style(
                    "color: #444; font-size: 11px; font-style: italic;"
                )
                ui.button(
                    "Open Display Window",
                    on_click=open_display_window,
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
                    await push_fields(display_text_input.value, display_image_input.value, display_caption_input.value)

                async def _clear_display() -> None:
                    await push_content({"type": "clear"})

                # Kept current: a window can be opened or closed at any time.
                ui.timer(2.0, lambda: display_count_label.set_text(f"{display_client_count()} window(s) open"))

                ui.button("Push", on_click=_push_display).classes("dnd-btn").style("padding: 6px 20px;")
                ui.button("Clear", on_click=_clear_display).classes("dnd-btn-ghost").style(
                    "padding: 6px 16px; color: #666;"
                )

        # ── Chat ──────────────────────────────────────────────────────────────

        with ui.element("div").classes("dnd-card").style("padding: 16px; width: 100%;"):
            ui.label("Chat").style(
                "color: #888; font-size: 11px; font-weight: bold; letter-spacing: 0.1em; margin-bottom: 10px;"
            )
            chat_panel("420px")

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _set_connected(yes: bool) -> None:
        if yes:
            status_dot.text = f"●  {network.name}{' (DM)' if network.is_dm else ''}"
            status_dot.style("color: #44cc44; font-size: 12px; font-style: italic;")
        else:
            status_dot.text = "●  disconnected"
            status_dot.style("color: #555; font-size: 12px; font-style: italic;")
        connect_btn.text = "Disconnect" if yes else "Connect"

    async def _do_connect(url: str, name: str, dm: bool) -> None:
        if network.connected:
            await network.disconnect()
            return

        name = (name or "").strip() or ("DM" if dm else "Player")
        ui.notify(f"Connecting as {name}…", type="info")
        connect_btn.disable()
        err = await network.connect(url.strip(), name, dm=dm)
        connect_btn.enable()
        if err:
            ui.notify(f"Connection failed: {err}", type="negative")
            return
        ui.notify("Connected!", type="positive")

    def _on_connections() -> None:
        if status_dot.is_deleted:
            network.watchers.remove(_on_connections)
        else:
            _set_connected(network.connected)

    network.watchers.append(_on_connections)
    _set_connected(network.connected)
