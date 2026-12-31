"""
DM operator screen — the DM's private control panel (not player-facing).

Grid layout:
    | manuscript | call a roll | video   | at the table | enemies  |
    |            |             |---------|              |          |
    |------------|             | display |--------------|----------|
    | music      |             |---------| party        | voice    |
    |            |             | sfx     |              | ambience |

Music/SFX/ambience/voice panels are fully wired to the existing desktop/audio.py
channels. Manuscript (docx/markdown) and video are simple file-pickers with a
basic viewer; both stay loaded while the DM is on another screen. "Call a Roll" is
desktop/roll_panel.py. "At the table" is there while this app is the DM of a table: the players and the
characters they're using (core/table_party.py's DMTable), who are only in the party once the DM adds them.
Without a table, the party is the DM's own party-side characters.
The display-selector panel reuses dm_display.py's push_content() — the same
mechanism tables.py's "DM Display" card uses.
"""
from pathlib import Path
from nicegui import ui, context

import desktop.state as state

from core.i18n import options, save_options, t
from core.audio import list_audio_files, resolve_audio
from core.battle_setup import display_name
from core.constants import CHARACTER_SHEET_TABS
from core.manuscript import load_manuscript
from core.music_song import load_song
from core.music_library import list_songs, remember_song
from core.party import party_d20_bonus, set_party_d20_bonus
from core.store import characters, ensure_loaded
from desktop.audio import (
    change_ambience, stop_ambience, set_ambience_volume,
    play_sfx,
    play_voice, stop_voice,
)
from desktop.music_player import (
    load_song as player_load_song,
    play_segment, toggle_pause, stop as player_stop, continue_to_segment,
    set_loop, stop_looping, set_volume, set_pitch, set_speed,
    peek_status, load_fraction, load_message, SongLoadSuperseded,
)
from desktop.pages.dm_display import push_content, push_fields, open_display_window
from desktop.roll_panel import roll_panel
from desktop.actions_editor import actions_editor
from desktop.forms_editor import forms_editor
from desktop.network import network
from desktop import table_audio
from desktop.table import open_sheet, table, watch


async def dm_operator_view() -> None:
    client = context.client
    ui.query("body").style("margin: 0; overflow: hidden;")
    ui.query(".q-page").style("display: flex; flex-direction: column; height: 100vh;")

    ensure_loaded()

    with ui.row().classes("w-full items-center").style(
        "padding: 8px 16px 8px 8px; gap: 4px; flex-shrink: 0;"
    ):
        ui.button(icon="arrow_back", on_click=lambda: ui.navigate.to("/")).props(
            "flat round"
        ).style("color: white;")
        ui.label(t("dm_operator")).classes("cinzel").style(
            "font-size: 22px; font-weight: bold; color: #cc2222;"
        )

    with ui.element("div").style(
        "flex: 1; min-height: 0; padding: 12px; display: grid;"
        "grid-template-columns: 1.5fr 1.8fr 0.95fr 1.6fr 1.15fr;"
        "grid-template-rows: minmax(0, 1.25fr) minmax(0, 1fr);"
        "gap: 12px;"
    ):
        column = "grid-row: 1 / span 2; min-height: 0; min-width: 0; gap: 12px; flex-wrap: nowrap;"
        _manuscript_panel(grid_style="grid-column: 1; grid-row: 1;")
        _music_panel(client, grid_style="grid-column: 1; grid-row: 2;")
        with _panel("Call a Roll", grid_style="grid-column: 2; grid-row: 1 / span 2;"):
            roll_panel()
        with ui.column().style(column):
            _video_panel(grid_style=_STACKED)
            _display_selector_panel(client, grid_style=_STACKED)
            _sfx_panel(client, grid_style=_STACKED)
        _people_column(_party_panels)
        with ui.column().style(column):
            _enemies_panel(grid_style=_STACKED + "flex-grow: 2;")
            _voice_panel(client, grid_style=_STACKED)
            _ambient_panel(client, grid_style=_STACKED)


# ── Shared helpers ───────────────────────────────────────────────────────────────

def _panel(title_text: str, *, grid_style: str) -> ui.column:
    col = ui.column().classes("dnd-card").style(
        f"padding: 10px 12px; gap: 8px; overflow: hidden auto; flex-wrap: nowrap; {grid_style} min-height: 0; min-width: 0;"
    )
    with col:
        ui.label(title_text.upper()).style(
            "color: #888; font-size: 10px; font-weight: bold; letter-spacing: 0.08em; flex-shrink: 0;"
        )
    return col


def _pick_file(title: str, filetypes: list[tuple[str, str]]) -> str | None:
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.askopenfilename(title=title, filetypes=filetypes)
        root.destroy()
    except Exception as exc:
        ui.notify(f"Couldn't open a file dialog: {exc}", type="negative")
        return None
    return path or None


def _track_picker(tracks: list[str]) -> dict:
    """A {"value": ...} box so the on_change closure below can mutate the selection."""
    return {"value": tracks[0] if tracks else None}


# ── Manuscript ────────────────────────────────────────────────────────────────────

def _manuscript_panel(*, grid_style: str) -> None:
    manuscript = state.manuscript
    with _panel("Manuscript", grid_style=grid_style):
        with ui.row().classes("items-center").style("gap: 8px; flex-shrink: 0; width: 100%; flex-wrap: nowrap;"):
            ui.button("Load manuscript…", on_click=lambda: _load_manuscript_clicked(show)).classes(
                "dnd-btn"
            ).style("font-size: 12px; padding: 4px 10px; flex-shrink: 0;")
            name_label = ui.label().style(
                "color: #888; font-size: 11px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;")

        # Where the DM was reading is remembered, to come back to after a battle.
        box = ui.element("div").style("flex: 1; min-height: 0; overflow-y: auto; width: 100%;").on(
            "scroll", lambda e: manuscript.__setitem__("scroll", e.args), throttle=0.3,
            js_handler="(e) => emit(e.target.scrollTop)")
        with box:
            content = ui.markdown().classes("manuscript").style("color: #ccc; font-size: 13px;")

    def show(scroll: float) -> None:
        content.set_content(manuscript["text"] or "*No manuscript loaded.*")
        name_label.set_text(manuscript["name"])
        ui.run_javascript(
            f"setTimeout(() => {{ const box = getHtmlElement({box.id}); if (box) box.scrollTop = {float(scroll)}; }}, 100)")

    show(manuscript["scroll"])


def _load_manuscript_clicked(show) -> None:
    path = _pick_file(
        "Select a manuscript file",
        [("Word / Markdown / Text", "*.docx *.md *.txt"), ("All files", "*.*")],
    )
    if not path:
        return
    try:
        text = load_manuscript(path)
    except Exception as exc:
        ui.notify(f"{t('error')}: {exc}", type="negative")
        return
    state.manuscript.update(text=text, name=Path(path).name, scroll=0)
    show(0)


# ── Video ─────────────────────────────────────────────────────────────────────────

def _video_panel(*, grid_style: str) -> None:
    with _panel("Video", grid_style=grid_style):
        ui.button("Load video…", on_click=lambda: _load_video_clicked(video_area)).classes(
            "dnd-btn"
        ).style("font-size: 12px; padding: 4px 10px; flex-shrink: 0; align-self: flex-start;")

        video_area = ui.column().style(
            "flex: 1; min-height: 0; width: 100%; align-items: center; justify-content: center;"
        )
        _show_video(video_area)


def _load_video_clicked(video_area: ui.column) -> None:
    path = _pick_file("Select a video file", [("Video files", "*.mp4 *.webm *.ogv"), ("All files", "*.*")])
    if not path:
        return
    state.video = path
    _show_video(video_area)


def _show_video(video_area: ui.column) -> None:
    video_area.clear()
    with video_area:
        if state.video is None or not Path(state.video).is_file():
            ui.label("No video loaded.").style("color: #555; font-style: italic; font-size: 12px;")
        else:
            ui.video(Path(state.video)).props("controls").style("width: 100%; max-height: 100%;")


# ── Voice clips ───────────────────────────────────────────────────────────────────

def _voice_panel(client, *, grid_style: str) -> None:
    with _panel("Voice Clips", grid_style=grid_style):
        files = list_audio_files("voicelines")
        if not files:
            ui.label("No voice clips found.").style("color: #555; font-style: italic; font-size: 12px;")
            return

        picked = _track_picker(files)
        ui.select(files, value=picked["value"], on_change=lambda e: picked.__setitem__("value", e.value)).style(
            "background: #1e1e1e; color: white; width: 100%;"
        ).props("dense outlined")

        subtitle_area = ui.column().style("width: 100%; flex: 1; min-height: 0; overflow-y: auto;")

        async def play() -> None:
            if picked["value"]:
                table_audio.dm.sound("voice", resolve_audio(picked["value"], "voicelines"))
                await play_voice(client, picked["value"], subtitle_area)

        async def stop() -> None:
            table_audio.dm.sound("voice", None)
            await stop_voice(client)

        with ui.row().style("gap: 8px;"):
            ui.button("Play", on_click=lambda: play()).classes("dnd-btn").style(
                "font-size: 12px; padding: 4px 12px;"
            )
            ui.button("Stop", on_click=lambda: stop()).classes("dnd-btn-ghost").style(
                "font-size: 12px; padding: 4px 12px; color: #666;"
            )


# ── Party / enemy roster ────────────────────────────────────────────────────────────

def _people_column(show) -> None:
    """One column of the grid, redrawn whenever someone at the table (or one of their characters) changes."""
    with ui.column().style("grid-row: 1 / span 2; min-height: 0; min-width: 0; gap: 12px; flex-wrap: nowrap;") as column:
        panels = ui.refreshable(show)
        panels()
    watch(table, column, panels.refresh)


_STACKED = "flex: 1; width: 100%;"
_LIST = "flex: 1; min-height: 0; overflow-y: auto; width: 100%; gap: 10px; flex-wrap: nowrap;"


def _party_panels() -> None:
    if table.active:
        _table_panel()
    _party_panel()


def _table_panel() -> None:
    """The players at the DM's table and the characters each is using. Nobody's in the party until added."""
    with _panel("At the table", grid_style=_STACKED):
        if not network.connected:
            ui.label("The connection's lost: join again in Tables.").style("color: #d4a017; font-size: 11px;")
        with ui.column().style(_LIST):
            players = sorted({*network.available_clients, *(g.player for g in table.guests)}, key=str.casefold)
            if not players:
                ui.label("No players yet.").style("color: #555; font-size: 12px; font-style: italic;")
            for player in players:
                guests = table.guests_by(player)
                with ui.column().style("gap: 4px; width: 100%;"):
                    away = "" if player in network.available_clients else "  (away)"
                    ui.label(player + away).style("color: #d4af37; font-size: 12px; font-weight: bold;")
                    if not guests and not table.problems.get(player):
                        ui.label("No character ticked yet. They choose on their Tables screen (their app and the "
                                 "server need to be up to date).").style("color: #666; font-size: 10px;")
                    for problem in table.problems.get(player, ()):
                        ui.label(f"A character couldn't be used: {problem}").style("color: #d4a017; font-size: 10px;")
                    for guest in guests:
                        _guest_row(guest.character)


def _guest_row(c) -> None:
    joined = table.in_party(c)
    with ui.row().classes("items-center").style("gap: 6px; width: 100%; flex-wrap: nowrap;"):
        _name_and_health(c)
        ui.button("In party" if joined else "Add to party", on_click=lambda: (
            table.remove_from_party(c) if joined else table.add_to_party(c))).classes(
            "dnd-btn" if joined else "dnd-btn-ghost").style("font-size: 10px; padding: 1px 8px; flex-shrink: 0;").tooltip(
            "Take them out of the party" if joined else "Put them in the party: battles and rolls use them")
    if not joined:
        _tab_lock_row(c)


def _party_panel() -> None:
    with _panel("Party", grid_style=_STACKED):
        with ui.row().style("gap: 6px; flex-shrink: 0; flex-wrap: wrap;"):
            ui.button("Start Battle…", on_click=lambda: ui.navigate.to("/battle")).classes(
                "dnd-btn"
            ).style("font-size: 12px; padding: 4px 10px;")
            ui.button("Test Battle…", on_click=lambda: ui.navigate.to("/test_battle")).classes(
                "dnd-btn-ghost"
            ).style("font-size: 12px; padding: 4px 10px;").tooltip(
                "Pick any characters for either team. Runs on copies, so nothing is saved."
            )
            if table.active:
                _add_own_button()

        _party_bonus_row()

        with ui.column().style(_LIST):
            if table.active:
                _roster_group(table.party_members(), "Nobody's in the party yet: add them above.", in_party=True)
            else:
                _roster_group([c for c in characters if c.ally], "No party characters.")


def _add_own_button() -> None:
    """The DM's own party-side characters can join a table's party too: an ally they run, say."""
    mine = [c for c in characters if c.ally and not table.in_party(c)]
    with ui.button("Add one of yours").classes("dnd-btn-ghost").style("font-size: 12px; padding: 4px 10px;"):
        with ui.menu():
            for c in mine:
                ui.menu_item(display_name(c), on_click=lambda c=c: table.add_to_party(c))
            if not mine:
                ui.menu_item("You have no other party characters")


def _enemies_panel(*, grid_style: str) -> None:
    with _panel("Enemies", grid_style=grid_style):
        with ui.column().style(_LIST):
            _roster_group([c for c in characters if not c.ally], "No enemies.")


def _party_bonus_row() -> None:
    """The party's d20 bonus (core.party): added to every d20 any party member rolls, on top of the
    roll's own bonus. Saved as soon as it changes; it stays until the DM changes it again."""
    def changed(event) -> None:
        value = event.value
        if value is None or value != int(value):
            return  # (mid-typing, or not a whole number: keep the last good one)
        if int(value) != party_d20_bonus():
            set_party_d20_bonus(int(value))
            ui.notify(f"Party d20 bonus: {int(value):+d}", type="info")

    with ui.row().classes("items-center").style("gap: 8px; flex-shrink: 0; width: 100%;"):
        ui.label("Party d20 bonus").style("color: #aaa; font-size: 12px;")
        ui.number(value=party_d20_bonus(), step=1, format="%d", on_change=changed).props(
            "dense outlined dark"
        ).style("width: 80px;").tooltip(
            "Added to every d20 every party member rolls (attacks, counters, initiative, control rolls…), "
            "on top of the roll's own bonus. Enemies never get it."
        )


def _name_and_health(c) -> None:
    name = display_name(c)
    ui.label(name).style(
        "color: white; font-size: 12px; flex: 1; min-width: 0; white-space: nowrap; overflow: hidden;"
        "text-overflow: ellipsis; cursor: pointer;").on(
        "click", lambda: open_sheet(c, "/dm_operator")).tooltip(f"Open {name}'s sheet")
    ui.label("DEAD" if c.dead else f"{c.health}/{c.max_health} HP").style(
        "color: #cc2222; font-size: 11px; flex-shrink: 0;")


def _roster_group(chars: list, nobody: str, *, in_party: bool = False) -> None:
    if not chars:
        ui.label(nobody).style("color: #555; font-size: 12px; font-style: italic;")
    for c in chars:
        name = display_name(c)
        with ui.column().style("gap: 2px; width: 100%;"):
            with ui.row().classes("items-center").style("gap: 8px; width: 100%; flex-wrap: nowrap;"):
                _name_and_health(c)
                if c.current_demon_type is None:  # a demon's Actions are its type's
                    ui.button(icon="auto_fix_high", on_click=lambda c=c, name=name: _open_actions(c, name)).props(
                        "flat round dense size=sm").style("color: #aaa;").tooltip(
                        f"Give {name} Actions, or take them away (works even while their Actions are locked)")
                if in_party:
                    ui.button(icon="person_remove", on_click=lambda c=c: table.remove_from_party(c)).props(
                        "flat round dense size=sm").style("color: #aaa;").tooltip(f"Take {name} out of the party")
            if c.controller == "player":
                _tab_lock_row(c)


def _tab_lock_row(character) -> None:
    """The DM's lock switches for a player's character sheet — one chip per tab; a lit chip is
    locked (the player can't open that tab). This is the only place tabs get locked."""
    @ui.refreshable
    def chips() -> None:
        with ui.row().style("gap: 4px; flex-wrap: wrap;"):
            for tab in CHARACTER_SHEET_TABS:
                locked = tab in character.locked_tabs

                def toggle(tab=tab, locked=locked) -> None:
                    character.set_tab_locked(tab, not locked)
                    chips.refresh()

                style = "padding: 1px 6px; font-size: 10px; cursor: pointer; border-radius: 4px;"
                style += (
                    "background: #2a0000; border: 1px solid #cc2222; color: white;"
                    if locked else
                    "background: #111111; border: 1px solid #333; color: #666;"
                )
                with ui.element("div").style(style + "display: flex; align-items: center; gap: 2px;").on(
                    "click", toggle
                ).tooltip(f"{'Unlock' if locked else 'Lock'} the {tab} tab for this player"):
                    ui.icon("lock" if locked else "lock_open").style("font-size: 11px;")
                    ui.label(tab)
            if character.current_demon_type is None:
                _actions_lock_chip(character, chips.refresh)

    chips()


def _actions_lock_chip(character, refresh) -> None:
    """The DM's switch for whether the player can change this character's Actions from the sheet
    (DemonCharacter.set_actions_locked). Unlike locking the actions tab, they still see them."""
    locked = character.actions_locked

    def toggle() -> None:
        character.set_actions_locked(not locked)
        refresh()

    style = "padding: 1px 6px; font-size: 10px; cursor: pointer; border-radius: 4px; margin-left: 6px;"
    style += ("background: #2a0000; border: 1px solid #cc2222; color: white;" if locked else
              "background: #111111; border: 1px solid #333; color: #666;")
    with ui.element("div").style(style + "display: flex; align-items: center; gap: 2px;").on("click", toggle).tooltip(
        "Unlock: the player can add and change their Actions and weapon forms again" if locked else
        "Lock changes to Actions and custom weapon forms: the player still sees them, but only you can change them"
    ):
        ui.icon("edit_off" if locked else "edit").style("font-size: 11px;")
        ui.label("editing actions")


def _open_actions(character, name: str) -> None:
    """The DM's Actions editor for one character: everything the sheet's has, never locked."""
    with ui.dialog() as dialog, ui.card().style(
        "background: #111111; border: 1px solid #333; width: 720px; max-width: 95vw; max-height: 90vh;"
        "padding: 20px; overflow-y: auto;"
    ):
        with ui.row().classes("w-full items-center"):
            ui.label(f"{name}'s weapons & Actions").classes("cinzel text-red-accent").style(
                "font-size: 18px; font-weight: bold; flex: 1;")
            ui.button(icon="close", on_click=dialog.close).props("flat round dense").style("color: #888;")
        ui.label("Whatever you add or remove here is saved straight to the character, even while their "
                 "Actions are locked.").style("color: #888; font-size: 12px;")

        @ui.refreshable
        def forms() -> None:
            forms_editor(character, forms.refresh, dm=True)
        forms()
        actions_editor(character, dm=True)
    dialog.open()


# ── Player-view display selector ────────────────────────────────────────────────────

def _display_selector_panel(client, *, grid_style: str) -> None:
    with _panel("Player Display", grid_style=grid_style):
        text_input = ui.input(placeholder="Text…").style(
            "background: #1e1e1e; color: white; width: 100%;"
        ).props("outlined dense")
        image_input = ui.input(placeholder="Image URL…").style(
            "background: #1e1e1e; color: white; width: 100%;"
        ).props("outlined dense")

        async def push() -> None:
            await push_fields(text_input.value, image_input.value)

        async def clear() -> None:
            await push_content({"type": "clear"})

        with ui.row().style("gap: 6px;"):
            ui.button("Push", on_click=lambda: push()).classes("dnd-btn").style(
                "font-size: 12px; padding: 4px 12px;"
            )
            ui.button("Clear", on_click=lambda: clear()).classes("dnd-btn-ghost").style(
                "font-size: 12px; padding: 4px 12px; color: #666;"
            )

        ui.button("Open display window", on_click=open_display_window).classes("dnd-btn-ghost").style(
            "font-size: 11px; padding: 3px 8px;").tooltip("What the players see: put it on the second screen")

        icons = [(getattr(c, "icon", None) or getattr(c, "image", None)) for c in characters]
        icons = [i for i in icons if i]
        if icons:
            ui.label("Quick push").style("color: #555; font-size: 10px; margin-top: 4px;")
            with ui.row().style("flex-wrap: wrap; gap: 6px; overflow-y: auto;"):
                for icon in icons:
                    ui.image(icon).style(
                        "width: 36px; height: 36px; object-fit: cover; border-radius: 4px; cursor: pointer;"
                    ).on(
                        "click",
                        lambda _, url=icon: (
                            push_content({"type": "image", "url": url, "caption": ""})
                        ),
                    )


# ── Music (segmented/looping "songs" — see assets/audio/music/template) ────────────
#
# This is a different, richer system from desktop/audio.py's simple looping
# bg-music channel (no longer used by anything): a "song" is a JSON file
# describing one or more audio segments living alongside it, played back
# through desktop/music_player.py's Web-Audio-based engine for gapless
# segment transitions and independent pitch/speed. See
# src/assets/audio/music/template/how the music works.txt for the full spec.

def _music_panel(client, *, grid_style: str) -> None:
    with _panel("Music", grid_style=grid_style):
        # Only the newest load may report back: picking another song while one is loading replaces it.
        song_state = {"song": None, "load_token": None}
        # Everything that can't act until a song is loaded, and the last state drawn (so the status
        # poll below only sends what changed).
        controls: list = []
        shown: dict = {}

        with ui.column().style("flex: 1; min-height: 0; overflow-y: auto; width: 100%; gap: 6px;"):
            song_label = ui.label("No song loaded.").style(
                "color: #888; font-size: 11px; font-style: italic;"
            )

            async def do_import() -> None:
                path = _pick_file("Select a song JSON", [("Song JSON", "*.json"), ("All files", "*.*")])
                if not path:
                    return
                await _load_and_remember(path)

            async def _load_and_remember(path: str) -> None:
                try:
                    song = load_song(path)
                except Exception as exc:
                    ui.notify(f"{t('error')}: {exc}", type="negative")
                    return
                token = song_state["load_token"] = object()
                song_state["song"] = song
                table_audio.dm.prepare(song)
                remember_song(path, song.title)
                library_select.set_options({e["json_path"]: e["title"] for e in list_songs()})
                # The controls go out at once rather than at the next status poll, so a click right
                # after picking a song isn't sent to a song that's being replaced.
                _draw_load({"state": "starting", "title": song.title, "fileCount": len(song.segments)})
                try:
                    await player_load_song(client, song, on_progress=lambda load: (
                        _draw_load(load) if song_state["load_token"] is token else None
                    ))
                except SongLoadSuperseded:
                    return
                except Exception as exc:
                    if song_state["load_token"] is token:
                        ui.notify(f"Couldn't load audio: {exc}", type="negative")
                    return
                table_audio.share_music(client)

            async def play() -> None:
                table_audio.share_music(client)  # (the title theme too, if that's what's loaded)
                await play_segment(client, int(segment_input.value or 0))

            async def set_shared_volume(e) -> None:
                table_audio.dm.volume = e.value / 100
                await set_volume(client, e.value)

            async def pick_from_library(json_path: str) -> None:
                if json_path:
                    await _load_and_remember(json_path)

            with ui.row().classes("items-center").style("gap: 6px; width: 100%;"):
                ui.button("Import…", on_click=lambda: do_import()).classes(
                    "dnd-btn"
                ).style("font-size: 11px; padding: 3px 10px;")
                library_select = ui.select(
                    {e["json_path"]: e["title"] for e in list_songs()},
                    label="Known songs",
                    on_change=lambda e: pick_from_library(e.value),
                ).style("background: #1e1e1e; color: white; flex: 1;").props("dense outlined")

            # Loading progress: bytes fetched, then an indeterminate bar while the browser decodes.
            with ui.column().style("gap: 2px; width: 100%;") as load_box:
                load_bar = ui.linear_progress(value=0, show_value=False, size="6px", color="red-9")
                load_label = ui.label("").style("color: #aaa; font-size: 10px;")
            load_box.set_visibility(False)

            ui.separator().style("border-color: #2a2a2a;")

            status_label = ui.label("").style("color: #888; font-size: 11px;")
            players_label = ui.label("").style("color: #888; font-size: 11px;")

            def control(element):
                controls.append(element)
                return element

            with ui.row().classes("items-center").style("gap: 4px; width: 100%; flex-wrap: wrap;"):
                segment_input = control(
                    ui.number(label="Segment", value=0, min=0).style("width: 70px;").props("dense outlined")
                )
                control(ui.button(
                    "Play", on_click=play
                ).classes("dnd-btn").style("font-size: 11px; padding: 3px 10px;"))
                pause_button = control(ui.button(
                    "Pause/Resume", on_click=lambda: toggle_pause(client)
                ).classes("dnd-btn-ghost").style("font-size: 11px; padding: 3px 10px; color: #aaa;"))
                stop_button = control(ui.button(
                    "Stop", on_click=lambda: player_stop(client)
                ).classes("dnd-btn-ghost").style("font-size: 11px; padding: 3px 10px; color: #aaa;"))
                stop_button.tooltip(
                    "Plays the outro, then stops (from the second-to-last segment, it finishes that one first). "
                    "Click again to stop at once."
                )

            with ui.row().classes("items-center").style("gap: 4px; width: 100%; flex-wrap: wrap;"):
                continue_input = control(
                    ui.number(label="By", value=1, min=1).style("width: 60px;").props("dense outlined")
                )
                control(ui.button(
                    "Continue to next segment",
                    on_click=lambda: continue_to_segment(client, int(continue_input.value or 1)),
                ).classes("dnd-btn-ghost").style("font-size: 11px; padding: 3px 10px; color: #aaa;"))

            with ui.row().classes("items-center").style("gap: 4px; width: 100%; flex-wrap: wrap;"):
                loop_start_input = control(
                    ui.number(label="Loop start (s)", value=0.0).style("width: 90px;").props("dense outlined")
                )
                loop_end_input = control(
                    ui.number(label="Loop end (s)", value=0.0).style("width: 90px;").props("dense outlined")
                )
                control(ui.button(
                    "Set loop",
                    on_click=lambda: (
                        set_loop(client, float(loop_start_input.value or 0.0), float(loop_end_input.value or 0.0))
                    ),
                ).classes("dnd-btn-ghost").style("font-size: 11px; padding: 3px 10px; color: #aaa;"))
                control(ui.button(
                    "Stop looping", on_click=lambda: stop_looping(client)
                ).classes("dnd-btn-ghost").style("font-size: 11px; padding: 3px 10px; color: #666;"))

            with ui.row().classes("items-center").style("gap: 6px; width: 100%;"):
                ui.label("Vol").style("color: #666; font-size: 10px; width: 26px;").tooltip("0% and up")
                ui.slider(
                    min=0, max=200, step=5, value=table_audio.dm.volume * 100,
                    on_change=set_shared_volume,
                ).style("flex: 1;")
            with ui.row().classes("items-center").style("gap: 6px; width: 100%;"):
                ui.label("Pitch").style("color: #666; font-size: 10px; width: 26px;").tooltip("Independent of speed")
                ui.slider(
                    min=-100, max=100, step=5, value=0,
                    on_change=lambda e: set_pitch(client, e.value),
                ).style("flex: 1;")
            with ui.row().classes("items-center").style("gap: 6px; width: 100%;"):
                ui.label("Speed").style("color: #666; font-size: 10px; width: 26px;").tooltip("Independent of pitch")
                ui.slider(
                    min=-100, max=100, step=5, value=0,
                    on_change=lambda e: set_speed(client, e.value),
                ).style("flex: 1;")

        def _set(key: str, value, apply) -> None:
            if shown.get(key, object()) != value:
                shown[key] = value
                apply(value)

        def _set_ready(ready: bool) -> None:
            def apply(on: bool) -> None:
                for element in controls:
                    element.set_enabled(on)
            _set("ready", ready, apply)

        def _draw_load(load: dict) -> None:
            state = load.get("state")
            loading = state not in (None, "idle", "ready", "error")
            if loading:
                _set_ready(False)
            _set("load_visible", loading or state == "error", load_box.set_visibility)
            _set("bar_visible", loading, load_bar.set_visibility)
            if state == "error":
                _set("song", f"{load.get('title', '')} — couldn't load", lambda text: song_label.set_text(text))
            fraction = load_fraction(load)
            _set("load_indeterminate", loading and fraction is None,
                 lambda on: load_bar.props("indeterminate") if on else load_bar.props(remove="indeterminate"))
            _set("load_value", fraction if fraction is not None else 0, lambda v: load_bar.set_value(v))
            _set("load_text", load_message(load), lambda text: load_label.set_text(text))
            if loading:
                _set("song", f"{load.get('title', '')} — loading…", lambda text: song_label.set_text(text))

        def _draw_status(status: dict) -> None:
            load = status.get("load") or {}
            _draw_load(load)
            ready = bool(status.get("ready"))
            _set_ready(ready)
            if ready:
                names = status.get("regionNames") or []
                parts = ", ".join(f"{i} {name}" for i, name in enumerate(names))
                title = status.get("songTitle") or ""
                _set("song", f"{title} — segments: {parts}" if parts else title, lambda text: song_label.set_text(text))
            elif load.get("state") in (None, "idle"):
                _set("song", "No song loaded.", lambda text: song_label.set_text(text))
            _set("status", _status_text(status), lambda text: status_label.set_text(text))
            _set("pause_text", "Resume" if status.get("paused") else "Pause",
                 lambda text: pause_button.set_text(text))
            stopping = bool(status.get("stopRequested"))
            _set("stop_text", "Stop now" if stopping else "Stop", lambda text: stop_button.set_text(text))
            _set("stop_colour", "#ff5555" if stopping else "#aaa",
                 lambda colour: stop_button.style(f"color: {colour};"))

        async def poll() -> None:
            _set("players", table_audio.dm.line, lambda text: players_label.set_text(text))
            try:
                status = await peek_status(client)
            except Exception:  # the page is going away, or the engine is busy injecting
                return
            if status:
                _draw_status(status)
            else:
                _set_ready(False)

        _set_ready(False)
        ui.timer(0.25, poll)


def _status_text(status: dict) -> str:
    """The Music panel's one-line transport state."""
    load = status.get("load") or {}
    if load.get("state") not in (None, "idle", "ready", "error"):
        return "Loading — the controls wait for it."
    if not status.get("ready"):
        return ""
    names = status.get("regionNames") or []
    index = status.get("regionIndex") or 0
    name = names[index] if index < len(names) else ""
    if not status.get("playing"):
        return "Stopped."
    text = f"{'Paused' if status.get('paused') else 'Playing'} segment {index} ({name})"
    seconds = status.get("secondsToBoundary")
    when = f" in {int(seconds) // 60}:{int(seconds) % 60:02d}" if seconds is not None else ""
    if status.get("stopRequested"):
        what = "outro" if status.get("stopNext") == "outro" else "ends"
        text += f" — stopping: {what}{when}. Stop again to stop now."
    return text


# ── SFX ───────────────────────────────────────────────────────────────────────────

def _sfx_panel(client, *, grid_style: str) -> None:
    with _panel("SFX", grid_style=grid_style):
        files = list_audio_files("sounds")
        if not files:
            ui.label("No sound effects found.").style("color: #555; font-style: italic; font-size: 12px;")
            return

        async def play(name: str) -> None:
            table_audio.dm.sound("sfx", resolve_audio(name, "sounds"))
            await play_sfx(client, name)

        with ui.row().style("flex-wrap: wrap; gap: 6px; flex: 1; min-height: 0; overflow-y: auto; align-content: flex-start;"):
            for name in files:
                ui.button(
                    name,
                    on_click=lambda _, n=name: play(n),
                ).classes("dnd-btn").style("font-size: 11px; padding: 4px 10px;")


# ── Ambience ──────────────────────────────────────────────────────────────────────

def _ambient_panel(client, *, grid_style: str) -> None:
    with _panel("Ambience", grid_style=grid_style):
        tracks = list_audio_files("ambience")
        if not tracks:
            ui.label("No ambience tracks found.").style("color: #555; font-style: italic; font-size: 12px;")
            return

        picked = _track_picker(tracks)
        ui.select(tracks, value=picked["value"], on_change=lambda e: picked.__setitem__("value", e.value)).style(
            "background: #1e1e1e; color: white; width: 100%;"
        ).props("dense outlined")

        async def play() -> None:
            if picked["value"]:
                table_audio.dm.ambience(resolve_audio(picked["value"], "ambience"), options.get("ambience_volume", 0.5))
                await change_ambience(client, picked["value"], 0.0, 99999.0, title=picked["value"])

        async def stop() -> None:
            table_audio.dm.ambience(None, 0)
            await stop_ambience(client)

        with ui.row().classes("items-center").style("gap: 8px; width: 100%;"):
            ui.button("Play", on_click=lambda: play()).classes("dnd-btn").style(
                "font-size: 12px; padding: 4px 12px;"
            )
            ui.button("Stop", on_click=lambda: stop()).classes("dnd-btn-ghost").style(
                "font-size: 12px; padding: 4px 12px; color: #666;"
            )
            async def set_volume_saved(e) -> None:
                await set_ambience_volume(client, e.value)
                table_audio.dm.ambience_volume(e.value)
                save_options()

            ui.slider(
                min=0, max=1, step=0.05, value=options.get("ambience_volume", 0.5), on_change=set_volume_saved,
            ).style("flex: 1; min-width: 80px;")
