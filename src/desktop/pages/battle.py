"""
Battle screen — DM-run TACTICS or STRATEGY combat. See BATTLE_RULES.md for the ruleset;
core/battle.py is where it's actually implemented — this file is just the UI over it.

Setup screen (no battle in progress): pick battle type, allies, enemies, grid size and paint
its terrain (TACTICS only), then Start. Attacks-per-turn is no longer a battle-wide setting — it's
each character's own `attack_limit` (see BATTLE_RULES.md), edited on their character sheet.

In-battle screen: turn/round header, turn order, HP + status strip, map (TACTICS only — the lit
tiles are where the person whose turn it is can move, for free until they act: see
Battle.reposition; clicking someone picks them as a target; hovering anyone shows their
affinities), then Attack / Action / Item / Take control / Guard buttons, each opening its own
panel, and the battle log. Damage, heals, ailments and misses float over whoever they happen to. Both modes share this exact UI; only core.battle.Battle's range checks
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

At a table (core/table_battle.py), a real battle also opens on every player's app, and players take their own
characters' turns there: this screen then has no controls, but a button to play the turn here instead.
/table_battle (`table_battle_view`) is that battle in a player's app: the same screen over a TableBattle
(`battle.players_view`), with controls on their own turns only.
"""
import asyncio
import json
import time
from pathlib import Path

from nicegui import context, ui

import desktop.state as state
from desktop import roll_calls
from core.battle import Battle, BattleType
from core.cpu.levels import level_for
from core.attack_forms import FLY
from core.grid import (
    MAX_ALTITUDE, SPRINT_AP_COST, SPRINT_SPEED_MULTIPLIER, TAKEOFF_SPEED, SquareType,
)
from core.battle_setup import (
    AFFINITY_COLORS, ENEMY_SPEEDS, FACING_ARROWS, MAX_GRID_SIZE, MAX_QUIET_CPU_TURNS, MIN_GRID_SIZE, NO_ELEMENT,
    TERRAIN_COLORS, TERRAIN_LABELS, action_messages, affinities, area_summary, display_name, enemy_speed,
    enemy_step_delay, first_elements, health_text, hit_messages, new_battle, painted_grid, picked_targets, placement_message,
    places_themselves, refusal_message, settled, starting_spots, step_report, take_popups, target_limit, toggle_target,
    turn_pick_for,
)
from core.describe import (
    action_hit_badges, action_reach_badges, ailments_text, area_text, attack_cost_note, attacks_text, form_hit_badges,
)
from core.shapeshifts import SHAPESHIFT_POOL, with_article
from desktop.species_ui import shapeshift_summary, traversal_effects
from core.i18n import options, save_options, t
from core.store import characters, ensure_loaded
# The DM Operator's Music panel, the same one: it follows whatever the music player is doing, so a
# song started there keeps going here (the app is one page) and can be changed from either.
from desktop.pages.dm_operator import _music_panel as music_panel
from desktop.table import table, watch
from desktop.table_battle import joined, shared

# Shared with the mobile app (core/battle_setup.py).
_TERRAIN_COLORS, _TERRAIN_LABELS = TERRAIN_COLORS, TERRAIN_LABELS
_MIN_GRID_SIZE, _MAX_GRID_SIZE = MIN_GRID_SIZE, MAX_GRID_SIZE
_SELECT_STYLE = "background: #1e1e1e; color: white; min-width: 130px;"
_NO_ELEMENT = NO_ELEMENT
_CHOSEN = " box-shadow: 0 0 0 2px #111, 0 0 0 4px #ffd54a;"  # the picked mode/form button

_FACING_ARROWS = FACING_ARROWS
_FACING_OFFSET = {
    "up":    "top: -2px; left: 50%; transform: translateX(-50%);",
    "down":  "bottom: -2px; left: 50%; transform: translateX(-50%);",
    "left":  "left: -2px; top: 50%; transform: translateY(-50%);",
    "right": "right: -2px; top: 50%; transform: translateY(-50%);",
}


_char_name = display_name
_WAIT_TICK = 0.1  # how often a wait looks at Next and the speed setting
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


def _screen_showing(battle: Battle) -> bool:
    return state.current_battle is battle and state.battle_screen is not None and not state.battle_screen[0].is_deleted


async def _wait_for_next_step(battle: Battle) -> None:
    """Wait as long as the enemy speed says, or until Next is clicked. The setting is read all along, so
    changing it counts at once. No waiting once it's a person's turn. Leaving the screen stops the loop
    here with state.cpu_waiting still on, so coming back waits again before anything else happens."""
    state.cpu_waiting, state.cpu_next = True, False
    started = time.monotonic()
    while battle.current_is_ai and not battle.is_over() and not state.cpu_next:
        delay = enemy_step_delay()
        if delay is not None and time.monotonic() - started >= delay:
            break
        await asyncio.sleep(_WAIT_TICK)
        if not _screen_showing(battle):
            raise _ScreenGone
    state.cpu_waiting = state.cpu_next = False


async def _run_cpu_turns(battle: Battle, client) -> None:
    """Play out however many CPU turns come up in a row, redrawing and waiting after each thing they
    do (_wait_for_next_step), until it's a person's turn. Under client.content so that the dice dialog for a person's
    counter-attack survives leaving the battle screen."""
    with client.content:
        def total_health() -> int:
            return sum(c.character.health for c in battle.combatants)

        mark, actor = len(battle.log), battle.current.character

        async def after_step() -> None:
            nonlocal mark, actor
            state.cpu_report = (battle, _char_name(actor), step_report(battle, mark), len(battle.log))
            mark, actor = len(battle.log), battle.current.character
            _redraw_battle_screen(battle)
            await _wait_for_next_step(battle)

        try:
            if state.cpu_waiting:
                await _wait_for_next_step(battle)  # the screen was left during a wait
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


# Every redraw (any button, anything a CPU does) empties the scrolling part of the screen and fills it
# again, which would throw it back to the top. This puts it back where the person left it, or as near as
# a page that got shorter allows. Scrolls while it's being redrawn are the emptying, not the person, so
# where it is only counts again once nothing's changed for a moment. (No // comments in here either: see
# _POPUP_JS.)
_KEEP_SCROLL_JS = """
(function attach(tries) {
  const el = document.getElementById('__ID__');
  if (!el) { if (tries) setTimeout(() => attach(tries - 1), 100); return; }
  let redrawing = null;
  el._keep = el.scrollTop;
  el.addEventListener('scroll', () => { if (!redrawing) el._keep = el.scrollTop; });
  new MutationObserver(() => {
    const to = Math.min(el._keep, el.scrollHeight - el.clientHeight);
    if (el.scrollTop < to) el.scrollTop = to;
    clearTimeout(redrawing);
    redrawing = setTimeout(() => { redrawing = null; el._keep = el.scrollTop; }, 500);
  }).observe(el, { childList: true, subtree: true });
})(50);
"""
_SCROLL_TOP_JS = "(() => { const el = document.getElementById('__ID__'); if (el) { el._keep = 0; el.scrollTop = 0; } })()"


def test_battle_view() -> None:
    """/test_battle — the battle screen in test mode (see the module docstring)."""
    battle_view(test=True)


def battle_view(test: bool = False) -> None:
    ui.query("body").style("margin: 0; overflow: hidden;")
    ui.query(".q-page").style("display: flex; flex-direction: column; height: 100vh;")

    if state.current_battle is None:
        ensure_loaded()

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
        _speed_picker()

    # Music, folded away until wanted. It sits outside screen() below, which redraws after every
    # move: drawn in there, the panel would be rebuilt (and its controls reset) all the time.
    with ui.expansion("Music", icon="music_note").classes("w-full").style(
        "flex-shrink: 0; padding: 0 16px; color: #aaa;"
    ):
        music_panel(context.client, grid_style="width: 100%; max-height: 45vh;")

    with ui.column().style("flex: 1; min-height: 0; overflow-y: auto; padding: 16px; gap: 12px; width: 100%;") as body:
        shown = None  # which screen was drawn last: setup, placement or the battle itself

        @ui.refreshable
        def screen() -> None:
            nonlocal shown
            battle = state.current_battle
            now = "setup" if battle is None else "battle" if battle.started else "placement"
            if shown not in (None, now):
                ui.run_javascript(_SCROLL_TOP_JS.replace("__ID__", body.html_id))  # a new screen starts at the top
            shown = now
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
                    _battle_screen(state.current_battle, screen.refresh)

        state.battle_screen = (body, screen.refresh)
        screen()
    ui.run_javascript(_KEEP_SCROLL_JS.replace("__ID__", body.html_id))


def table_battle_view() -> None:
    """/table_battle: the DM's battle, in a player's app."""
    ui.query("body").style("margin: 0; overflow: hidden;")
    ui.query(".q-page").style("display: flex; flex-direction: column; height: 100vh;")
    with ui.row().classes("w-full items-center").style("padding: 8px 16px 8px 8px; gap: 4px; flex-shrink: 0;"):
        ui.button(icon="arrow_back", on_click=lambda: ui.navigate.to("/tables")).props("flat round").style(
            "color: white;")
        ui.label("BATTLE").classes("cinzel").style("font-size: 22px; font-weight: bold; color: #cc2222;")

    with ui.column().style("flex: 1; min-height: 0; overflow-y: auto; padding: 16px; gap: 12px; width: 100%;") as body:
        @ui.refreshable
        def screen() -> None:
            battle = joined.battle
            if battle is None:
                ui.label("There's no battle at the table.").style("color: #888;")
            elif not battle.started:
                _placement_screen(battle, screen.refresh)
            else:
                _battle_screen(battle, screen.refresh)

        screen()
    watch(joined, body, screen.refresh)
    ui.run_javascript(_KEEP_SCROLL_JS.replace("__ID__", body.html_id))


def _speed_picker() -> None:
    """The enemy speed setting (it's in the title screen's Options too). Outside the part of the screen
    that's redrawn, so it can be changed in the middle of a demon's turn."""
    def pick(event) -> None:
        options["enemy_speed"] = event.value
        save_options()

    with ui.row().classes("items-center").style("margin-left: auto; gap: 8px;"):
        ui.label(t("enemy_speed")).style("color: #888; font-size: 12px;")
        ui.select({key: label for key, (label, _) in ENEMY_SPEEDS.items()}, value=enemy_speed(), on_change=pick).props(
            "dense outlined dark").style(_SELECT_STYLE).tooltip(
            "How long to wait after each thing a CPU-controlled character does")


def _report_panel(battle: Battle, *, cpu_acting: bool) -> None:
    """What the CPU just did, in plain sight until anything else happens, with the button that moves on
    to the next thing. Beside the map (under it in a narrow window), so its length never moves the map."""
    who, lines = None, []
    if battle.players_view:
        who, lines = battle.report or (None, [])
    elif state.cpu_report is not None:
        reported, name, said, length = state.cpu_report
        if reported is battle and length == len(battle.log):
            who, lines = name, said
    if not lines and not cpu_acting:
        return
    with ui.column().style("flex: 1 1 260px; min-width: 0; max-height: 420px; overflow-y: auto; gap: 4px; "
                           "padding: 8px 12px; background: #1c1412; border-left: 3px solid #cc8844; border-radius: 4px;"):
        if cpu_acting:
            ui.button("Next", icon="skip_next", on_click=lambda: setattr(state, "cpu_next", True)).classes(
                "dnd-btn").style("padding: 4px 14px; font-size: 12px;").tooltip(
                "On to the next thing the CPU does, without waiting")
        if lines:
            ui.label(f"{who} just acted").style("color: #cc8844; font-size: 12px; font-weight: bold;")
        for line in lines:
            ui.label(line).style("color: #eee; font-size: 14px;")


# ── Setup ─────────────────────────────────────────────────────────────────────────

def _pool(test: bool) -> list:
    """Who can be picked: the roster, or for the DM of a table, the party they've put together there and
    their own enemies (in a test battle, everyone at the table and everyone in the roster)."""
    if not table.active:
        return list(characters)
    if test:
        there = table.everyone()
        return there + [c for c in characters if not any(c is other for other in there)]
    return table.party_members() + [c for c in characters if not c.ally]


def _setup_screen(refresh_screen, test: bool = False) -> None:
    picks = {
        "type": "TACTICS",
        # At a table, the party the DM put together is who's fighting unless they say otherwise.
        "allies": {c for c in table.party_members() if not c.dead} if table.active and not test else set(),
        "enemies": set(), "rows": 6, "cols": 6,
        "pool": lambda: _pool(test),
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
                    on_side = [c for c in _pool(test) if not c.dead and (test or c.ally is side)]
                    if not on_side:
                        ui.label(
                            "No saved characters." if test
                            else "Nobody's in the party yet: add players' characters in the DM Operator."
                            if side and table.active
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
    start = ui.button(
        "Start Test Battle" if test else "Start Battle",
        on_click=lambda: _once(start, _start_battle(picks, refresh_screen, test)),
    ).classes("dnd-btn").style("padding: 8px 24px;")


async def _once(button: ui.button, starting) -> None:
    """Await `starting` with its button off, so a double click can't start two battles, each asking
    for its own initiative rolls."""
    if not button.enabled:
        starting.close()
        return
    button.disable()
    try:
        await starting
    finally:
        if not button.is_deleted:
            button.enable()


async def _start_battle(picks: dict, refresh_screen, test: bool = False) -> None:
    # In the roster's order, so who starts where doesn't depend on the order boxes were ticked.
    pool = _pool(test)
    allies = [c for c in pool if c in picks["allies"]]
    enemies = [c for c in pool if c in picks["enemies"]]
    battle_type = BattleType.TACTICS if picks["type"] == "TACTICS" else BattleType.STRATEGY
    try:
        battle = new_battle(battle_type, allies, enemies, test=test, fallen_leave=picks["fallen_leave"],
                            grid=painted_grid(picks["rows"], picks["cols"], picks["terrain"]),
                            placements=_live_placements(picks), ally_zone=_live_zone(picks))
        if not test:
            shared.show(battle)  # on the players' apps, before their initiative's asked for
        if not battle.unplaced:  # otherwise the players place their characters first (_placement_screen)
            await battle.start()
    except ValueError as exc:
        shared.end()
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
    pool = picks["pool"]()
    ui.label("Pick a character, then click the tile where it starts (its top-left tile, for a big body). "
             "Players place their own characters when the battle starts; anyone you don't place is "
             "placed automatically.").style("color: #888; font-size: 12px; max-width: 640px;")
    mine = [(team, c) for team in ("enemies", "allies") for c in pool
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
    it (Battle.unplaced, in the party's order), then the battle starts. At a table they do it in their own
    app (which shows this too, for their own characters), or the DM does it here."""
    view = battle.players_view
    waiting = [c for c in battle.unplaced if not view or battle.is_mine(c)]
    if battle.grid is None:  # a player's app, while initiative's rolled in a Strategy battle
        ui.label(battle.waiting_for).style("color: white; font-size: 14px;")
        return
    ui.label("Placing the party").classes("cinzel text-red-accent").style("font-size: 18px; font-weight: bold;")
    facing = state.placement_facing
    if waiting:
        who = waiting[0]
        placer = None if view else shared.placed_by(who)
        ui.label(f"{placer} is placing {_char_name(who)} in their own app. You can also do it here: click a tile "
                 "inside the green start zone." if placer else
                 f"{'Click' if view else _char_name(who) + chr(39) + 's player: click'} a tile inside the green start "
                 f"zone for {_char_name(who)} to start on.").style("color: white; font-size: 14px;")
        with ui.row().classes("items-center").style("gap: 4px;"):
            ui.label("Facing:").style("color: #888; font-size: 12px;")
            for way, arrow in _FACING_ARROWS.items():
                ui.button(arrow, on_click=lambda way=way: (setattr(state, "placement_facing", way), refresh_screen())
                          ).classes("dnd-btn" if facing == way else "dnd-btn-ghost").style(
                    "padding: 2px 8px; font-size: 12px; min-width: 0;"
                    + (" box-shadow: 0 0 0 2px white;" if facing == way else "")).tooltip(way)
    else:
        ui.label(battle.waiting_for if view else "Everyone's placed.").style("color: white; font-size: 14px;")

    async def tile_clicked(position) -> None:
        if not waiting:
            return
        refusal = battle.placement_refusal(waiting[0], position, facing=facing)
        if refusal is not None:
            ui.notify(placement_message(refusal), type="warning")
            return
        placed = await settled(battle.place(waiting[0], position, facing=facing))
        if placed is not None and not placed.success:
            _notify(placement_message(placed.reason), type="warning")
        refresh_screen()

    async def pick_up(character) -> None:
        await settled(battle.unplace(character))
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
               if places_themselves(c.character) and c.position is not None
               and (not view or battle.is_mine(c.character))]
    if players and not battle.starting:
        with ui.row().classes("items-center").style("gap: 6px; flex-wrap: wrap;"):
            ui.label("Placed:").style("color: #888; font-size: 12px;")
            for c in players:
                ui.button(f"Move {_char_name(c)}", on_click=lambda c=c: pick_up(c)).classes(
                    "dnd-btn-ghost").style("padding: 2px 10px; font-size: 11px;")

    if view:
        return

    async def begin() -> None:
        try:
            await battle.start()
        except ValueError as exc:
            ui.notify(str(exc), type="negative")
            return
        refresh_screen()

    with ui.row().style("gap: 8px; margin-top: 8px;"):
        if not waiting:
            start = ui.button("Start the battle", on_click=lambda: _once(start, begin())).classes(
                "dnd-btn").style("padding: 8px 24px;")
        ui.button("Cancel", on_click=lambda: (shared.end(), setattr(state, "current_battle", None), refresh_screen())).classes(
            "dnd-btn-ghost").style("padding: 8px 24px;").tooltip("Back to setup: nothing has happened yet")


def _tile_px(battle: Battle) -> int:
    """How big the battle screen's tiles are: smaller for a big map, so it still fits."""
    return 34 if max(battle.grid.rows, battle.grid.cols) <= 20 else 24


def _notify(text: str, type: str = "info") -> None:
    """ui.notify, also when what was pressed has been redrawn since (a player waits for the DM's app)."""
    try:
        ui.notify(text, type=type)
    except RuntimeError:
        roll_calls.notify(text, type)


# ── In battle ─────────────────────────────────────────────────────────────────────

def _battle_screen(battle: Battle, refresh_screen) -> None:
    view = battle.players_view  # a player's app, showing the DM's battle

    if battle.is_over():
        winner = "Party" if battle.winner() == "allies" else "Enemies"
        ui.label(f"{winner} win!").classes("cinzel text-red-accent").style(
            "font-size: 24px; font-weight: bold;"
        )
        if view:
            ui.label(battle.waiting_for).style("color: #888; font-size: 13px;")
        else:
            ui.button(
                "End Battle", on_click=lambda: _end_battle(refresh_screen)
            ).classes("dnd-btn").style("padding: 8px 24px; margin-top: 4px;")
        _log_panel(battle)
        _show_events(battle)
        return

    current = battle.current.character
    if view:
        cpu_acting, player, watching = False, None, not battle.my_turn
    else:
        if not battle.current_is_ai:
            state.cpu_stalled = False
        cpu_acting = battle.current_is_ai and not state.cpu_stalled
        player = shared.played_by(battle)  # who's playing this turn in their own app, if anyone
        watching = cpu_acting or player is not None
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
        if not view or current.ally or battle.my_turn:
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
        elif player is not None:
            ui.label(f"{player} is playing this turn in their own app").style(
                "color: #77dd77; font-size: 12px; font-weight: bold; margin-left: auto;")
            ui.button("Play it here instead", on_click=_take_over).classes("dnd-btn-ghost").style(
                "padding: 4px 14px; font-size: 12px;")
        elif watching:
            ui.label(battle.waiting_for).style(
                "color: #cc8844; font-size: 12px; font-weight: bold; margin-left: auto;")
        else:
            with ui.row().style("gap: 8px; margin-left: auto;"):
                if state.cpu_stalled and not view:
                    ui.button(
                        "End Battle", on_click=lambda: _end_battle(refresh_screen)
                    ).classes("dnd-btn-ghost").style("padding: 4px 14px; font-size: 12px;")
                ui.button(
                    "End Turn", on_click=lambda: _end_turn(battle, refresh_screen)
                ).classes("dnd-btn").style("padding: 4px 14px; font-size: 12px;")

    late = None if view else shared.late(battle)
    if late is not None:
        ui.label(f"{late}'s app hasn't opened the battle: it, or the server, may be an older version. "
                 "You can play their turn here.").style("color: #d4a017; font-size: 12px;")

    _turn_order_row(battle)

    with ui.row().style("flex-wrap: wrap; gap: 8px; width: 100%;"):
        for combatant in battle.combatants:
            _combatant_chip(battle, combatant, is_current=combatant.character is current)

    with ui.row().style("width: 100%; gap: 16px; align-items: flex-start;"):
        if battle.battle_type is BattleType.TACTICS:
            with ui.element("div"):
                _grid_panel(battle, refresh_screen, interactive=not watching)
        _report_panel(battle, cpu_acting=cpu_acting)

    if watching:
        _log_panel(battle)  # the controls come back when it's a person's turn here
        _show_events(battle)
        return

    # Anyone still in the fight, knocked-out party members included (to heal them up, or finish them).
    others = [c.character for c in battle.combatants if c.character is not current and battle.in_fight(c.character)]
    _turn_controls(battle, current, others, refresh_screen)
    if current.traversal_forms:
        _traversal_panel(battle, current, refresh_screen)
    if current.species_data and current.species_data.collects_shapeshifts and current.shapeshift_forms:
        _shapeshift_panel(battle, current, refresh_screen)
    if current.species_data and current.species_data.can_puppeteer:
        _control_panel(battle, current, refresh_screen)
    if battle.battle_type is BattleType.TACTICS:
        _movement_panel(battle, current, refresh_screen)

    _log_panel(battle)
    _show_events(battle)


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
    with ui.element("div").classes("dnd-card").props(f'data-cid="{id(c)}"').style(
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
            if not battle.players_view and not c.ally and not getattr(c, "veins_shown", True):
                # Cosmetic only -- the DM still sees real numbers here, this is just a
                # reminder that a player-facing display shouldn't show this one's HP bar.
                ui.icon("visibility_off").style("color: #666; font-size: 13px;").tooltip(
                    "Health bar hidden on player-facing displays"
                )
        with ui.element("div").classes("stat-bar").style("margin-top: 4px;"):
            pct = (max(0, c.health) / c.max_health * 100) if c.max_health else 0
            ui.element("div").classes("stat-bar-fill").style(f"width: {pct:.0f}%;")
        ui.label(health_text(battle, c)).style("color: #888; font-size: 10px;")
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


def _grid_panel(battle: Battle, refresh_screen, *, interactive: bool) -> None:
    """The map. On a person's turn it's also how they move and pick targets: the lit tiles are where
    their movement reaches (from where this turn's move started — nothing's spent until they act),
    clicking someone picks them as the target of the Attack/Action being set up, and an area Action
    being aimed takes its centre from the next click. Hovering anyone shows their affinities."""
    grid = battle.grid
    current = battle.current.character
    pick = _turn_pick(current) if interactive else None
    aiming = pick is not None and pick["aiming"] and pick["action"] is not None
    ring = set(battle.reposition_routes(current)) if interactive and not aiming else set()
    start = battle.move_start(current) if interactive else None
    targets = set(map(id, _picked_targets(battle, pick))) if pick else set()

    with ui.row().classes("items-center").style("gap: 8px; margin: 4px 0 6px; flex-wrap: wrap;"):
        ui.label("MAP").style("color: #555; font-size: 10px; font-weight: bold;")
        if interactive:
            left = battle.movement_remaining(current)
            if aiming:
                text = f"Click a tile to aim {pick['action'].name} (up to {pick['action'].range} away)."
            elif start is not None:
                text = (f"Moved, not counted yet: it counts when you attack, use an Action or end your turn. "
                        f"Click the dashed tile to go back. ({left:.0f}m of movement)")
            elif ring:
                text = f"Click a lit tile to move ({left:.0f}m of movement). It counts when you act."
            else:
                text = "No movement left this turn." if not left else "Nowhere to move."
            ui.label(text).style(f"color: {'#ddaa44' if aiming or start else '#888'}; font-size: 11px;")

    aimed = _area_preview(battle)
    covering: dict = {}  # tile -> everyone whose body covers it
    for c in battle.combatants:
        if c.position is not None:
            for tile in battle.tiles_of(c.character):
                covering.setdefault(tile, []).append(c.character)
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
                position = (r, col)
                _grid_cell(battle, position, occupants_at.get(position, []), covering.get(position, []),
                           refresh_screen, interactive=interactive, in_area=position in aimed,
                           in_ring=position in ring, is_start=position == start, targets=targets)


def _area_preview(battle: Battle) -> set:
    """The tiles the Action being set up would cover, to outline on the map (none if it isn't an area
    one, or isn't aimed yet)."""
    current = battle.current.character
    pick = state.turn_pick
    if pick is None or pick["user"] is not current or pick["mode"] != "action":
        return set()
    action = pick["action"]
    if action is None or not action.area:
        return set()
    return battle.area_tiles(current, action, pick["center"])


def _grid_cell(battle: Battle, position, occupants: list, covering: list, refresh_screen, *,
               interactive: bool, in_area: bool, in_ring: bool, is_start: bool, targets: set) -> None:
    r, col = position
    terrain = battle.grid.get(r, col)
    bg = _TERRAIN_COLORS.get(terrain, "#1a1a1a")
    current = battle.current.character

    async def on_click() -> None:
        if not interactive:
            return
        pick = _turn_pick(current)
        if pick["aiming"] and pick["action"] is not None:
            pick.update(center=position, aiming=False)
            refresh_screen()
            return
        someone = next((c for c in reversed(covering) if c is not current and battle.in_fight(c)), None)
        if someone is not None:
            _toggle_target(battle, pick, someone)
            refresh_screen()
            return
        if in_ring or is_start:
            outcome = await settled(battle.reposition(current, position))
            if not outcome.success:
                _notify(*refusal_message(outcome.reason))
            refresh_screen()

    border = "2px solid #ddaa44" if in_area else "2px dashed #66aadd" if is_start else "1px solid #222"
    lit = "box-shadow: inset 0 0 0 40px rgba(70, 140, 220, 0.28);" if in_ring else ""
    tile = _tile_px(battle)
    with ui.element("div").style(
        f"width: {tile}px; height: {tile}px; background: {bg}; border: {border}; box-sizing: border-box;"
        f"display: flex; align-items: center; justify-content: center; cursor: pointer; {lit}"
        "border-radius: 3px; position: relative;"
    ).on("click", on_click) as cell:
        if covering:
            with cell, ui.tooltip().style("background: #111; border: 1px solid #333; padding: 6px 8px;"):
                for character in covering:
                    _hover_card(battle, character)
        elif terrain != SquareType.DEFAULT:
            cell.tooltip(_TERRAIN_LABELS[terrain])
        for occupant in occupants:
            _token(battle, occupant, targeted=id(occupant.character) in targets)


def _token(battle: Battle, occupant, *, targeted: bool = False) -> None:
    """One body, laid over every tile it covers (34px tiles, 2px gaps) and letting clicks through to
    the tiles underneath. A flyer is drawn over anyone under it, nudged aside, with its height. Picked
    targets get a gold ring. `data-cid` is what the hit pop-ups find it by (_show_events)."""
    character = occupant.character
    body = battle.body_of(character)
    is_current = battle.started and character is battle.current.character
    token_color = "#3c9d3c" if character.ally else "#cc2222"
    if battle.is_knocked_out(character):
        token_color = "#2a4a2a"  # knocked out: still there, still targetable
    ring = "3px solid #ffd54a" if targeted else "2px solid white" if is_current else "1px solid #000"
    if body.altitude:
        ring = ring.replace("solid", "dashed")
    glow = "box-shadow: 0 0 8px #ffd54a;" if targeted else ""
    tile = _tile_px(battle)
    width, height = body.cols * tile + (body.cols - 1) * 2 - 10, body.rows * tile + (body.rows - 1) * 2 - 10
    round_ = "50%" if (body.rows, body.cols) == (1, 1) else "12px"
    nudge = 6 if body.altitude else 0
    with ui.element("div").classes("dnd-token").props(f'data-cid="{id(character)}"').style(
        f"position: absolute; top: {5 - nudge}px; left: {5 + nudge}px; width: {width}px; height: {height}px;"
        f"z-index: {1 + body.altitude}; border-radius: {round_}; background: {token_color}{'cc' if body.altitude else ''};"
        f"border: {ring}; {glow} pointer-events: none; display: flex; align-items: center; justify-content: center;"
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
    )


# ── Affinities, target cards, hit pop-ups ───────────────────────────────────────

_AFFINITY_COLORS = AFFINITY_COLORS
_affinities = affinities


def _affinity_chips(battle: Battle, character) -> None:
    with ui.row().style("gap: 3px; flex-wrap: wrap; max-width: 340px;"):
        for element, affinity in _affinities(battle, character):
            color = _AFFINITY_COLORS.get(affinity, "#888")
            ui.label(f"{element.title()} {affinity}").style(
                f"color: {color}; border: 1px solid {color}66; border-radius: 4px; padding: 0 4px;"
                "font-size: 10px; white-space: nowrap;"
            )


def _hover_card(battle: Battle, character) -> None:
    """What hovering someone on the map shows."""
    ui.label(_char_name(character)).style(
        f"color: {'#77dd77' if character.ally else '#ff8888'}; font-size: 12px; font-weight: bold;")
    ui.label(health_text(battle, character)
             + (f" · {ailments_text(character.ailments)}" if character.ailments else "")).style(
        "color: #aaa; font-size: 11px;")
    _affinity_chips(battle, character)


def _target_card(battle: Battle, current, target, reach: float | None) -> None:
    """A picked target: health, ailments, distance (and whether `reach` gets there), affinities."""
    with ui.element("div").classes("dnd-card").style("padding: 6px 10px; border-color: #ffd54a66; min-width: 220px;"):
        with ui.row().classes("items-center").style("gap: 8px;"):
            ui.label(_char_name(target)).style(
                f"color: {'#77dd77' if target.ally else '#ff8888'}; font-size: 13px; font-weight: bold;")
            if target.guarding:
                ui.icon("shield").style("color: #4488cc; font-size: 14px;").tooltip("Guarding")
            if battle.battle_type is BattleType.TACTICS and reach is not None:
                distance = battle.distance(current, target)
                if distance is not None:
                    ok = distance <= reach
                    ui.label(f"{distance}m away" + ("" if ok else f", out of range ({reach:g}m)")).style(
                        f"color: {'#888' if ok else '#ff6666'}; font-size: 11px;")
        with ui.element("div").classes("stat-bar").style("margin-top: 4px;"):
            pct = (max(0, target.health) / target.max_health * 100) if target.max_health else 0
            ui.element("div").classes("stat-bar-fill").style(f"width: {pct:.0f}%;")
        ui.label(health_text(battle, target)
                 + (f" · {ailments_text(target.ailments)}" if target.ailments else "")).style(
            "color: #888; font-size: 10px; margin-bottom: 3px;")
        _affinity_chips(battle, target)


def _show_events(battle: Battle) -> None:
    """Float what just happened (damage, heals, ailments, misses) over whoever it happened to, for a
    few seconds — over their token on the map, or their card without one. Several on one character
    come one after another."""
    items = [{"cid": str(id(item.pop("who"))), **item} for item in take_popups(battle)]
    if items:
        ui.run_javascript(_POPUP_JS.replace("__ITEMS__", json.dumps(items)))


# (No // comments in here: run_javascript may not keep the line breaks. The fade starts on a timer, not
# requestAnimationFrame, and it's visible from the start: a hidden window freezes transitions.)
_POPUP_JS = """
(function (items) {
  setTimeout(() => {
    const shown = {};
    items.forEach((item) => {
      const el = document.querySelector(`.dnd-token[data-cid="${item.cid}"]`)
              || document.querySelector(`[data-cid="${item.cid}"]`);
      if (!el) return;
      const n = shown[item.cid] = (shown[item.cid] || 0) + 1;
      setTimeout(() => {
        const r = el.getBoundingClientRect();
        const d = document.createElement('div');
        d.className = 'dnd-hit-popup';
        d.textContent = item.text;
        d.style.cssText = `position: fixed; left: ${r.left + r.width / 2}px; top: ${r.top - 2}px;`
          + `transform: translate(-50%, -100%); color: ${item.color}; font-weight: 900; font-size: 15px;`
          + 'text-shadow: 0 0 3px #000, 0 0 6px #000; pointer-events: none; z-index: 9999; white-space: nowrap;'
          + 'transition: transform 2.4s ease-out, opacity 0.4s;';
        document.body.appendChild(d);
        setTimeout(() => { d.style.transform = 'translate(-50%, -190%)'; }, 30);
        setTimeout(() => { d.style.opacity = '0'; }, 2700);
        setTimeout(() => d.remove(), 3100);
      }, (n - 1) * 500);
    });
  }, 120);
})(__ITEMS__);
"""


# ── What the person whose turn it is sets up ──────────────────────────────────────

def _turn_pick(current) -> dict:
    """The Attack/Action being set up this turn (state.turn_pick), kept across redraws."""
    pick = state.turn_pick = turn_pick_for(state.turn_pick, current)
    return pick


_picked_targets = picked_targets
_target_limit = target_limit


def _toggle_target(battle: Battle, pick: dict, character) -> None:
    """A click on someone on the map (core.battle_setup.toggle_target)."""
    refused = toggle_target(battle, pick, character)
    if refused:
        _notify(refused, type="info")


def _turn_controls(battle: Battle, current, others: list, refresh_screen) -> None:
    """The person's turn: a button for each kind of thing they can do, then that one's panel."""
    pick = _turn_pick(current)

    def choose(mode: str) -> None:
        pick.update(mode=None if pick["mode"] == mode else mode, aiming=False)
        refresh_screen()

    modes = []
    if others and current.attack_forms:
        modes.append(("attack", "Attack", "gavel"))
    if others and current.actions:
        modes.append(("action", "Action", "auto_awesome"))
    if current.locker:
        modes.append(("item", "Item", "inventory_2"))
    if current.species_data and current.species_data.can_puppeteer:
        modes.append(("control", "Take control", "link"))
    with ui.row().classes("items-center").style("gap: 8px; margin-top: 8px; flex-wrap: wrap;"):
        for mode, label, icon in modes:
            ui.button(label, icon=icon, on_click=lambda m=mode: choose(m)).classes("dnd-btn").style(
                "padding: 6px 18px; font-size: 13px;" + (_CHOSEN if pick["mode"] == mode else ""))
        ui.button("Guard", icon="shield", on_click=lambda: _do_guard(battle, current, refresh_screen)).classes(
            "dnd-btn-ghost").style("padding: 6px 18px; font-size: 13px; color: #4488cc;")
    if not others:
        ui.label("No valid targets remain.").style("color: #555; font-style: italic; font-size: 12px;")

    mode = pick["mode"]
    if mode == "attack" and others and current.attack_forms:
        _attack_panel(battle, current, others, pick, refresh_screen)
    elif mode == "action" and others and current.actions:
        _action_panel(battle, current, others, pick, refresh_screen)
    elif mode == "item" and current.locker:
        _item_panel(battle, current, others, refresh_screen)
    elif mode == "control":
        _control_panel(battle, current, refresh_screen)


def _target_section(battle: Battle, current, others: list, pick: dict, refresh_screen, reach: float) -> None:
    """Pick targets from a list or by clicking them on the map; each picked one's card underneath."""
    limit = _target_limit(battle, pick)
    targets = _picked_targets(battle, pick)[:limit]
    pick["targets"] = targets

    def set_targets(value) -> None:
        chosen = value if isinstance(value, list) else ([value] if value is not None else [])
        pick["targets"] = chosen[:limit]
        refresh_screen()

    ui.label("TARGET" + ("S" if limit > 1 else "")).style(
        "color: #555; font-size: 10px; font-weight: bold; margin-top: 8px;")
    with ui.row().classes("items-center").style("gap: 8px; flex-wrap: wrap;"):
        # A multi-target picker has to be multiple=True in NiceGUI itself (made multiple only through
        # Quasar's props, a pick never sticks): its value is then a list.
        select = ui.select(
            {c: _char_name(c) for c in others},
            value=targets if limit > 1 else (targets[0] if targets else None),
            multiple=limit > 1, on_change=lambda e: set_targets(e.value),
        ).style(_SELECT_STYLE + "min-width: 200px;").props("dense outlined")
        if limit > 1:
            select.props(f'use-chips max-values={limit} label="Up to {limit} targets"')
        else:
            select.props('label="Target"')
        if battle.battle_type is BattleType.TACTICS:
            ui.label("or click " + ("them" if limit > 1 else "one") + " on the map").style(
                "color: #666; font-size: 11px;")
    if targets:
        with ui.row().style("gap: 8px; flex-wrap: wrap; margin-top: 4px;"):
            for target in targets:
                _target_card(battle, current, target, reach)


def _attack_panel(battle: Battle, current, others: list, pick: dict, refresh_screen) -> None:
    if pick["form"] not in current.attack_forms:
        pick["form"] = current.attack_forms[0]
    form = pick["form"]

    ui.label("ATTACK WITH").style("color: #555; font-size: 10px; font-weight: bold; margin-top: 8px;")
    with ui.row().style("gap: 6px; flex-wrap: wrap;"):
        for option in current.attack_forms:
            ui.button(
                option.name + (f" ({option.element})" if option.element else "") + f" · {_attacks_text(option.cost)}",
                on_click=lambda o=option: (pick.update(form=o), refresh_screen()),
            ).classes("dnd-btn").style("padding: 3px 10px; font-size: 12px;" + (_CHOSEN if option is form else ""))
    with ui.row().classes("items-center").style("gap: 10px; flex-wrap: wrap; margin-top: 4px;"):
        # A form with an element of its own (a Dragonborn's) is never imbued.
        if current.known_elements and form.element is None:
            ui.select(
                _element_options(current.known_elements), value=pick["element"],
                on_change=lambda e: pick.__setitem__("element", e.value),
            ).style(_SELECT_STYLE).props('dense outlined label="Element"').tooltip("Imbuing costs 3 AP.")
        for badge in _form_badges(battle, form):
            ui.label(badge).style("color: #aaa; font-size: 11px;")
    ui.label(_attack_cost_note(current, form.cost)).style(
        f"color: {'#ddaa44' if form.cost >= current.attacks_remaining else '#666'}; font-size: 11px;")

    _target_section(battle, current, others, pick, refresh_screen, form.range)
    ui.button("Attack", icon="gavel", on_click=lambda: _do_attack(battle, current, pick, refresh_screen)).classes(
        "dnd-btn").style("padding: 6px 24px; font-size: 13px; margin-top: 8px;")


def _form_badges(battle: Battle, form) -> list[str]:
    return form_hit_badges(form, tactics=battle.battle_type is BattleType.TACTICS)


_attacks_text = attacks_text


_attack_cost_note = attack_cost_note


async def _do_attack(battle: Battle, user, pick: dict, refresh_screen) -> None:
    targets = _picked_targets(battle, pick)
    if not targets:
        _notify("Pick a target first: from the list, or click them on the map.", type="negative")
        return
    form = pick["form"]
    element = None if pick["element"] == _NO_ELEMENT or form.element else pick["element"]
    result = await battle.attack(user, targets[0], form, element=element)
    _notify_hit_result("Attack", result)
    refresh_screen()


_action_badges = action_hit_badges


def _action_panel(battle: Battle, current, others: list, pick: dict, refresh_screen) -> None:
    """The list of Actions until one's picked; then that one, its elements and its targets (or, for an
    area one on the map, where it's aimed). Back shows the list again."""
    action = pick["action"]
    if action is not None and action not in current.actions:
        action = pick["action"] = None
    on_map = battle.battle_type is BattleType.TACTICS

    if action is None:
        ui.label("PICK AN ACTION").style("color: #555; font-size: 10px; font-weight: bold; margin-top: 8px;")

        def choose(chosen) -> None:
            pick.update(action=chosen, elements=first_elements(chosen), center=None, aiming=False)
            refresh_screen()

        with ui.element("div").style(
                "display: grid; grid-template-columns: repeat(auto-fill, minmax(270px, 1fr)); gap: 6px; width: 100%;"):
            for option in current.actions:
                affordable = option.cost <= current.action_points and option.attacks <= current.attacks_remaining
                with ui.element("div").classes("dnd-card").style(
                    f"padding: 6px 10px; cursor: pointer; opacity: {1 if affordable else 0.5};"
                ).on("click", lambda o=option: choose(o)):
                    with ui.row().classes("items-center").style("gap: 8px; width: 100%;"):
                        ui.label(option.name).style("color: #eee; font-size: 13px; font-weight: bold;")
                        ui.label(f"{option.cost} AP · {_attacks_text(option.attacks)}").style(
                            "color: #aaa; font-size: 11px; margin-left: auto;")
                    ui.label(" · ".join(_action_badges(option))).style("color: #999; font-size: 11px;")
                    ui.label(", ".join(option.available_elements)
                             + (f" · {area_text(option)}" if option.area else f" · range {option.range}")).style(
                        "color: #777; font-size: 10px;")
        return

    with ui.row().classes("items-center").style("gap: 10px; margin-top: 8px; flex-wrap: wrap;"):
        ui.button("Actions", icon="arrow_back",
                  on_click=lambda: (pick.update(action=None, aiming=False), refresh_screen())).classes(
            "dnd-btn-ghost").style("padding: 3px 10px; font-size: 12px;")
        ui.label(action.name).classes("cinzel").style("color: #eee; font-size: 15px; font-weight: bold;")

        @ui.refreshable
        def cost_label() -> None:
            cost = battle.action_cost(action, elements=pick["elements"])
            extra = cost - action.cost
            ui.label(f"{cost} AP" + (f" (+{extra} for elements)" if extra else "")
                     + f" · {_attacks_text(action.attacks)}").style("color: #aaa; font-size: 12px;")

        cost_label()
    with ui.row().style("gap: 10px; flex-wrap: wrap;"):
        for badge in _action_badges(action):
            ui.label(badge).style("color: #aaa; font-size: 11px;")
    with ui.row().style("gap: 10px; flex-wrap: wrap;"):
        for badge in action_reach_badges(action):
            ui.label(badge).style("color: #666; font-size: 10px;")
    if action.description:
        ui.label(action.description).style("color: #777; font-size: 11px;")
    ui.label(_attack_cost_note(current, action.attacks)).style(
        f"color: {'#ddaa44' if action.attacks >= current.attacks_remaining else '#666'}; font-size: 11px;")

    # Every Action has an element (never BASIC). A multi-hit one with several can have a different one
    # per hit: the first is free, each other different one costs 1 more AP.
    def set_element(hit: int | None, value) -> None:
        elements = pick["elements"]
        pick["elements"] = [value] * len(elements) if hit is None else [
            value if i == hit else e for i, e in enumerate(elements)]
        cost_label.refresh()

    per_hit = action.hits > 1 and len(action.available_elements) > 1
    with ui.row().classes("items-center").style("gap: 8px; flex-wrap: wrap; margin-top: 4px;"):
        for hit in (range(action.hits) if per_hit else [None]):
            label = f"Hit {hit + 1}" if per_hit else "Element"
            ui.select(
                {e: e for e in action.available_elements}, value=pick["elements"][hit or 0],
                on_change=lambda e, hit=hit: set_element(hit, e.value),
            ).style(_SELECT_STYLE).props(f'dense outlined label="{label}"')

    if action.area and on_map:
        ui.label("AIM").style("color: #555; font-size: 10px; font-weight: bold; margin-top: 8px;")
        if action.area == "target":
            ui.button(
                "Cancel aiming" if pick["aiming"] else ("Re-aim" if pick["center"] else "Aim on the map"),
                icon="my_location", on_click=lambda: (pick.update(aiming=not pick["aiming"]), refresh_screen()),
            ).classes("dnd-btn" if pick["aiming"] else "dnd-btn-ghost").style("padding: 4px 12px; font-size: 12px;")
        if action.area == "target" and pick["center"] is None:
            ui.label("Not aimed yet.").style("color: #ddaa44; font-size: 11px;")
        else:
            caught = battle.area_targets(current, action, pick["center"])
            ui.label(area_summary(battle, current, action, pick["center"])).style("color: #ddaa44; font-size: 11px;")
            if caught:
                with ui.row().style("gap: 8px; flex-wrap: wrap; margin-top: 4px;"):
                    for target in caught:
                        _target_card(battle, current, target, None)
    else:
        _target_section(battle, current, others, pick, refresh_screen, action.reach)

    ui.button("Use Action", icon="auto_awesome",
              on_click=lambda: _do_action(battle, current, pick, refresh_screen)).classes("dnd-btn").style(
        "padding: 6px 24px; font-size: 13px; margin-top: 8px;")


async def _do_action(battle: Battle, user, pick: dict, refresh_screen) -> None:
    action = pick["action"]
    on_map = bool(action.area) and battle.battle_type is BattleType.TACTICS
    targets = [] if on_map else _picked_targets(battle, pick)
    if not on_map and not targets:
        _notify("Pick at least one target: from the list, or click them on the map.", type="negative")
        return
    if on_map and action.area == "target" and pick["center"] is None:
        _notify("Aim it first: press Aim on the map, then click a tile.", type="negative")
        return
    outcome = await battle.use_action(user, targets, action, elements=pick["elements"], center=pick["center"])
    for text, kind in action_messages(action, outcome):
        _notify(text, type=kind)
    if outcome.success:
        pick.update(action=None, center=None, aiming=False)  # back to the list for the next one
    refresh_screen()


def _element_options(available: list[str]) -> dict:
    return {_NO_ELEMENT: _NO_ELEMENT, **{e: e for e in available}}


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
    outcome = await settled(battle.use_item(user, picked["target"], picked["item"]))
    if outcome.success:
        _notify(f"Used {picked['item'].name}.", type="positive")
    else:
        _notify(*refusal_message(outcome.reason))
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
    if battle.is_beached(current):
        ui.label("Beached: out of the water, you can't move until you change form.").style(
            "color: #e57373; font-size: 12px; font-weight: bold;")
    ui.label(("Once per turn; costs nothing and doesn't end your turn. A bigger body needs room around you. "
              if available else "Already switched this turn. ")
             + "You take on the shape's affinities when your turn ends.").style("color: #666; font-size: 11px;")


async def _do_shapeshift(battle: Battle, user, name, refresh_screen) -> None:
    outcome = await settled(battle.switch_shapeshift(user, name))
    if outcome.success:
        _notify(f"{_char_name(user)} turns into {with_article(name)}." if name else f"{_char_name(user)} returns to their own body.",
                  type="info")
    else:
        _notify(*refusal_message(outcome.reason))
    refresh_screen()


async def _do_switch(battle: Battle, user, name, refresh_screen) -> None:
    outcome = await settled(battle.switch_traversal_form(user, name))
    if outcome.success:
        _notify(f"{_char_name(user)} switches to {name}." if name else f"{_char_name(user)} leaves their traversal form.", type="info")
    else:
        _notify(*refusal_message(outcome.reason))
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
        _notify(
            f"{_char_name(user)} takes control of {_char_name(picked['target'])} "
            f"(Charisma {outcome.roll} vs {outcome.difficulty:g}).", type="info",
        )
    elif outcome.success:
        _notify(
            f"{_char_name(user)} fails to take control of {_char_name(picked['target'])} "
            f"(Charisma {outcome.roll} vs {outcome.difficulty:g}).", type="warning",
        )
    else:
        _notify(*refusal_message(outcome.reason))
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


async def _do(outcome, refresh_screen) -> None:
    outcome = await settled(outcome)
    if not outcome.success:
        _notify(*refusal_message(outcome.reason))
    refresh_screen()


async def _do_guard(battle: Battle, current, refresh_screen) -> None:
    outcome = await settled(battle.guard(current))
    if outcome.success:
        _notify(f"{_char_name(current)} guards.", type="info")
    else:
        _notify(f"Can't guard ({outcome.reason.replace('_', ' ')}).", type="negative")
    refresh_screen()


def _notify_hit_result(label: str, result) -> None:
    for text, kind in hit_messages(label, result):
        _notify(text, type=kind)


# ── End turn / battle / log ──────────────────────────────────────────────────────

async def _end_turn(battle: Battle, refresh_screen) -> None:
    outcome = await settled(battle.pass_turn(battle.current.character))
    if not outcome.success:
        _notify(*refusal_message(outcome.reason))
    if not battle.players_view:
        state.cpu_stalled = False
    refresh_screen()


def _take_over() -> None:
    if not shared.take_over():
        _notify("Their last move is still being played out: try again once the dice are in.", type="info")


def _end_battle(refresh_screen) -> None:
    if state.current_battle is not None and not state.current_battle_is_test:
        state.current_battle.aftermath()  # the dead stay dead; those who left come back (real battles only)
    shared.end()
    state.current_battle = None
    state.turn_pick = None
    state.current_battle_is_test = False
    state.cpu_stalled = state.cpu_waiting = False
    state.cpu_report = None
    refresh_screen()


def _log_panel(battle: Battle) -> None:
    ui.label("LOG").style("color: #555; font-size: 10px; font-weight: bold; margin-top: 4px;")
    with ui.column().style("gap: 2px; max-height: 140px; overflow-y: auto; width: 100%;"):
        for entry in reversed(battle.log[-30:]):
            ui.label(entry).style("color: #888; font-size: 11px;")
