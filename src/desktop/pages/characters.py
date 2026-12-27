import asyncio
from pathlib import Path
from nicegui import ui

import desktop.state as state
from core.i18n import options, t
from core.characters import characters_from_json
from core.models import DemonCharacter, _animate_word
from core.store import characters, delete_character, ensure_loaded, save_characters
from desktop.exporting import export_all, export_one
from desktop.lifecycle import cancel_on_unmount


def _char_name(character: DemonCharacter) -> str:
    lang = options.get("language", "English")
    keys = list(character.names.keys())
    return character.names.get(lang, character.names[keys[0]] if keys else "—")


# Every card is the same size, so the grid can fill each column down to the window's bottom.
_CARD_WIDTH, _CARD_HEIGHT = 156, 156


async def characters_view() -> None:
    ui.query("body").style("margin: 0; overflow: hidden;")
    ui.query(".q-page").style("display: flex; flex-direction: column; height: 100vh;")

    err = ensure_loaded()
    if err:
        ui.notify(t("error_loading_characters"), type="negative")

    # open_add_dialog references grid_container by name; it's assigned below before any click fires
    def open_add_dialog() -> None:
        with ui.dialog() as add_dialog, ui.card().style(
            "background: #111111; border: 1px solid #333; min-width: 300px; padding: 20px;"
        ):
            ui.label(t("add_character")).classes("cinzel text-red-accent").style(
                "font-size: 18px; font-weight: bold; margin-bottom: 16px;"
            )

            def import_json() -> None:
                add_dialog.close()
                _pick_and_import(grid_container)

            def go_creator() -> None:
                add_dialog.close()
                ui.navigate.to("/character_creator")

            with ui.column().style("gap: 10px; width: 100%;"):
                _choice_btn("upload", t("import_from_file"), import_json)
                _choice_btn("edit_note", t("character_creator"), go_creator)

            ui.element("div").style("height: 8px;")
            ui.button(t("cancel"), on_click=add_dialog.close).classes("dnd-btn-ghost").style(
                "width: 100%; color: #888; font-size: 13px;"
            )

        add_dialog.open()

    # The whole screen is pinned to the window (the app shell around it lets its content grow and
    # shrinks it to fit, which left the card grid one card wide), so the grid gets a real width and height.
    with ui.element("div").style(
        "position: fixed; inset: 0; display: flex; flex-direction: column; padding: 16px 16px 0; background: #000;"
    ):
        # ── Top bar (pinned) ──────────────────────────────────────────────────────────

        with ui.row().classes("w-full items-center justify-between").style(
            "padding: 8px 16px; border-bottom: 1px solid #2a2a2a; flex-shrink: 0;"
        ):
            with ui.row().classes("items-center gap-2"):
                ui.button(icon="arrow_back", on_click=lambda: ui.navigate.to("/")).props(
                    "flat round"
                ).style("color: white;")
                with ui.row().classes("items-end gap-3"):
                    page_title = ui.label("CHARACTERS").classes("cinzel").style(
                        "font-size: 28px; color: #cc2222; font-weight: 900; letter-spacing: 0.1em;"
                    )
                    ui.label(t("characters")).style(
                        "font-size: 14px; color: rgba(255,0,0,0.4); margin-bottom: 3px;"
                    )

            with ui.row().classes("items-center").style("gap: 4px;"):
                ui.button(icon="download", on_click=lambda: export_all(list(characters))).props("flat round").style(
                    "color: white;"
                ).tooltip("Export every character to a folder (one .json each; Import reads them back)")
                ui.button(icon="person_add", on_click=open_add_dialog).props("flat round").style(
                    "color: white;"
                ).tooltip(t("add_character"))

        title_task = asyncio.create_task(_animate_word(page_title, "CHARACTERS", "OBJECTS", "CREATIONS", "HUMANOIDS", "BIPEDALS"))
        cancel_on_unmount(title_task)

        # ── Grid (scrollable middle) ──────────────────────────────────────────────────

        # A fixed height for the cards to fill: each column fills down to the bottom, then the next one
        # starts to its right (scrolling sideways once they pass the window's width).
        with ui.element("div").style("flex: 1 1 0; overflow: auto; padding: 16px; min-height: 0;"):
            grid_container = ui.element("div").style("height: 100%;")
            with grid_container:
                _rebuild_grid(grid_container)

        # ── Autosave warning (pinned to bottom) ───────────────────────────────────────

        ui.label(t("autosave_warning")).style(
            "flex-shrink: 0; margin: 0 -16px;"
            "color: rgba(255,255,255,0.2); font-size: 11px; font-style: italic;"
            "text-align: center; padding: 6px 16px;"
            "border-top: 1px solid #1a1a1a; background: #000;"
        )


def _choice_btn(icon_name: str, label: str, on_click) -> None:
    with ui.element("div").classes("dnd-card-dark").style(
        "padding: 14px 16px; cursor: pointer; display: flex; align-items: center; gap: 12px;"
    ).on("click", on_click):
        ui.icon(icon_name).style("color: white; font-size: 20px;")
        ui.label(label).style("color: white; font-size: 14px; font-weight: bold;")


def _rebuild_grid(container: ui.element) -> None:
    container.clear()
    with container:
        with ui.element("div").style(
            "display: grid; grid-auto-flow: column; height: 100%;"
            f"grid-template-rows: repeat(auto-fill, {_CARD_HEIGHT}px); grid-auto-columns: {_CARD_WIDTH}px;"
            "gap: 12px; align-content: start; justify-content: start;"
        ):
            for char in characters:
                _make_card(char, lambda: _rebuild_grid(container))


def _confirm_delete(character: DemonCharacter, on_deleted) -> None:
    """Ask before deleting: it can't be undone (only an exported .json brings it back)."""
    name = _char_name(character)
    battle = state.current_battle
    if battle is not None and not state.current_battle_is_test and any(
            c.character is character for c in battle.combatants):
        ui.notify(f"{name} is in the battle in progress: end it first.", type="warning")
        return

    with ui.dialog() as dialog, ui.card().style(
        "background: #111111; border: 1px solid #333; width: 460px; max-width: 95vw; padding: 20px;"
    ):
        ui.label(f"Delete {name}?").classes("cinzel text-red-accent").style("font-size: 18px; font-weight: bold;")
        ui.label("This removes them from the roster for good, and it can't be undone. To keep a copy, export "
                 "them first: Import brings an exported character back.").style(
            "color: #aaa; font-size: 13px; margin: 8px 0 16px;")

        def delete() -> None:
            dialog.close()
            try:
                delete_character(character)
            except ValueError as exc:
                ui.notify(str(exc), type="warning")
                return
            if state.selected_character is character:
                state.selected_character = None
            ui.notify(f"Deleted {name}", type="positive")
            on_deleted()

        with ui.row().style("gap: 8px; justify-content: flex-end; width: 100%;"):
            ui.button("Export first", icon="download", on_click=lambda: export_one(character, name)).classes(
                "dnd-btn-ghost").style("color: #888;")
            ui.button("Cancel", on_click=dialog.close).classes("dnd-btn-ghost").style("color: #888;")
            ui.button("Delete", icon="delete", on_click=delete).props("color=red")
    dialog.open()


def _make_card(character: DemonCharacter, on_deleted) -> None:
    def open_char():
        state.selected_character = character
        state.page_subroute = ""
        ui.navigate.to("/character_detail")

    with ui.element("div").classes("dnd-card").style(
        "padding: 12px 14px; cursor: pointer; display: flex; flex-direction: column; position: relative;"
        "align-items: center; justify-content: center; gap: 6px; transition: border-color 0.15s;"
    ).on("click", open_char).on(
        "mouseenter", lambda e: e.sender.style("border-color: #cc2222;")
    ).on(
        "mouseleave", lambda e: e.sender.style("border-color: #2a2a2a;")
    ):
        # Delete, in the card's corner; .stop keeps the click from also opening the sheet.
        ui.button(icon="delete", on_click=lambda: _confirm_delete(character, on_deleted)).props(
            "flat round dense size=sm color=grey-7"
        ).style("position: absolute; top: 4px; right: 4px;").on("click.stop", lambda: None).tooltip(
            "Delete this character")
        if getattr(character, "icon", None):
            ui.image(character.icon).style(
                "width: 64px; height: 64px; object-fit: cover; border-radius: 6px;"
            )
        else:
            with ui.element("div").style(
                "width: 64px; height: 64px; background: #1e1e1e; border-radius: 6px;"
                "display: flex; align-items: center; justify-content: center;"
            ):
                ui.icon("person").style("color: #555; font-size: 36px;")

        ui.label(_char_name(character)).style(
            "color: white; font-size: 13px; font-weight: bold;"
            "text-align: center; max-width: 126px;"
            "white-space: nowrap; overflow: hidden; text-overflow: ellipsis;"
        )
        ui.label(
            character.species + (f" / {character.secondary_species}" if character.secondary_species else "")
        ).style(
            "color: #888; font-size: 11px; font-style: italic; text-align: center;"
            "max-width: 126px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;"
        )
        if character.dead:
            ui.label("DEAD").style("color: #cc2222; font-size: 11px; font-weight: bold;")


def _pick_and_import(grid_container: ui.element) -> None:
    """Open a native file dialog and import a character JSON."""
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.askopenfilename(
            title=t("select_character_file"),
            filetypes=[("JSON files", "*.json")],
        )
        root.destroy()
    except Exception:
        ui.notify(t("error"), type="negative")
        return

    if not path:
        return

    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        ui.notify(f"{t('error')}: {exc}", type="negative")
        return
    # One character or a list of them; each registers and saves, like any new character.
    added, problems = characters_from_json(text, file_id=Path(path).stem)
    if added:
        _rebuild_grid(grid_container)
    for problem in problems:
        ui.notify(f"{t('error')}: {problem}", type="negative", multi_line=True)
