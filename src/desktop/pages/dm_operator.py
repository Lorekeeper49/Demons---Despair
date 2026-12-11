"""
DM operator screen — the DM's private control panel (not player-facing).

Grid layout (see the wireframe this was built from):
    | manuscript | video | voice  | roster | display  |
    | (2fr)      | clips |        | (party |selector) |
    |            |       |        |/enemy) |          |
    |------------|--------------- |------------------- |
    | music      | sfx (2fr)      | ambience (2fr)     |

Music/SFX/ambience/voice panels are fully wired to the existing desktop/audio.py
channels. Manuscript (docx/markdown) and video are simple file-pickers with a
basic viewer. The roster panel is read-only, split by DemonCharacter.ally.
The display-selector panel reuses dm_display.py's push_content() — the same
mechanism tables.py's "DM Display" card uses.
"""
import asyncio
from pathlib import Path
from nicegui import ui, context

from core.i18n import options, t
from core.audio import list_audio_files
from core.constants import CHARACTER_SHEET_TABS
from core.manuscript import load_manuscript
from core.music_song import load_song
from core.music_library import list_songs, remember_song
from core.party import party_d20_bonus, set_party_d20_bonus
from core.store import characters, load_characters
from desktop.audio import (
    change_ambience, stop_ambience, set_ambience_volume,
    play_sfx,
    play_voice, stop_voice,
)
from desktop.music_player import (
    load_song as player_load_song,
    play_segment, toggle_pause, stop as player_stop, continue_to_segment,
    set_loop, stop_looping, set_volume, set_pitch, set_speed,
)
from desktop.pages.dm_display import push_content
from desktop.actions_editor import actions_editor


async def dm_operator_view() -> None:
    client = context.client
    ui.query("body").style("margin: 0; overflow: hidden;")
    ui.query(".q-page").style("display: flex; flex-direction: column; height: 100vh;")

    load_characters()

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
        "grid-template-columns: 2fr 1fr 1fr 1fr 1fr;"
        "grid-template-rows: 1fr 1.3fr;"  # row 2's Music panel needs more room now (song controls)
        "gap: 12px;"
    ):
        _manuscript_panel(grid_style="grid-column: 1; grid-row: 1;")
        _video_panel(grid_style="grid-column: 2; grid-row: 1;")
        _voice_panel(client, grid_style="grid-column: 3; grid-row: 1;")
        _roster_panel(grid_style="grid-column: 4; grid-row: 1;")
        _display_selector_panel(client, grid_style="grid-column: 5; grid-row: 1;")
        _music_panel(client, grid_style="grid-column: 1; grid-row: 2;")
        _sfx_panel(client, grid_style="grid-column: 2 / span 2; grid-row: 2;")
        _ambient_panel(client, grid_style="grid-column: 4 / span 2; grid-row: 2;")


# ── Shared helpers ───────────────────────────────────────────────────────────────

def _panel(title_text: str, *, grid_style: str) -> ui.column:
    col = ui.column().classes("dnd-card").style(
        f"{grid_style} padding: 10px 12px; gap: 8px; overflow: hidden; min-height: 0; min-width: 0;"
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
    except Exception:
        return None
    return path or None


def _track_picker(tracks: list[str]) -> dict:
    """A {"value": ...} box so the on_change closure below can mutate the selection."""
    return {"value": tracks[0] if tracks else None}


# ── Manuscript ────────────────────────────────────────────────────────────────────

def _manuscript_panel(*, grid_style: str) -> None:
    with _panel("Manuscript", grid_style=grid_style):
        ui.button("Load manuscript…", on_click=lambda: _load_manuscript_clicked(content)).classes(
            "dnd-btn"
        ).style("font-size: 12px; padding: 4px 10px; flex-shrink: 0; align-self: flex-start;")

        with ui.column().style("flex: 1; min-height: 0; overflow-y: auto; width: 100%;"):
            content = ui.markdown("*No manuscript loaded.*").style("color: #ccc; font-size: 13px;")


def _load_manuscript_clicked(content: ui.markdown) -> None:
    path = _pick_file(
        "Select a manuscript file",
        [("Word / Markdown / Text", "*.docx *.md *.txt"), ("All files", "*.*")],
    )
    if not path:
        return
    try:
        content.set_content(load_manuscript(path))
    except Exception as exc:
        ui.notify(f"{t('error')}: {exc}", type="negative")


# ── Video ─────────────────────────────────────────────────────────────────────────

def _video_panel(*, grid_style: str) -> None:
    with _panel("Video", grid_style=grid_style):
        ui.button("Load video…", on_click=lambda: _load_video_clicked(video_area)).classes(
            "dnd-btn"
        ).style("font-size: 12px; padding: 4px 10px; flex-shrink: 0; align-self: flex-start;")

        video_area = ui.column().style(
            "flex: 1; min-height: 0; width: 100%; align-items: center; justify-content: center;"
        )
        with video_area:
            ui.label("No video loaded.").style("color: #555; font-style: italic; font-size: 12px;")


def _load_video_clicked(video_area: ui.column) -> None:
    path = _pick_file("Select a video file", [("Video files", "*.mp4 *.webm *.ogv"), ("All files", "*.*")])
    if not path:
        return
    video_area.clear()
    with video_area:
        ui.video(Path(path)).props("controls").style("width: 100%; max-height: 100%;")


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
                await play_voice(client, picked["value"], subtitle_area)

        async def stop() -> None:
            await stop_voice(client)

        with ui.row().style("gap: 8px;"):
            ui.button("Play", on_click=lambda: asyncio.create_task(play())).classes("dnd-btn").style(
                "font-size: 12px; padding: 4px 12px;"
            )
            ui.button("Stop", on_click=lambda: asyncio.create_task(stop())).classes("dnd-btn-ghost").style(
                "font-size: 12px; padding: 4px 12px; color: #666;"
            )


# ── Party / enemy roster ────────────────────────────────────────────────────────────

def _roster_panel(*, grid_style: str) -> None:
    with _panel("Party & Enemies", grid_style=grid_style):
        with ui.row().style("gap: 6px; flex-shrink: 0; flex-wrap: wrap;"):
            ui.button("Start Battle…", on_click=lambda: ui.navigate.to("/battle")).classes(
                "dnd-btn"
            ).style("font-size: 12px; padding: 4px 10px;")
            ui.button("Test Battle…", on_click=lambda: ui.navigate.to("/test_battle")).classes(
                "dnd-btn-ghost"
            ).style("font-size: 12px; padding: 4px 10px;").tooltip(
                "Pick any characters for either team. Runs on copies, so nothing is saved."
            )

        _party_bonus_row()

        with ui.column().style("flex: 1; min-height: 0; overflow-y: auto; width: 100%; gap: 10px;"):
            allies = [c for c in characters if c.ally]
            enemies = [c for c in characters if not c.ally]
            _roster_group("Party", allies)
            _roster_group("Enemies", enemies)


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


def _roster_group(label: str, chars: list) -> None:
    ui.label(label.upper()).style("color: #555; font-size: 10px; font-weight: bold;")
    if not chars:
        ui.label("—").style("color: #444; font-size: 12px; font-style: italic;")
        return
    lang = options.get("language", "English")
    for c in chars:
        keys = list(c.names.keys())
        name = c.names.get(lang, c.names[keys[0]] if keys else "—")
        with ui.column().style("gap: 2px; width: 100%;"):
            with ui.row().classes("items-center").style("gap: 8px; width: 100%;"):
                ui.label(name).style("color: white; font-size: 12px; flex: 1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;")
                ui.label(f"{c.health}/{c.max_health} HP").style("color: #cc2222; font-size: 11px; flex-shrink: 0;")
                if c.current_demon_type is None:  # a demon's Actions are its type's
                    ui.button(icon="auto_fix_high", on_click=lambda c=c, name=name: _open_actions(c, name)).props(
                        "flat round dense size=sm").style("color: #aaa;").tooltip(
                        f"Give {name} Actions, or take them away (works even while their Actions are locked)")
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
        "Unlock: the player can add and change their Actions again" if locked else
        "Lock changes to Actions: the player still sees them, but only you can add, edit or remove them"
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
            ui.label(f"{name}'s Actions").classes("cinzel text-red-accent").style(
                "font-size: 18px; font-weight: bold; flex: 1;")
            ui.button(icon="close", on_click=dialog.close).props("flat round dense").style("color: #888;")
        ui.label("Whatever you add or remove here is saved straight to the character, even while their "
                 "Actions are locked.").style("color: #888; font-size: 12px;")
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
            text = text_input.value.strip()
            url = image_input.value.strip()
            if text and url:
                await push_content({"type": "both", "text": text, "url": url, "caption": ""})
            elif url:
                await push_content({"type": "image", "url": url, "caption": ""})
            elif text:
                await push_content({"type": "text", "text": text})

        async def clear() -> None:
            await push_content({"type": "clear"})

        with ui.row().style("gap: 6px;"):
            ui.button("Push", on_click=lambda: asyncio.create_task(push())).classes("dnd-btn").style(
                "font-size: 12px; padding: 4px 12px;"
            )
            ui.button("Clear", on_click=lambda: asyncio.create_task(clear())).classes("dnd-btn-ghost").style(
                "font-size: 12px; padding: 4px 12px; color: #666;"
            )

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
                        lambda _, url=icon: asyncio.create_task(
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
        song_state = {"song": None}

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
                song_state["song"] = song
                remember_song(path, song.title)
                try:
                    await player_load_song(client, song)
                except Exception as exc:
                    ui.notify(f"Couldn't load audio: {exc}", type="negative")
                    return
                song_label.text = f"{song.title} — {len(song.segments)} segment(s)"
                library_select.set_options({e["json_path"]: e["title"] for e in list_songs()})

            async def pick_from_library(json_path: str) -> None:
                if json_path:
                    await _load_and_remember(json_path)

            with ui.row().classes("items-center").style("gap: 6px; width: 100%;"):
                ui.button("Import…", on_click=lambda: asyncio.create_task(do_import())).classes(
                    "dnd-btn"
                ).style("font-size: 11px; padding: 3px 10px;")
                library_select = ui.select(
                    {e["json_path"]: e["title"] for e in list_songs()},
                    label="Known songs",
                    on_change=lambda e: asyncio.create_task(pick_from_library(e.value)),
                ).style("background: #1e1e1e; color: white; flex: 1;").props("dense outlined")

            ui.separator().style("border-color: #2a2a2a;")

            with ui.row().classes("items-center").style("gap: 4px; width: 100%; flex-wrap: wrap;"):
                segment_input = ui.number(label="Segment", value=0, min=0).style("width: 70px;").props("dense outlined")
                ui.button(
                    "Play", on_click=lambda: asyncio.create_task(play_segment(client, int(segment_input.value or 0)))
                ).classes("dnd-btn").style("font-size: 11px; padding: 3px 10px;")
                ui.button(
                    "Pause/Resume", on_click=lambda: asyncio.create_task(toggle_pause(client))
                ).classes("dnd-btn-ghost").style("font-size: 11px; padding: 3px 10px; color: #aaa;")
                ui.button(
                    "Stop", on_click=lambda: asyncio.create_task(player_stop(client))
                ).classes("dnd-btn-ghost").style("font-size: 11px; padding: 3px 10px; color: #666;")

            with ui.row().classes("items-center").style("gap: 4px; width: 100%; flex-wrap: wrap;"):
                continue_input = ui.number(label="By", value=1, min=1).style("width: 60px;").props("dense outlined")
                ui.button(
                    "Continue to next segment",
                    on_click=lambda: asyncio.create_task(continue_to_segment(client, int(continue_input.value or 1))),
                ).classes("dnd-btn-ghost").style("font-size: 11px; padding: 3px 10px; color: #aaa;")

            with ui.row().classes("items-center").style("gap: 4px; width: 100%; flex-wrap: wrap;"):
                loop_start_input = ui.number(label="Loop start (s)", value=0.0).style("width: 90px;").props("dense outlined")
                loop_end_input = ui.number(label="Loop end (s)", value=0.0).style("width: 90px;").props("dense outlined")
                ui.button(
                    "Set loop",
                    on_click=lambda: asyncio.create_task(
                        set_loop(client, float(loop_start_input.value or 0.0), float(loop_end_input.value or 0.0))
                    ),
                ).classes("dnd-btn-ghost").style("font-size: 11px; padding: 3px 10px; color: #aaa;")
                ui.button(
                    "Stop looping", on_click=lambda: asyncio.create_task(stop_looping(client))
                ).classes("dnd-btn-ghost").style("font-size: 11px; padding: 3px 10px; color: #666;")

            with ui.row().classes("items-center").style("gap: 6px; width: 100%;"):
                ui.label("Vol").style("color: #666; font-size: 10px; width: 26px;").tooltip("0% and up")
                ui.slider(
                    min=0, max=200, step=5, value=100,
                    on_change=lambda e: asyncio.create_task(set_volume(client, e.value)),
                ).style("flex: 1;")
            with ui.row().classes("items-center").style("gap: 6px; width: 100%;"):
                ui.label("Pitch").style("color: #666; font-size: 10px; width: 26px;").tooltip("Independent of speed")
                ui.slider(
                    min=-100, max=100, step=5, value=0,
                    on_change=lambda e: asyncio.create_task(set_pitch(client, e.value)),
                ).style("flex: 1;")
            with ui.row().classes("items-center").style("gap: 6px; width: 100%;"):
                ui.label("Speed").style("color: #666; font-size: 10px; width: 26px;").tooltip("Independent of pitch")
                ui.slider(
                    min=-100, max=100, step=5, value=0,
                    on_change=lambda e: asyncio.create_task(set_speed(client, e.value)),
                ).style("flex: 1;")


# ── SFX ───────────────────────────────────────────────────────────────────────────

def _sfx_panel(client, *, grid_style: str) -> None:
    with _panel("SFX", grid_style=grid_style):
        files = list_audio_files("sounds")
        if not files:
            ui.label("No sound effects found.").style("color: #555; font-style: italic; font-size: 12px;")
            return
        with ui.row().style("flex-wrap: wrap; gap: 6px; flex: 1; min-height: 0; overflow-y: auto; align-content: flex-start;"):
            for name in files:
                ui.button(
                    name,
                    on_click=lambda _, n=name: asyncio.create_task(play_sfx(client, n)),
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
                await change_ambience(client, picked["value"], 0.0, 99999.0, title=picked["value"])

        async def stop() -> None:
            await stop_ambience(client)

        with ui.row().classes("items-center").style("gap: 8px; width: 100%;"):
            ui.button("Play", on_click=lambda: asyncio.create_task(play())).classes("dnd-btn").style(
                "font-size: 12px; padding: 4px 12px;"
            )
            ui.button("Stop", on_click=lambda: asyncio.create_task(stop())).classes("dnd-btn-ghost").style(
                "font-size: 12px; padding: 4px 12px; color: #666;"
            )
            ui.slider(
                min=0, max=1, step=0.05, value=options.get("ambience_volume", 0.5),
                on_change=lambda e: asyncio.create_task(set_ambience_volume(client, e.value)),
            ).style("flex: 1;")
