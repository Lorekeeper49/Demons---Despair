"""
Battle screen — DM-run TACTICS or STRATEGY combat. See BATTLE_RULES.md for the ruleset;
core/battle.py is where it's actually implemented — this file is just the UI over it.

Setup screen (no battle in progress): pick battle type, allies, enemies, grid size and paint
its terrain (TACTICS only), then Start. Attacks-per-turn is no longer a battle-wide setting — it's
each character's own `attack_limit` (see BATTLE_RULES.md), edited on their character sheet.

In-battle screen: turn/round header, HP + status strip, grid (TACTICS only — click a tile
to move within the active combatant's remaining speed), Attack / Action / Item / Guard
panels, battle log. Both modes share this exact UI; only core.battle.Battle's range checks
differ between them. Dice rolls pop a prompt_roll() dialog (see core/models.py) on top of
whichever of these panels triggered them — except for a CPU-controlled combatant's own rolls
(CPUEnemy/CPUAlly), which prompt_roll resolves straight off the RNG instead. Whenever the
screen draws a turn the CPU plays (core.battle.Battle.take_ai_turn()), `_ensure_cpu_loop()` starts
the one loop that plays those out, one visible step at a time, while the player's controls stay
hidden; it pauses if the screen goes away and picks up when it's back. Which side a character fights on is fixed by its class (see core.models), so the setup
screen just lists the party-side characters as allies and the rest as enemies.

A **test battle** (/test_battle, `battle_view(test=True)`) is the same screen with two differences:
any character can be put on either team, and everyone in it is a temporary copy
(core.models.battle_copy) — nothing that happens to them is saved to the real characters. A
character put on the other side than its own fights there as that side's equivalent (see
core/characters/battle_copy.py), and the same character may be on both teams.
"""
import asyncio
from pathlib import Path

from nicegui import context, ui

import desktop.state as state
from core.battle import Battle, BattleType
from core.cpu.levels import level_for
from core.attack_forms import FLY
from core.grid import (
    MAX_ALTITUDE, SPRINT_AP_COST, SPRINT_SPEED_MULTIPLIER, TAKEOFF_SPEED, SquareType,
)
from core.battle_setup import (
    CPU_STEP_DELAY, FACING_ARROWS, MAX_GRID_SIZE, MAX_QUIET_CPU_TURNS, MIN_GRID_SIZE, TERRAIN_COLORS, TERRAIN_LABELS,
    action_messages, display_name, first_elements, hit_messages, new_battle, painted_grid, placement_message,
    places_themselves, refusal_message, starting_spots,
)
from core.describe import ailments_text, area_text
from core.shapeshifts import SHAPESHIFT_POOL, with_article
from desktop.species_ui import shapeshift_summary, traversal_effects
from core.store import characters, load_characters
# The DM Operator's Music panel, the same one: it follows whatever the music player is doing, so a
# song started there keeps going here (the app is one page) and can be changed from either.
from desktop.pages.dm_operator import _music_panel as music_panel

# Shared with the mobile app (core/battle_setup.py).
_TERRAIN_COLORS, _TERRAIN_LABELS = TERRAIN_COLORS, TERRAIN_LABELS
_MIN_GRID_SIZE, _MAX_GRID_SIZE = MIN_GRID_SIZE, MAX_GRID_SIZE
_SELECT_STYLE = "background: #1e1e1e; color: white; min-width: 130px;"
_NO_ELEMENT = "— BASIC —"

_FACING_ARROWS = FACING_ARROWS
_FACING_OFFSET = {
    "up":    "top: -2px; left: 50%; transform: translateX(-50%);",
    "down":  "bottom: -2px; left: 50%; transform: translateX(-50%);",
    "left":  "left: -2px; top: 50%; transform: translateY(-50%);",
    "right": "right: -2px; top: 50%; transform: translateY(-50%);",
}


_char_name = display_name
_CPU_STEP_DELAY = CPU_STEP_DELAY
_MAX_QUIET_CPU_TURNS = MAX_QUIET_CPU_TURNS


class _ScreenGone(Exception):
    """The battle screen went away, or it's a different battle now: the CPU loop stops at this step."""


def _ensure_cpu_loop(battle: Battle) -> None:
    """Start the one CPU loop if it isn't running, on this client. Called whenever the screen draws
    a CPU's turn, so a loop paused by leaving the screen picks up on coming back."""
    client = ui.context.client
    running = state.cpu_loop is not None and not state.cpu_loop.done()
    if running and not state.cpu_loop_client.is_deleted:
        return
    if running:
        state.cpu_loop.cancel()  # stuck on a dice dialog for a client that's never coming back
    state.cpu_loop_client = client
    state.cpu_loop = asyncio.create_task(_run_cpu_turns(battle, client))


def _redraw_battle_screen(battle: Battle) -> None:
    """Redraw whichever battle screen is showing — it may not be the one the loop started on."""
    screen = state.battle_screen
    if state.current_battle is not battle or screen is None or screen[0].is_deleted:
        raise _ScreenGone
    screen[1]()


async def _run_cpu_turns(battle: Battle, client) -> None:
    """Play out however many CPU turns come up in a row, redrawing and waiting after each thing they
    do, until it's a person's turn. Under client.content so that the dice dialog for a person's
    counter-attack survives leaving the battle screen."""
    with client.content:
        def total_health() -> int:
            return sum(c.character.health for c in battle.combatants)

        async def after_step() -> None:
            _redraw_battle_screen(battle)
            await asyncio.sleep(_CPU_STEP_DELAY)
            _redraw_battle_screen(battle)

        try:
            quiet_turns, health = 0, total_health()
            while battle.current_is_ai:
                await battle.take_ai_turn(after_step)
                quiet_turns = 0 if total_health() != health else quiet_turns + 1
                health = total_health()
                if quiet_turns >= _MAX_QUIET_CPU_TURNS and battle.current_is_ai:
                    state.cpu_stalled = True
                    ui.notify(
                        "The CPU combatants have stalled — they can't hurt each other (check attack "
                        "forms and Defense). Use End Turn to step through, or end the battle.",
                        type="warning",
                    )
                    break
            state.cpu_loop = None
            _redraw_battle_screen(battle)
        except _ScreenGone:
            pass
        finally:
            if state.cpu_loop is asyncio.current_task():
                state.cpu_loop = None


def test_battle_view() -> None:
    """/test_battle — the battle screen in test mode (see the module docstring)."""
    battle_view(test=True)


def battle_view(test: bool = False) -> None:
    ui.query("body").style("margin: 0; overflow: hidden;")
    ui.query(".q-page").style("display: flex; flex-direction: column; height: 100vh;")

    if state.current_battle is None:
        load_characters()

    with ui.row().classes("w-full items-center").style(
        "padding: 8px 16px 8px 8px; gap: 4px; flex-shrink: 0;"
    ):
        ui.button(icon="arrow_back", on_click=lambda: ui.navigate.to("/dm_operator")).props(
            "flat round"
        ).style("color: white;")
        # A battle already in progress decides what this is, whichever URL got here.
        is_test = state.current_battle_is_test if state.current_battle is not None else test
        ui.label("TEST BATTLE" if is_test else "BATTLE").classes("cinzel").style(
            f"font-size: 22px; font-weight: bold; color: {'#d4a017' if is_test else '#cc2222'};"
        )

    # Music, folded away until wanted. It sits outside screen() below, which redraws after every
    # move: drawn in there, the panel would be rebuilt (and its controls reset) all the time.
    with ui.expansion("Music", icon="music_note").classes("w-full").style(
        "flex-shrink: 0; padding: 0 16px; color: #aaa;"
    ):
        music_panel(context.client, grid_style="width: 100%; max-height: 45vh;")

    with ui.column().style("flex: 1; min-height: 0; overflow-y: auto; padding: 16px; gap: 12px; width: 100%;") as body:
        @ui.refreshable
        def screen() -> None:
            if state.current_battle is None:
                _setup_screen(screen.refresh, test=test)
            else:
                if state.current_battle_is_test:
                    ui.label(
                        "Test battle — everyone here is a temporary copy; nothing that happens is saved to your characters."
                    ).style("color: #d4a017; font-size: 12px; font-style: italic;")
                if not state.current_battle.started:
                    _placement_screen(state.current_battle, screen.refresh)
                else:
                    _battle_screen(screen.refresh)

        state.battle_screen = (body, screen.refresh)
        screen()


# ── Setup ─────────────────────────────────────────────────────────────────────────

def _setup_screen(refresh_screen, test: bool = False) -> None:
    picks = {
        "type": "TACTICS", "allies": set(), "enemies": set(), "rows": 6, "cols": 6,
        "terrain": {}, "brush": SquareType.DIFFICULT,  # the painted tiles (the rest are Default)
        "fallen_leave": False,
        "tool": "terrain",   # what clicking the map does: "terrain", "zone" or "place"
        "zone": set(),       # the party's start zone (empty = none: everyone's placed automatically)
        "placements": {},    # ("allies" | "enemies", character) -> ((row, col), facing): the DM's
        "placing": None,     # the (team, character) the next click places
        "facing": "left",
    }

    def toggle(group: str, character, checked: bool) -> None:
        if checked:
            picks[group].add(character)
        else:
            picks[group].discard(character)
            picks["placements"].pop((group, character), None)
            if picks["placing"] == (group, character):
                picks["placing"] = None
        if picks["tool"] == "place":
            map_painter.refresh()

    ui.label("New Test Battle" if test else "New Battle").classes("cinzel text-red-accent").style(
        "font-size: 18px; font-weight: bold;"
    )
    if test:
        ui.label(
            "Pick any characters for either team — a character can even be on both. Everyone is a "
            "temporary copy, so nothing that happens in this battle is saved. A character on the "
            "other side than its own plays as that side's version of itself (a player character "
            "becomes a DM-controlled enemy, for example; CPU characters stay CPU)."
        ).style("color: #888; font-size: 12px; max-width: 640px;")

    def resize(axis: str, value) -> None:
        picks[axis] = max(_MIN_GRID_SIZE, min(int(value or 6), _MAX_GRID_SIZE))
        map_painter.refresh()

    @ui.refreshable
    def map_painter() -> None:
        _map_painter(picks, map_painter.refresh, form.refresh)

    @ui.refreshable
    def form() -> None:
        with ui.row().style("gap: 8px;"):
            for label, value in (("Tactics (grid)", "TACTICS"), ("Strategy (no grid)", "STRATEGY")):
                cls = "dnd-btn" if picks["type"] == value else "dnd-btn-ghost"
                ui.button(
                    label,
                    on_click=lambda v=value: (picks.__setitem__("type", v), form.refresh()),
                ).classes(cls).style("padding: 6px 16px;")

        with ui.row().classes("items-center").style("gap: 16px; margin-top: 8px; flex-wrap: wrap;"):
            if picks["type"] == "TACTICS":
                with ui.row().classes("items-center").style("gap: 8px;"):
                    ui.label("Grid size:").style("color: #888; font-size: 12px;")
                    ui.number(
                        value=picks["rows"], min=_MIN_GRID_SIZE, max=_MAX_GRID_SIZE,
                        on_change=lambda e: resize("rows", e.value),
                    ).style("width: 70px;").props("dense outlined")
                    ui.label("×").style("color: #888;")
                    ui.number(
                        value=picks["cols"], min=_MIN_GRID_SIZE, max=_MAX_GRID_SIZE,
                        on_change=lambda e: resize("cols", e.value),
                    ).style("width: 70px;").props("dense outlined")

        if picks["type"] == "TACTICS":
            map_painter()

        ui.element("div").style("height: 8px;")
        ui.checkbox(
            "Fallen party members leave until the battle ends (back at full health afterwards), "
            "instead of being knocked out",
            value=picks["fallen_leave"], on_change=lambda e: picks.__setitem__("fallen_leave", bool(e.value)),
        ).style("color: #ccc; font-size: 12px;")

        with ui.row().style("gap: 24px; width: 100%;"):
            for group, title, side in (("allies", "ALLIES", True), ("enemies", "ENEMIES", False)):
                with ui.column().style("gap: 2px; flex: 1;"):
                    ui.label(title).style("color: #555; font-size: 10px; font-weight: bold;")
                    # A real battle's teams are fixed by each character's class; a test battle's aren't.
                    # The dead can't fight (not even in a test battle).
                    on_side = [c for c in characters if not c.dead and (test or c.ally is side)]
                    if not on_side:
                        ui.label(
                            "No saved characters." if test
                            else f"No saved {'party-side' if side else 'enemy'} characters."
                        ).style("color: #444; font-style: italic; font-size: 12px;")
                    for c in on_side:
                        label = _char_name(c) if c.controller == "player" else f"{_char_name(c)} ({c.role})"
                        ui.checkbox(
                            label, value=c in picks[group],
                            on_change=lambda e, c=c, group=group: toggle(group, c, e.value),
                        ).style("color: white;")

    form()

    ui.element("div").style("height: 8px;")
    ui.button(
        "Start Test Battle" if test else "Start Battle", on_click=lambda: _start_battle(picks, refresh_screen, test)
    ).classes("dnd-btn").style("padding: 8px 24px;")


async def _start_battle(picks: dict, refresh_screen, test: bool = False) -> None:
    # In the roster's order, so who starts where doesn't depend on the order boxes were ticked.
    allies = [c for c in characters if c in picks["allies"]]
    enemies = [c for c in characters if c in picks["enemies"]]
    battle_type = BattleType.TACTICS if picks["type"] == "TACTICS" else BattleType.STRATEGY
    try:
        battle = new_battle(battle_type, allies, enemies, test=test, fallen_leave=picks["fallen_leave"],
                            grid=painted_grid(picks["rows"], picks["cols"], picks["terrain"]),
                            placements=_live_placements(picks), ally_zone=_live_zone(picks))
        if not battle.unplaced:  # otherwise the players place their characters first (_placement_screen)
            await battle.start()
    except ValueError as exc:
        ui.notify(str(exc), type="negative")
        return

    state.current_battle = battle
    state.current_battle_is_test = test
    state.cpu_stalled = False
    refresh_screen()


_starting_spots = starting_spots
_TOOLS = (("terrain", "Paint terrain"), ("zone", "Party start zone"), ("place", "Place characters"))
_ZONE_OUTLINE = "inset 0 0 0 2px #3c9d3c"


def _on_map(picks: dict, position) -> bool:
    return 0 <= position[0] < picks["rows"] and 0 <= position[1] < picks["cols"]


def _live_zone(picks: dict) -> set:
    return {tile for tile in picks["zone"] if _on_map(picks, tile)}


def _live_placements(picks: dict) -> dict:
    """The DM's placements for characters still picked for that team, on the map as it is now."""
    return {key: spot for key, spot in picks["placements"].items()
            if key[1] in picks[key[0]] and _on_map(picks, spot[0])}


def _dm_places(team: str, character) -> bool:
    """Who the DM places in setup: every enemy, and the party members no player controls (on the party's
    side a character keeps its control, even in a test battle; see core.battle_setup.places_themselves)."""
    return team == "enemies" or character.controller != "player"


def _map_painter(picks: dict, refresh_painter, refresh_form) -> None:
    """The map: load or save one, then paint terrain, the party's start zone, or where people start."""
    with ui.row().classes("items-center").style("gap: 8px; margin-top: 6px;"):
        ui.label("MAP").style("color: #555; font-size: 10px; font-weight: bold;")
        ui.button("Load map…", icon="file_open", on_click=lambda: _load_map_clicked(picks, refresh_form)).classes(
            "dnd-btn-ghost").style("padding: 3px 10px; font-size: 11px;").tooltip(
            "A map .json file (see core/maps.py): its size, terrain and party start zone")
        ui.button("Save map…", icon="save", on_click=lambda: _save_map_clicked(picks)).classes(
            "dnd-btn-ghost").style("padding: 3px 10px; font-size: 11px;")
    with ui.row().style("gap: 6px; flex-wrap: wrap;"):
        for tool, label in _TOOLS:
            ui.button(label, on_click=lambda tool=tool: (picks.__setitem__("tool", tool), refresh_painter())).classes(
                "dnd-btn" if picks["tool"] == tool else "dnd-btn-ghost").style(
                "padding: 3px 10px; font-size: 11px;" + (" box-shadow: 0 0 0 2px white;" if picks["tool"] == tool else ""))

    tool = picks["tool"]
    if tool == "terrain":
        with ui.row().classes("items-center").style("gap: 6px; flex-wrap: wrap;"):
            for terrain, label in _TERRAIN_LABELS.items():
                chosen = picks["brush"] == terrain
                with ui.button(on_click=lambda t=terrain: (picks.__setitem__("brush", t), refresh_painter())).classes(
                    "dnd-btn" if chosen else "dnd-btn-ghost"
                ).style(f"padding: 3px 10px; font-size: 11px; {'box-shadow: 0 0 0 2px white;' if chosen else ''}"):
                    ui.element("span").style(
                        f"display: inline-block; width: 11px; height: 11px; margin-right: 6px;"
                        f"background: {_TERRAIN_COLORS[terrain]}; border: 1px solid #555;"
                    )
                    ui.label(label)
            ui.button(
                "Clear", on_click=lambda: (picks["terrain"].clear(), refresh_painter())
            ).classes("dnd-btn-ghost").style("padding: 3px 10px; font-size: 11px; color: #666;")
    elif tool == "zone":
        with ui.row().classes("items-center").style("gap: 8px; flex-wrap: wrap;"):
            ui.label("Click tiles to add them to the party's start zone (green), or take them out. With a zone, "
                     "players place their own characters inside it when the battle starts, and you can only "
                     "place the party's other members inside it. With none, the party is placed automatically "
                     "down the left edge.").style("color: #888; font-size: 12px; max-width: 640px;")
            ui.button("Clear zone", on_click=lambda: (picks["zone"].clear(), refresh_painter())).classes(
                "dnd-btn-ghost").style("padding: 3px 10px; font-size: 11px; color: #666;")
    else:
        _placement_tools(picks, refresh_painter)

    zone = _live_zone(picks)
    tokens = {spot[0]: (key, spot[1]) for key, spot in _live_placements(picks).items()}
    with ui.element("div").style(
        f"display: grid; grid-template-columns: repeat({picks['cols']}, 24px);"
        f"grid-template-rows: repeat({picks['rows']}, 24px); gap: 2px; width: fit-content;"
    ):
        for r in range(picks["rows"]):
            for col in range(picks["cols"]):
                _painter_tile(picks, (r, col), (r, col) in zone, tokens.get((r, col)), refresh_painter)


def _placement_tools(picks: dict, refresh_painter) -> None:
    ui.label("Pick a character, then click the tile where it starts (its top-left tile, for a big body). "
             "Players place their own characters when the battle starts; anyone you don't place is "
             "placed automatically.").style("color: #888; font-size: 12px; max-width: 640px;")
    mine = [(team, c) for team in ("enemies", "allies") for c in characters
            if c in picks[team] and _dm_places(team, c)]
    if not mine:
        ui.label("Tick some enemies (or DM-run party members) below first.").style(
            "color: #555; font-size: 12px; font-style: italic;")
        return
    if picks["placing"] not in mine:
        picks["placing"] = mine[0]
    with ui.row().style("gap: 6px; flex-wrap: wrap;"):
        for key in mine:
            team, c = key
            chosen = picks["placing"] == key
            placed = key in picks["placements"]
            color = "#3c9d3c" if team == "allies" else "#cc2222"
            with ui.element("div").style(
                f"padding: 2px 8px; border-radius: 12px; cursor: pointer; font-size: 12px; color: white;"
                f"border: {'2px solid white' if chosen else '1px solid ' + color}; background: {color + '55' if chosen else '#111'};"
                "display: flex; align-items: center; gap: 4px;"
            ).on("click", lambda key=key: (picks.__setitem__("placing", key), refresh_painter())):
                ui.label(_char_name(c) + ("" if placed else "  (auto)"))
                if placed:
                    ui.icon("close").style("font-size: 13px; color: #aaa;").on(
                        "click.stop", lambda key=key: (picks["placements"].pop(key, None), refresh_painter())
                    ).tooltip("Take it off: it'll be placed automatically")
    with ui.row().classes("items-center").style("gap: 4px;"):
        ui.label("Facing:").style("color: #888; font-size: 12px;")
        for facing, arrow in _FACING_ARROWS.items():
            ui.button(arrow, on_click=lambda facing=facing: (picks.__setitem__("facing", facing), refresh_painter())
                      ).classes("dnd-btn" if picks["facing"] == facing else "dnd-btn-ghost").style(
                "padding: 2px 8px; font-size: 12px; min-width: 0;"
                + (" box-shadow: 0 0 0 2px white;" if picks["facing"] == facing else "")).tooltip(facing)


def _painter_tile(picks: dict, position: tuple, in_zone: bool, token, refresh_painter) -> None:
    def look() -> str:
        terrain = picks["terrain"].get(position, SquareType.DEFAULT)
        ring = _ZONE_OUTLINE if position in picks["zone"] else "none"
        return f"background: {_TERRAIN_COLORS[terrain]}; box-shadow: {ring};"

    def click() -> None:
        tool = picks["tool"]
        if tool == "terrain":
            picks["terrain"][position] = picks["brush"]
            tile.style(look())
        elif tool == "zone":
            picks["zone"].symmetric_difference_update({position})
            tile.style(look())
        elif picks["placing"] is not None:
            team, c = picks["placing"]
            if picks["terrain"].get(position) == SquareType.EMPTY:
                ui.notify("That's void: nobody can start there.", type="warning")
                return
            zone = _live_zone(picks)
            if team == "allies" and zone and position not in zone:
                ui.notify("The party starts inside the start zone (the green tiles).", type="warning")
                return
            for key, (spot, _facing) in list(picks["placements"].items()):
                if spot == position and key != picks["placing"]:
                    picks["placements"].pop(key)  # whoever was there goes back to automatic
            picks["placements"][picks["placing"]] = (position, picks["facing"])
            refresh_painter()

    with ui.element("div").style(
        f"width: 24px; height: 24px; border: 1px solid #333; border-radius: 3px; cursor: pointer;"
        f"position: relative; display: flex; align-items: center; justify-content: center; {look()}"
    ).on("click", click) as tile:
        if token is not None:
            (team, c), facing = token
            ui.label(_char_name(c)[:1].upper()).style(
                f"width: 18px; height: 18px; border-radius: 50%; background: "
                f"{'#3c9d3c' if team == 'allies' else '#cc2222'}; color: white; font-size: 10px;"
                "font-weight: bold; text-align: center; line-height: 18px; pointer-events: none;"
            )
            ui.label(_FACING_ARROWS[facing]).style(
                f"position: absolute; font-size: 7px; color: #ccc; pointer-events: none; {_FACING_OFFSET[facing]}")
            tile.tooltip(f"{_char_name(c)}, facing {facing}")


def _maps_folder() -> str:
    from core.paths import DATA_DIR, USER_DIR
    folder = DATA_DIR / "maps"
    return str(folder if folder.is_dir() else USER_DIR)


def _load_map_clicked(picks: dict, refresh_form) -> None:
    from tkinter import filedialog
    from core.maps import load_map
    from desktop.exporting import _dialog
    path = _dialog(filedialog.askopenfilename, title="Load a map", initialdir=_maps_folder(),
                   filetypes=[("Map files", "*.json")])
    if not path:
        return
    try:
        grid, zone = load_map(path)
    except ValueError as exc:
        ui.notify(str(exc), type="negative")
        return
    picks.update(rows=grid.rows, cols=grid.cols, zone=set(zone),
                 terrain={(r, c): t for r, c, t in grid.iter_cells() if t != SquareType.DEFAULT})
    picks["placements"] = {key: spot for key, spot in picks["placements"].items()
                           if _on_map(picks, spot[0]) and grid.get(*spot[0]) != SquareType.EMPTY}
    ui.notify(f"Loaded a {grid.rows}×{grid.cols} map" + (f" with a {len(zone)}-tile start zone" if zone else ""),
              type="positive")
    refresh_form()


def _save_map_clicked(picks: dict) -> None:
    from tkinter import filedialog
    from core.maps import save_map
    from desktop.exporting import _dialog
    path = _dialog(filedialog.asksaveasfilename, title="Save this map", initialdir=_maps_folder(),
                   defaultextension=".json", filetypes=[("Map files", "*.json")])
    if not path:
        return
    try:
        save_map(path, painted_grid(picks["rows"], picks["cols"], picks["terrain"]), _live_zone(picks))
    except OSError as exc:
        ui.notify(f"Couldn't save the map: {exc}", type="negative")
        return
    ui.notify(f"Saved {Path(path).name}", type="positive")


def _placement_screen(battle: Battle, refresh_screen) -> None:
    """Before a battle with a party start zone begins: each player places their own character inside
    it (Battle.unplaced, in the party's order), then the battle starts."""
    waiting = battle.unplaced
    ui.label("Placing the party").classes("cinzel text-red-accent").style("font-size: 18px; font-weight: bold;")
    facing = state.placement_facing
    if waiting:
        who = waiting[0]
        ui.label(f"{_char_name(who)}'s player: click a tile inside the green start zone for {_char_name(who)} "
                 "to start on.").style("color: white; font-size: 14px;")
        with ui.row().classes("items-center").style("gap: 4px;"):
            ui.label("Facing:").style("color: #888; font-size: 12px;")
            for way, arrow in _FACING_ARROWS.items():
                ui.button(arrow, on_click=lambda way=way: (setattr(state, "placement_facing", way), refresh_screen())
                          ).classes("dnd-btn" if facing == way else "dnd-btn-ghost").style(
                    "padding: 2px 8px; font-size: 12px; min-width: 0;"
                    + (" box-shadow: 0 0 0 2px white;" if facing == way else "")).tooltip(way)
    else:
        ui.label("Everyone's placed.").style("color: white; font-size: 14px;")

    def tile_clicked(position) -> None:
        if not waiting:
            return
        refusal = battle.placement_refusal(waiting[0], position, facing=facing)
        if refusal is not None:
            ui.notify(placement_message(refusal), type="warning")
            return
        battle.place(waiting[0], position, facing=facing)
        refresh_screen()

    tile = _tile_px(battle)
    zone = battle.ally_zone or frozenset()
    occupants_at = {c.position: [c] for c in battle.combatants if c.position is not None}
    with ui.element("div").style(
        f"display: grid; grid-template-columns: repeat({battle.grid.cols}, {tile}px);"
        f"grid-template-rows: repeat({battle.grid.rows}, {tile}px); gap: 2px; width: fit-content;"
    ):
        for r in range(battle.grid.rows):
            for col in range(battle.grid.cols):
                terrain = battle.grid.get(r, col)
                with ui.element("div").style(
                    f"width: {tile}px; height: {tile}px; background: {_TERRAIN_COLORS.get(terrain, '#1a1a1a')};"
                    f"border: 1px solid #222; box-sizing: border-box; border-radius: 3px; position: relative;"
                    f"cursor: pointer; box-shadow: {_ZONE_OUTLINE if (r, col) in zone else 'none'};"
                ).on("click", lambda position=(r, col): tile_clicked(position)):
                    for occupant in occupants_at.get((r, col), []):
                        _token(battle, occupant)

    players = [c.character for c in battle.combatants
               if places_themselves(c.character) and c.position is not None]
    if players:
        with ui.row().classes("items-center").style("gap: 6px; flex-wrap: wrap;"):
            ui.label("Placed:").style("color: #888; font-size: 12px;")
            for c in players:
                ui.button(f"Move {_char_name(c)}", on_click=lambda c=c: (battle.unplace(c), refresh_screen())).classes(
                    "dnd-btn-ghost").style("padding: 2px 10px; font-size: 11px;")

    async def begin() -> None:
        try:
            await battle.start()
        except ValueError as exc:
            ui.notify(str(exc), type="negative")
            return
        refresh_screen()

    with ui.row().style("gap: 8px; margin-top: 8px;"):
        if not waiting:
            ui.button("Start the battle", on_click=begin).classes("dnd-btn").style("padding: 8px 24px;")
        ui.button("Cancel", on_click=lambda: (setattr(state, "current_battle", None), refresh_screen())).classes(
            "dnd-btn-ghost").style("padding: 8px 24px;").tooltip("Back to setup: nothing has happened yet")


def _tile_px(battle: Battle) -> int:
    """How big the battle screen's tiles are: smaller for a big map, so it still fits."""
    return 34 if max(battle.grid.rows, battle.grid.cols) <= 20 else 24


# ── In battle ─────────────────────────────────────────────────────────────────────

def _battle_screen(refresh_screen) -> None:
    battle: Battle = state.current_battle

    if battle.is_over():
        winner = "Party" if battle.winner() == "allies" else "Enemies"
        ui.label(f"{winner} win!").classes("cinzel text-red-accent").style(
            "font-size: 24px; font-weight: bold;"
        )
        ui.button(
            "End Battle", on_click=lambda: _end_battle(refresh_screen)
        ).classes("dnd-btn").style("padding: 8px 24px; margin-top: 4px;")
        _log_panel(battle)
        return

    current = battle.current.character
    if not battle.current_is_ai:
        state.cpu_stalled = False
    cpu_acting = battle.current_is_ai and not state.cpu_stalled
    if cpu_acting:
        _ensure_cpu_loop(battle)

    with ui.row().classes("items-center").style("gap: 12px; width: 100%; flex-wrap: wrap;"):
        ui.label(f"Round {battle.round}").style("color: #888; font-size: 12px; font-weight: bold;")
        ui.label(f"{_char_name(current)}'s turn").classes("cinzel text-red-accent").style(
            "font-size: 16px; font-weight: bold;"
        )
        puppeteer = battle.controller_of(current)
        if puppeteer is not None:
            ui.label(f"controlled by {_char_name(puppeteer)}").style(
                "color: #aa66cc; font-size: 12px; font-weight: bold;"
            )
        ui.label(f"Attacks: {current.attacks_remaining}").style("color: #aaa; font-size: 12px;")
        ui.label(f"AP: {current.action_points}").style("color: #aaa; font-size: 12px;")
        ui.label(f"Meter: {current.action_meter:.0f}%").style("color: #666; font-size: 11px;")
        if battle.battle_type is BattleType.TACTICS:
            altitude = battle.altitude_of(current)
            ui.label(f"Altitude: {altitude} m" if altitude else "On the ground").style(
                f"color: {'#66aadd' if altitude else '#666'}; font-size: 11px;"
            )
            if battle._combatant_for(current).sprinting:
                ui.label("Sprinting").style("color: #ddaa44; font-size: 11px; font-weight: bold;")
        if cpu_acting:
            level = level_for((puppeteer or current).CPU_diff)
            ui.label(f"CPU acting — level {level.number}, {level.name}…").style(
                "color: #cc8844; font-size: 12px; font-weight: bold; margin-left: auto;"
            )
        else:
            with ui.row().style("gap: 8px; margin-left: auto;"):
                if state.cpu_stalled:
                    ui.button(
                        "End Battle", on_click=lambda: _end_battle(refresh_screen)
                    ).classes("dnd-btn-ghost").style("padding: 4px 14px; font-size: 12px;")
                ui.button(
                    "End Turn", on_click=lambda: _end_turn(battle, refresh_screen)
                ).classes("dnd-btn").style("padding: 4px 14px; font-size: 12px;")

    _turn_order_row(battle)

    with ui.row().style("flex-wrap: wrap; gap: 8px; width: 100%;"):
        for combatant in battle.combatants:
            _combatant_chip(battle, combatant, is_current=combatant.character is current)

    if battle.battle_type is BattleType.TACTICS:
        _grid_panel(battle, refresh_screen, can_move=not cpu_acting)

    if cpu_acting:
        _log_panel(battle)  # the player's controls come back when it's a person's turn
        return

    # Anyone still in the fight, knocked-out party members included (to heal them up, or finish them).
    others = [c.character for c in battle.combatants if c.character is not current and battle.in_fight(c.character)]
    if not others:
        ui.label("No valid targets remain.").style("color: #555; font-style: italic; font-size: 12px;")
    else:
        if current.attack_forms:
            _attack_panel(battle, current, others, refresh_screen)
        if current.actions:
            _action_panel(battle, current, others, refresh_screen)
        if current.locker:
            _item_panel(battle, current, others, refresh_screen)
    if current.traversal_forms:
        _traversal_panel(battle, current, refresh_screen)
    if current.species_data and current.species_data.collects_shapeshifts and current.shapeshift_forms:
        _shapeshift_panel(battle, current, refresh_screen)
    if current.species_data and current.species_data.can_puppeteer:
        _control_panel(battle, current, refresh_screen)
    if battle.battle_type is BattleType.TACTICS:
        _movement_panel(battle, current, refresh_screen)
    _guard_button(battle, current, refresh_screen)

    _log_panel(battle)


def _turn_order_row(battle: Battle) -> None:
    """Who goes when: the initiative order from the current turn round to it again, with where the
    next round starts. Anyone at 0 health is left out (their turns are skipped)."""
    order = battle.turn_order
    if not order:
        return
    with ui.row().classes("items-center").style("gap: 4px; width: 100%; flex-wrap: wrap;"):
        ui.label("Turn order:").style("color: #888; font-size: 11px; font-weight: bold; margin-right: 2px;")
        shown = 0
        for step in range(len(order)):
            index = (battle.turn_index + step) % len(order)
            combatant = order[index]
            character = combatant.character
            if character.health <= 0:
                continue
            if step and index == 0:
                ui.label(f"| Round {battle.round + 1}").style("color: #555; font-size: 10px; margin: 0 4px;")
            elif shown:
                ui.label("›").style("color: #444; font-size: 12px;")
            current = step == 0
            ui.label(_char_name(character)).style(
                f"color: {'#77dd77' if character.ally else '#ff8888'}; font-size: 11px;"
                + (" font-weight: bold; border-bottom: 2px solid #cc2222;" if current else " opacity: 0.8;")
            )
            shown += 1


def _combatant_chip(battle: Battle, combatant, *, is_current: bool) -> None:
    c = combatant.character
    alive = c.health > 0
    standing = battle.standing_of(c)
    status = {"knocked_out": "  (knocked out)", "out": "  (out)", "dead": "  (dead)"}.get(standing, "")
    border = "#cc2222" if is_current else "#333"
    with ui.element("div").classes("dnd-card").style(
        f"padding: 6px 10px; border-color: {border}; opacity: {1.0 if alive else 0.6 if standing == 'knocked_out' else 0.35};"
        " min-width: 140px;"
    ):
        with ui.row().classes("items-center").style("gap: 4px;"):
            ui.label(f"{_char_name(c)}{status}").style(
                f"color: {'#77dd77' if c.ally else '#ff8888'}; font-size: 12px; font-weight: bold;"
                "white-space: nowrap; overflow: hidden; text-overflow: ellipsis;"
            )
            if c.guarding:
                ui.icon("shield").style("color: #4488cc; font-size: 14px;").tooltip("Guarding")
            if c.controlled_by is not None:
                ui.icon("link").style("color: #aa66cc; font-size: 14px;").tooltip(
                    f"{_char_name(c.controlled_by)} will play this character's next turn"
                )
            if not c.ally and not getattr(c, "veins_shown", True):
                # Cosmetic only -- the DM still sees real numbers here, this is just a
                # reminder that a player-facing display shouldn't show this one's HP bar.
                ui.icon("visibility_off").style("color: #666; font-size: 13px;").tooltip(
                    "Health bar hidden on player-facing displays"
                )
        with ui.element("div").classes("stat-bar").style("margin-top: 4px;"):
            pct = (max(0, c.health) / c.max_health * 100) if c.max_health else 0
            ui.element("div").classes("stat-bar-fill").style(f"width: {pct:.0f}%;")
        ui.label(f"{max(0, c.health):.0f}/{c.max_health} HP").style("color: #888; font-size: 10px;")
        if standing == "knocked_out" and battle.death_gauge_of(c) is not None:
            ui.label(f"death gauge {battle.death_gauge_of(c):.0f}/{c.max_health / 2:.0f}").style(
                "color: #cc4444; font-size: 10px;"
            ).tooltip("Healing gets them back up. Damage comes off this instead; at 0 they die.")
        if c.current_shapeshift is not None:
            ui.label(f"as {with_article(c.shapeshift)}").style("color: #aa8844; font-size: 10px;")
        if battle.battle_type is BattleType.TACTICS and battle.altitude_of(c):
            ui.label(f"{battle.altitude_of(c)} m up").style("color: #66aadd; font-size: 10px;")
        if c.ailments:
            ui.label(ailments_text(c.ailments)).style("color: #cc8844; font-size: 10px;")


def _grid_panel(battle: Battle, refresh_screen, *, can_move: bool) -> None:
    grid = battle.grid
    mode = {"moving": False}

    @ui.refreshable
    def grid_ui() -> None:
        current = battle.current.character
        with ui.row().classes("items-center").style("gap: 8px; margin: 4px 0 6px;"):
            ui.label("GRID").style("color: #555; font-size: 10px; font-weight: bold;")
            if can_move:
                ui.button(
                    "Cancel move" if mode["moving"] else "Move",
                    on_click=lambda: (mode.__setitem__("moving", not mode["moving"]), grid_ui.refresh()),
                ).classes("dnd-btn" if mode["moving"] else "dnd-btn-ghost").style(
                    "font-size: 12px; padding: 4px 12px;"
                )
            ui.label(f"{battle.movement_remaining(current):.1f}m left this turn").style(
                "color: #888; font-size: 11px;"
            )

        aimed = _area_preview(battle)
        pick = state.action_pick
        if pick is not None and pick["aiming"]:
            ui.label(f"Click a tile to aim {pick['action'].name} (up to {pick['action'].range} away).").style(
                "color: #ddaa44; font-size: 11px; margin-bottom: 4px;")

        occupants_at: dict = {}  # top-left tile -> everyone whose body starts there, lowest first
        for c in sorted((c for c in battle.combatants if c.position is not None), key=lambda c: c.altitude):
            occupants_at.setdefault(c.position, []).append(c)
        tile = _tile_px(battle)
        with ui.element("div").style(
            f"display: grid; grid-template-columns: repeat({grid.cols}, {tile}px);"
            f"grid-template-rows: repeat({grid.rows}, {tile}px); gap: 2px; width: fit-content;"
        ):
            for r in range(grid.rows):
                for col in range(grid.cols):
                    _grid_cell(battle, (r, col), occupants_at.get((r, col), []), mode, grid_ui, refresh_screen,
                               in_area=(r, col) in aimed)

    grid_ui()


def _area_preview(battle: Battle) -> set:
    """The tiles the Action panel's area Action would cover, to outline on the map (none if the picked
    Action isn't an area one, or isn't aimed yet)."""
    pick = state.action_pick
    current = battle.current.character
    if pick is None or pick["user"] is not current or not pick["action"].area:
        return set()
    return battle.area_tiles(current, pick["action"], pick["center"])


def _grid_cell(battle: Battle, position, occupants: list, mode: dict, grid_ui, refresh_screen, *,
               in_area: bool = False) -> None:
    r, col = position
    terrain = battle.grid.get(r, col)
    bg = _TERRAIN_COLORS.get(terrain, "#1a1a1a")

    def on_click() -> None:
        pick = state.action_pick
        if pick is not None and pick["aiming"]:
            pick.update(center=position, aiming=False)
            refresh_screen()
            return
        if not mode["moving"]:
            return
        outcome = battle.move(battle.current.character, position)
        if not outcome.success:
            ui.notify(f"Can't move there ({outcome.reason.replace('_', ' ')}).", type="negative")
            return
        mode["moving"] = False
        grid_ui.refresh()
        refresh_screen()

    border = "2px solid #ddaa44" if in_area else "1px solid #222"
    tile = _tile_px(battle)
    with ui.element("div").style(
        f"width: {tile}px; height: {tile}px; background: {bg}; border: {border}; box-sizing: border-box;"
        "display: flex; align-items: center; justify-content: center; cursor: pointer;"
        "border-radius: 3px; position: relative;"
    ).on("click", on_click) as cell:
        if terrain != SquareType.DEFAULT:
            cell.tooltip(_TERRAIN_LABELS[terrain])
        for occupant in occupants:
            _token(battle, occupant)


def _token(battle: Battle, occupant) -> None:
    """One body, laid over every tile it covers (34px tiles, 2px gaps) and letting clicks through to
    the tiles underneath. A flyer is drawn over anyone under it, nudged aside, with its height."""
    character = occupant.character
    body = battle.body_of(character)
    is_current = battle.started and character is battle.current.character
    token_color = "#3c9d3c" if character.ally else "#cc2222"
    if battle.is_knocked_out(character):
        token_color = "#2a4a2a"  # knocked out: still there, still targetable
    ring = "2px solid white" if is_current else "1px solid #000"
    if body.altitude:
        ring = ring.replace("solid", "dashed")
    tile = _tile_px(battle)
    width, height = body.cols * tile + (body.cols - 1) * 2 - 10, body.rows * tile + (body.rows - 1) * 2 - 10
    round_ = "50%" if (body.rows, body.cols) == (1, 1) else "12px"
    nudge = 6 if body.altitude else 0
    with ui.element("div").style(
        f"position: absolute; top: {5 - nudge}px; left: {5 + nudge}px; width: {width}px; height: {height}px;"
        f"z-index: {1 + body.altitude}; border-radius: {round_}; background: {token_color}{'cc' if body.altitude else ''};"
        f"border: {ring}; pointer-events: none; display: flex; align-items: center; justify-content: center;"
    ):
        ui.label(_char_name(character)[:1].upper()).style(
            f"color: white; font-size: {12 + 3 * (min(body.rows, body.cols) - 1)}px; font-weight: bold;"
        )
        if body.altitude:
            ui.label(f"↑{body.altitude}").style(
                "position: absolute; bottom: -9px; right: -8px; font-size: 9px; color: #66aadd;"
                "background: #111; border-radius: 4px; padding: 0 2px;"
            )
    ui.label(_FACING_ARROWS[occupant.facing]).style(
        f"position: absolute; font-size: 9px; color: #ccc; pointer-events: none; z-index: {2 + body.altitude};"
        f"{_FACING_OFFSET[occupant.facing]}"
    ).tooltip(f"Facing {occupant.facing}")


# ── Attack / Action / Item / Guard panels ───────────────────────────────────────────

def _element_options(available: list[str]) -> dict:
    return {_NO_ELEMENT: _NO_ELEMENT, **{e: e for e in available}}


def _attack_panel(battle: Battle, current, others: list, refresh_screen) -> None:
    picked = {"form": current.attack_forms[0], "target": others[0], "element": _NO_ELEMENT}

    ui.label("ATTACK").style("color: #555; font-size: 10px; font-weight: bold; margin-top: 6px;")
    with ui.row().classes("items-center").style("gap: 8px; flex-wrap: wrap;"):
        # Each option says how many of the turn's attacks it uses (a form's cost): a Maul's 3 can be a
        # whole turn's worth.
        ui.select(
            {f: f.name + (f" ({f.element})" if f.element else "") + f" · {_attacks_text(f.cost)}"
             for f in current.attack_forms},
            value=picked["form"],
            on_change=lambda e: (picked.__setitem__("form", e.value), attack_cost_note.refresh()),
        ).style(_SELECT_STYLE).props("dense outlined")
        ui.select(
            {c: _char_name(c) for c in others}, value=picked["target"],
            on_change=lambda e: picked.__setitem__("target", e.value),
        ).style(_SELECT_STYLE).props("dense outlined")
        # A form with an element of its own (a Dragonborn's) is never imbued, so only offer imbuing
        # when there's a form it would apply to.
        if current.known_elements and any(f.element is None for f in current.attack_forms):
            ui.select(
                _element_options(current.known_elements), value=picked["element"],
                on_change=lambda e: picked.__setitem__("element", e.value),
            ).style(_SELECT_STYLE).props("dense outlined").tooltip(
                "Costs 3 AP to imbue. Ignored for a form that has an element of its own."
            )
        ui.button(
            "Attack", on_click=lambda: _do_attack(battle, current, picked, refresh_screen)
        ).classes("dnd-btn").style("padding: 4px 16px; font-size: 12px;")

    @ui.refreshable
    def attack_cost_note() -> None:
        form = picked["form"]
        with ui.row().style("gap: 10px; flex-wrap: wrap;"):
            for badge in _form_badges(battle, form):
                ui.label(badge).style("color: #aaa; font-size: 11px;")
        ui.label(_attack_cost_note(current, form.cost)).style(
            f"color: {'#ddaa44' if form.cost >= current.attacks_remaining else '#666'}; font-size: 11px;")

    attack_cost_note()


def _form_badges(battle: Battle, form) -> list[str]:
    """What a weapon/attack form does when it hits: its multipliers and to-hit bonus."""
    return [
        f"damage ×{form.damage_multiplier:g}",
        *([f"×{form.melee_damage_multiplier:g} more within 1 tile"]
          if form.melee_damage_multiplier != 1 and battle.battle_type is BattleType.TACTICS else []),
        f"support ×{form.heal_multiplier:g}",
        f"{form.bonus:+d} to hit",
        *([f"always {form.element}"] if form.element else []),
        f"range {form.range}",
    ]


def _attacks_text(count: int) -> str:
    return f"{count} attack" + ("" if count == 1 else "s")


def _attack_cost_note(current, cost: int) -> str:
    """What using something that costs `cost` attacks does to the rest of this turn."""
    left = current.attacks_remaining
    if cost > left:
        return f"Uses {_attacks_text(cost)}, but you have {left} left this turn."
    if cost == left:
        return f"Uses {_attacks_text(cost)}: your last, so it ends your turn."
    return f"Uses {_attacks_text(cost)}: {_attacks_text(left - cost)} left after it."


async def _do_attack(battle: Battle, user, picked: dict, refresh_screen) -> None:
    element = None if picked["element"] == _NO_ELEMENT or picked["form"].element else picked["element"]
    result = await battle.attack(user, picked["target"], picked["form"], element=element)
    _notify_hit_result("Attack", result)
    refresh_screen()


def _action_panel(battle: Battle, current, others: list, refresh_screen) -> None:
    """Pick an Action, its targets (or, for an area one on the map, where it's aimed) and its elements.
    The choice lives in state.action_pick so it survives the screen redrawing (aiming does that)."""
    picked = state.action_pick
    if picked is None or picked["user"] is not current or picked["action"] not in current.actions:
        action = current.actions[0]
        picked = state.action_pick = {"user": current, "action": action, "targets": [others[0]],
                                      "elements": first_elements(action), "center": None, "aiming": False}
    on_map = battle.battle_type is BattleType.TACTICS

    ui.label("ACTIONS").style("color: #555; font-size: 10px; font-weight: bold; margin-top: 6px;")

    def choose(action) -> None:
        picked.update(action=action, targets=[], elements=first_elements(action), center=None, aiming=False)
        refresh_screen()  # (the map outlines an area Action's tiles)

    @ui.refreshable
    def action_row() -> None:
        action = picked["action"]
        with ui.row().classes("items-center").style("gap: 8px; flex-wrap: wrap;"):
            ui.select({a: a.name for a in current.actions}, value=action, on_change=lambda e: choose(e.value)).style(
                _SELECT_STYLE).props("dense outlined")

            if action.area and on_map:
                if action.area == "target":
                    ui.button(
                        "Cancel aiming" if picked["aiming"] else ("Re-aim" if picked["center"] else "Aim on the map"),
                        on_click=lambda: (picked.update(aiming=not picked["aiming"]), refresh_screen()),
                    ).classes("dnd-btn" if picked["aiming"] else "dnd-btn-ghost").style(
                        "padding: 4px 12px; font-size: 12px;")
            else:
                # A multi-target Action's picker has to be multiple=True in NiceGUI itself: made
                # multiple only through Quasar's props, NiceGUI still treats it as a single choice
                # and a pick never sticks. Its value is then a list (a single one's, one target).
                limit = action.target_limit
                targets = [t for t in picked["targets"] if t in others][:limit]
                picked["targets"] = targets

                def set_targets(value) -> None:
                    chosen = value if isinstance(value, list) else ([value] if value is not None else [])
                    picked["targets"] = chosen[:limit]

                target_select = ui.select(
                    {c: _char_name(c) for c in others},
                    value=targets if limit > 1 else (targets[0] if targets else None),
                    multiple=limit > 1,
                    on_change=lambda e: set_targets(e.value),
                ).style(_SELECT_STYLE).props("dense outlined")
                if limit > 1:
                    target_select.props(f"use-chips max-values={limit}")
                    target_select.props(f'label="Up to {limit} targets"')

            # Every Action has an element (never BASIC). A multi-hit one with several can have a
            # different one per hit: the first is free, each other different one costs 1 more AP.
            def set_element(hit: int | None, value) -> None:
                elements = picked["elements"]
                picked["elements"] = [value] * len(elements) if hit is None else [
                    value if i == hit else e for i, e in enumerate(elements)]
                cost_label.refresh()

            per_hit = action.hits > 1 and len(action.available_elements) > 1
            for hit in (range(action.hits) if per_hit else [None]):
                select = ui.select(
                    {e: e for e in action.available_elements},
                    value=picked["elements"][hit or 0],
                    on_change=lambda e, hit=hit: set_element(hit, e.value),
                ).style(_SELECT_STYLE).props("dense outlined")
                if per_hit:
                    select.props(f'label="Hit {hit + 1}"')

            @ui.refreshable
            def cost_label() -> None:
                cost = battle.action_cost(action, elements=picked["elements"])
                extra = cost - action.cost
                ui.label(f"{cost} AP" + (f" (+{extra} for elements)" if extra else "")
                         + f" · {_attacks_text(action.attacks)}").style("color: #aaa; font-size: 11px;")

            cost_label()

            ui.button(
                "Use Action",
                on_click=lambda: _do_action(battle, current, picked, refresh_screen),
            ).classes("dnd-btn").style("padding: 4px 16px; font-size: 12px;")

        if action.area and on_map:
            if action.area == "target" and picked["center"] is None:
                hint_text = "Not aimed yet."
            else:
                caught = battle.area_targets(current, action, picked["center"])
                where = ("around you" if action.area == "user" else "along your rush" if action.area == "path"
                         else f"around row {picked['center'][0] + 1}, column {picked['center'][1] + 1}")
                hint_text = (f"{action.radius:g}m {where}: catches "
                             + (", ".join(_char_name(c) for c in caught) if caught else "nobody")
                             + ". Teammates get its support, enemies its damage.")
            ui.label(hint_text).style("color: #ddaa44; font-size: 11px;")

        ui.label(_attack_cost_note(current, action.attacks)).style(
            f"color: {'#ddaa44' if action.attacks >= current.attacks_remaining else '#666'}; font-size: 11px;")
        if action.description:
            ui.label(action.description).style("color: #666; font-size: 11px;")

        with ui.row().style("gap: 10px; flex-wrap: wrap;"):
            for badge in [
                f"{action.hits} hit" + ("" if action.hits == 1 else "s"),
                f"damage ×{action.damage_multiplier:g}",
                f"support ×{action.heal_multiplier:g}",
                f"{action.bonus:+d} to hit",
                *([f"{ailment} {chance}%" for ailment, chance, _ in action.inflict_ailments]),
                *([f"cures {', '.join(action.cure_ailments)}"] if action.cure_ailments else []),
            ]:
                ui.label(badge).style("color: #aaa; font-size: 11px;")
        with ui.row().style("gap: 10px; flex-wrap: wrap;"):
            for badge in [
                *([area_text(action)] if action.area else []),
                *([] if action.area in ("user", "path") else [f"range {action.range}"]),
                *([f"needs {action.requires_form}"] if action.requires_form else []),
                *([f"ends in {action.end_form}"] if action.end_form else []),
                *([f"pushes self {action.self_move[0]} {action.self_move[1]}"] if action.self_move else []),
                *([f"pushes target {action.target_move[0]} {action.target_move[1]}"] if action.target_move else []),
            ]:
                ui.label(badge).style("color: #555; font-size: 10px;")

    action_row()


async def _do_action(battle: Battle, user, picked: dict, refresh_screen) -> None:
    action = picked["action"]
    on_map = bool(action.area) and battle.battle_type is BattleType.TACTICS
    targets = [] if on_map else (picked["targets"] or [])
    if not on_map and not targets:
        ui.notify("Pick at least one target.", type="negative")
        return
    if on_map and action.area == "target" and picked["center"] is None:
        ui.notify("Aim it first: press Aim on the map, then click a tile.", type="negative")
        return
    outcome = await battle.use_action(user, targets, action, elements=picked["elements"], center=picked["center"])
    for text, kind in action_messages(action, outcome):
        ui.notify(text, type=kind)
    if outcome.success:
        state.action_pick = None
    refresh_screen()


def _item_panel(battle: Battle, current, others: list, refresh_screen) -> None:
    self_and_others = [current, *others]
    picked = {"item": current.locker[0], "target": current}

    ui.label("ITEMS").style("color: #555; font-size: 10px; font-weight: bold; margin-top: 6px;")
    with ui.row().classes("items-center").style("gap: 8px; flex-wrap: wrap;"):
        ui.select(
            {i: i.name for i in current.locker}, value=picked["item"],
            on_change=lambda e: picked.__setitem__("item", e.value),
        ).style(_SELECT_STYLE).props("dense outlined")
        ui.select(
            {c: ("Yourself" if c is current else _char_name(c)) for c in self_and_others}, value=picked["target"],
            on_change=lambda e: picked.__setitem__("target", e.value),
        ).style(_SELECT_STYLE).props("dense outlined")
        ui.button(
            "Use Item", on_click=lambda: _do_item(battle, current, picked, refresh_screen)
        ).classes("dnd-btn").style("padding: 4px 16px; font-size: 12px;")


async def _do_item(battle: Battle, user, picked: dict, refresh_screen) -> None:
    outcome = battle.use_item(user, picked["target"], picked["item"])
    if outcome.success:
        ui.notify(f"Used {picked['item'].name}.", type="positive")
    else:
        ui.notify(*refusal_message(outcome.reason))
    refresh_screen()


def _traversal_panel(battle: Battle, current, refresh_screen) -> None:
    """Origins: change traversal form — once per turn, free, doesn't end the turn. Traversal forms
    are for getting around the map, so they're not in the attack list — see BATTLE_RULES.md."""
    ui.label("TRAVERSAL FORM").style("color: #555; font-size: 10px; font-weight: bold; margin-top: 6px;")
    available = battle.can_switch_traversal_form(current)
    none = "— none —"
    picked = {"name": current.traversal_form or none}
    with ui.row().classes("items-center").style("gap: 8px; flex-wrap: wrap;"):
        ui.select(
            {none: none, **{f.name: f"{f.name} ({traversal_effects(f)})" for f in current.traversal_forms}},
            value=picked["name"], on_change=lambda e: picked.__setitem__("name", e.value),
        ).style(_SELECT_STYLE + "min-width: 260px;").props("dense outlined")
        button = ui.button(
            "Switch", on_click=lambda: _do_switch(battle, current, None if picked["name"] == none else picked["name"],
                                                  refresh_screen),
        ).classes("dnd-btn").style("padding: 4px 16px; font-size: 12px;")
        if not available:
            button.disable()
    ui.label(("Once per turn; costs nothing and doesn't end your turn. " if available else "Already switched this turn. ")
             + "You take on the affinities of the form you're in when your turn ends.").style(
        "color: #666; font-size: 11px;"
    )


def _shapeshift_panel(battle: Battle, current, refresh_screen) -> None:
    """Skinwalkers: turn into one of the shapeshifts they've collected, or back into their own body —
    once per turn, free, doesn't end the turn. See BATTLE_RULES.md's "Species" section."""
    ui.label("SHAPESHIFT").style("color: #555; font-size: 10px; font-weight: bold; margin-top: 6px;")
    available = battle.can_switch_shapeshift(current)
    own = "— own body —"
    picked = {"name": current.shapeshift or own}
    options = {own: own, **{name: f"{name} ({shapeshift_summary(SHAPESHIFT_POOL[name])})"
                            for name in current.shapeshift_forms if name in SHAPESHIFT_POOL}}
    with ui.row().classes("items-center").style("gap: 8px; flex-wrap: wrap;"):
        ui.select(options, value=picked["name"], with_input=True,
                  on_change=lambda e: picked.__setitem__("name", e.value)).style(
            _SELECT_STYLE + "min-width: 320px;"
        ).props("dense outlined")
        button = ui.button(
            "Shapeshift", on_click=lambda: _do_shapeshift(battle, current, None if picked["name"] == own else picked["name"],
                                                          refresh_screen),
        ).classes("dnd-btn").style("padding: 4px 16px; font-size: 12px;")
        if not available:
            button.disable()
    ui.label(("Once per turn; costs nothing and doesn't end your turn. A bigger body needs room around you. "
              if available else "Already switched this turn. ")
             + "You take on the shape's affinities when your turn ends.").style("color: #666; font-size: 11px;")


async def _do_shapeshift(battle: Battle, user, name, refresh_screen) -> None:
    outcome = battle.switch_shapeshift(user, name)
    if outcome.success:
        ui.notify(f"{_char_name(user)} turns into {with_article(name)}." if name else f"{_char_name(user)} returns to their own body.",
                  type="info")
    else:
        ui.notify(*refusal_message(outcome.reason))
    refresh_screen()


async def _do_switch(battle: Battle, user, name, refresh_screen) -> None:
    outcome = battle.switch_traversal_form(user, name)
    if outcome.success:
        ui.notify(f"{_char_name(user)} switches to {name}." if name else f"{_char_name(user)} leaves their traversal form.", type="info")
    else:
        ui.notify(*refusal_message(outcome.reason))
    refresh_screen()


def _control_panel(battle: Battle, current, refresh_screen) -> None:
    """Puppeteers only: spend a full action (and the target's control cost in AP) to take over an
    opponent's next turn — see BATTLE_RULES.md's "Species" section."""
    ui.label("TAKE CONTROL").style("color: #555; font-size: 10px; font-weight: bold; margin-top: 6px;")
    targets = battle.control_targets(current)
    if not targets:
        ui.label("Nothing here can be taken over.").style("color: #555; font-style: italic; font-size: 12px;")
        return
    picked = {"target": targets[0]}
    with ui.row().classes("items-center").style("gap: 8px; flex-wrap: wrap;"):
        ui.select(
            {c: f"{_char_name(c)} ({c.control_cost} AP, difficulty {c.puppet_difficulty:g})" for c in targets},
            value=picked["target"],
            on_change=lambda e: picked.__setitem__("target", e.value),
        ).style(_SELECT_STYLE).props("dense outlined")
        ui.button(
            "Take control", on_click=lambda: _do_control(battle, current, picked, refresh_screen)
        ).classes("dnd-btn").style("padding: 4px 16px; font-size: 12px;")
    ui.label(
        "A full action: it ends your turn, and you roll Charisma against the difficulty — if you "
        "succeed, you play that character's next turn."
    ).style(
        "color: #666; font-size: 11px;"
    )


async def _do_control(battle: Battle, user, picked: dict, refresh_screen) -> None:
    outcome = await battle.take_control(user, picked["target"])
    if outcome.success and outcome.controlled:
        ui.notify(
            f"{_char_name(user)} takes control of {_char_name(picked['target'])} "
            f"(Charisma {outcome.roll} vs {outcome.difficulty:g}).", type="info",
        )
    elif outcome.success:
        ui.notify(
            f"{_char_name(user)} fails to take control of {_char_name(picked['target'])} "
            f"(Charisma {outcome.roll} vs {outcome.difficulty:g}).", type="warning",
        )
    else:
        ui.notify(*refusal_message(outcome.reason))
    refresh_screen()


def _movement_panel(battle: Battle, current, refresh_screen) -> None:
    """Tactics: sprinting, and for a flyer, going up and down. See BATTLE_RULES.md's "Movement & speed"."""
    ui.label("MOVEMENT").style("color: #555; font-size: 10px; font-weight: bold; margin-top: 6px;")
    with ui.row().classes("items-center").style("gap: 8px; flex-wrap: wrap;"):
        refusal = battle.sprint_refusal(current)
        sprint = ui.button(
            f"Sprint ({SPRINT_AP_COST} AP)", on_click=lambda: _do(battle.sprint(current), refresh_screen),
        ).classes("dnd-btn-ghost").style("padding: 4px 14px; font-size: 12px;").tooltip(
            f"Speed ×{SPRINT_SPEED_MULTIPLIER} for the rest of the turn, and you can take off however slow you are. "
            "You can't guard after sprinting."
        )
        if refusal:
            sprint.disable()
        if battle.movement_mode(current) == FLY:
            picked = {"altitude": battle.altitude_of(current)}
            ui.number(
                "Altitude (m)", value=picked["altitude"], min=0, max=MAX_ALTITUDE, step=1,
                on_change=lambda e: picked.__setitem__("altitude", int(e.value or 0)),
            ).style("width: 110px;").props("dense outlined")
            ui.button(
                "Fly", on_click=lambda: _do(battle.change_altitude(current, picked["altitude"]), refresh_screen),
            ).classes("dnd-btn").style("padding: 4px 16px; font-size: 12px;")
    if battle.movement_mode(current) == FLY:
        speed = battle.base_speed_of(current)
        ui.label(
            f"Each meter up or down costs 1 movement. Taking off needs {TAKEOFF_SPEED} speed (yours: {speed}) "
            "or a sprint." + ("" if battle.altitude_of(current) else (" You can take off now." if battle.can_take_off(current) else ""))
        ).style("color: #666; font-size: 11px;")


def _do(outcome, refresh_screen) -> None:
    if not outcome.success:
        ui.notify(*refusal_message(outcome.reason))
    refresh_screen()


def _guard_button(battle: Battle, current, refresh_screen) -> None:
    ui.button(
        "Guard", on_click=lambda: _do_guard(battle, current, refresh_screen)
    ).classes("dnd-btn-ghost").style("padding: 4px 16px; font-size: 12px; color: #4488cc; margin-top: 6px;")


async def _do_guard(battle: Battle, current, refresh_screen) -> None:
    outcome = battle.guard(current)
    if outcome.success:
        ui.notify(f"{_char_name(current)} guards.", type="info")
    else:
        ui.notify(f"Can't guard ({outcome.reason.replace('_', ' ')}).", type="negative")
    refresh_screen()


def _notify_hit_result(label: str, result) -> None:
    for text, kind in hit_messages(label, result):
        ui.notify(text, type=kind)


# ── End turn / battle / log ──────────────────────────────────────────────────────

async def _end_turn(battle: Battle, refresh_screen) -> None:
    battle.pass_turn(battle.current.character)
    state.cpu_stalled = False
    refresh_screen()


def _end_battle(refresh_screen) -> None:
    if state.current_battle is not None and not state.current_battle_is_test:
        state.current_battle.aftermath()  # the dead stay dead; those who left come back (real battles only)
    state.current_battle = None
    state.action_pick = None
    state.current_battle_is_test = False
    state.cpu_stalled = False
    refresh_screen()


def _log_panel(battle: Battle) -> None:
    ui.label("LOG").style("color: #555; font-size: 10px; font-weight: bold; margin-top: 4px;")
    with ui.column().style("gap: 2px; max-height: 140px; overflow-y: auto; width: 100%;"):
        for entry in reversed(battle.log[-30:]):
            ui.label(entry).style("color: #888; font-size: 11px;")
