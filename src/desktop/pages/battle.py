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
from collections import Counter

from nicegui import ui

import desktop.state as state
from core.battle import Battle, BattleType
from core.constants import ALL_ELEMENTS
from core.cpu.levels import level_for
from core.attack_forms import FLY
from core.grid import (
    DANGEROUS_DAMAGE_FRACTION, MAX_ALTITUDE, SPRINT_AP_COST, SPRINT_SPEED_MULTIPLIER, TAKEOFF_SPEED,
    TERRAIN_MOVE_COST, Grid, SquareType,
)
from core.i18n import options
from core.models import battle_copy
from core.shapeshifts import SHAPESHIFT_POOL, with_article
from desktop.species_ui import shapeshift_summary, traversal_effects
from core.store import characters, load_characters

_TERRAIN_COLORS = {
    SquareType.EMPTY:     "#000000",
    SquareType.DEFAULT:   "#1a1a1a",
    SquareType.DIFFICULT: "#6e5216",
    SquareType.DANGEROUS: "#8a1c1c",
}
_TERRAIN_LABELS = {
    SquareType.DEFAULT:   "Default",
    SquareType.DIFFICULT: f"Difficult ({TERRAIN_MOVE_COST[SquareType.DIFFICULT]} movement to enter)",
    SquareType.DANGEROUS: f"Dangerous ({DANGEROUS_DAMAGE_FRACTION:.0%} of max health on entry)",
    SquareType.EMPTY:     "Void (can't be entered)",
}
_MIN_GRID_SIZE, _MAX_GRID_SIZE = 2, 20
_SELECT_STYLE = "background: #1e1e1e; color: white; min-width: 130px;"
_NO_ELEMENT = "— BASIC —"

_FACING_ARROWS = {"up": "▲", "down": "▼", "left": "◀", "right": "▶"}
_FACING_OFFSET = {
    "up":    "top: -2px; left: 50%; transform: translateX(-50%);",
    "down":  "bottom: -2px; left: 50%; transform: translateX(-50%);",
    "left":  "left: -2px; top: 50%; transform: translateY(-50%);",
    "right": "right: -2px; top: 50%; transform: translateY(-50%);",
}


def _char_name(character) -> str:
    lang = options.get("language", "English")
    keys = list(character.names.keys())
    return character.names.get(lang, character.names[keys[0]] if keys else "—")


_CPU_STEP_DELAY = 1.0  # seconds to wait after each thing a CPU does (a move, an attack, an action...)

# If every living combatant is CPU-controlled but none of them can actually hurt the others (no
# attack forms, or Defense soaking up every hit), the CPU turns would go on forever — so after this
# many in a row with nobody's health changing, control is handed back.
_MAX_QUIET_CPU_TURNS = 20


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
                _battle_screen(screen.refresh)

        state.battle_screen = (body, screen.refresh)
        screen()


# ── Setup ─────────────────────────────────────────────────────────────────────────

def _setup_screen(refresh_screen, test: bool = False) -> None:
    picks = {
        "type": "TACTICS", "allies": set(), "enemies": set(), "rows": 6, "cols": 6,
        "terrain": {}, "brush": SquareType.DIFFICULT,  # the painted tiles (the rest are Default)
    }

    def toggle(group: str, character, checked: bool) -> None:
        if checked:
            picks[group].add(character)
        else:
            picks[group].discard(character)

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
        _map_painter(picks, map_painter.refresh)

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

        with ui.row().style("gap: 24px; width: 100%;"):
            for group, title, side in (("allies", "ALLIES", True), ("enemies", "ENEMIES", False)):
                with ui.column().style("gap: 2px; flex: 1;"):
                    ui.label(title).style("color: #555; font-size: 10px; font-weight: bold;")
                    # A real battle's teams are fixed by each character's class; a test battle's aren't.
                    on_side = list(characters) if test else [c for c in characters if c.ally is side]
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

    if not allies or not enemies:
        ui.notify("Pick at least one ally and one enemy.", type="negative")
        return

    if test:
        # Copies, so nothing that happens is saved. A name used more than once (the same character
        # on both teams) gets a number so the copies can be told apart.
        total = Counter(_char_name(c) for c in (*allies, *enemies))
        seen: Counter = Counter()

        def suffix(character) -> str:
            name = _char_name(character)
            seen[name] += 1
            return f" ({seen[name]})" if total[name] > 1 else ""

        allies = [battle_copy(c, ally=True, name_suffix=suffix(c)) for c in allies]
        enemies = [battle_copy(c, ally=False, name_suffix=suffix(c)) for c in enemies]

    battle_type = BattleType.TACTICS if picks["type"] == "TACTICS" else BattleType.STRATEGY
    grid = _painted_grid(picks) if battle_type is BattleType.TACTICS else None

    try:
        battle = Battle(battle_type, allies, enemies, grid=grid)
        if battle_type is BattleType.TACTICS:
            # Allies start on the left edge facing the enemy line (right); enemies
            # start on the right edge facing back at them (left).
            for side, columns, facing in (
                (allies, range(grid.cols), "right"), (enemies, range(grid.cols - 1, -1, -1), "left"),
            ):
                for c in side:
                    spot = next(_starting_spots(battle, c, columns), None)
                    if spot is None:
                        raise ValueError("The map doesn't have enough open space for everyone.")
                    battle.place(c, spot, facing=facing)
        await battle.start()
    except ValueError as exc:
        ui.notify(str(exc), type="negative")
        return

    state.current_battle = battle
    state.current_battle_is_test = test
    state.cpu_stalled = False
    refresh_screen()


def _painted_grid(picks: dict) -> Grid:
    grid = Grid(rows=picks["rows"], cols=picks["cols"], default=SquareType.DEFAULT)
    for (r, c), terrain in picks["terrain"].items():
        if r < grid.rows and c < grid.cols:  # the grid may have been made smaller since it was painted
            grid.set(r, c, terrain)
    return grid


def _starting_spots(battle: Battle, character, columns):
    """Where `character` could start (its top-left tile), going through `columns` in order: anywhere
    its whole body fits — no void, nobody already placed — so painting over a corner, or a big
    shapeshift, just moves people along."""
    for col in columns:
        for row in range(battle.grid.rows):
            if battle._body_refusal(character, (row, col)) is None:
                yield row, col


def _map_painter(picks: dict, refresh_painter) -> None:
    """The map: pick a brush, click tiles to paint them with it."""
    ui.label("MAP").style("color: #555; font-size: 10px; font-weight: bold; margin-top: 6px;")
    with ui.row().classes("items-center").style("gap: 6px; flex-wrap: wrap;"):
        for terrain, label in _TERRAIN_LABELS.items():
            chosen = picks["brush"] == terrain
            with ui.button(on_click=lambda t=terrain: (picks.__setitem__("brush", t), refresh_painter())).classes(
                "dnd-btn" if chosen else "dnd-btn-ghost"
            ).style(f"padding: 3px 10px; font-size: 11px; {'outline: 2px solid white;' if chosen else ''}"):
                ui.element("span").style(
                    f"display: inline-block; width: 11px; height: 11px; margin-right: 6px;"
                    f"background: {_TERRAIN_COLORS[terrain]}; border: 1px solid #555;"
                )
                ui.label(label)
        ui.button(
            "Clear", on_click=lambda: (picks["terrain"].clear(), refresh_painter())
        ).classes("dnd-btn-ghost").style("padding: 3px 10px; font-size: 11px; color: #666;")

    with ui.element("div").style(
        f"display: grid; grid-template-columns: repeat({picks['cols']}, 24px);"
        f"grid-template-rows: repeat({picks['rows']}, 24px); gap: 2px; width: fit-content;"
    ):
        for r in range(picks["rows"]):
            for col in range(picks["cols"]):
                _painter_tile(picks, (r, col))


def _painter_tile(picks: dict, position: tuple) -> None:
    def color_of(terrain) -> str:
        return f"background: {_TERRAIN_COLORS[terrain]};"

    def paint() -> None:
        picks["terrain"][position] = picks["brush"]
        tile.style(color_of(picks["brush"]))

    tile = ui.element("div").style(
        f"width: 24px; height: 24px; border: 1px solid #333; border-radius: 3px; cursor: pointer;"
        f"{color_of(picks['terrain'].get(position, SquareType.DEFAULT))}"
    ).on("click", paint)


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

    with ui.row().style("flex-wrap: wrap; gap: 8px; width: 100%;"):
        for combatant in battle.combatants:
            _combatant_chip(battle, combatant, is_current=combatant.character is current)

    if battle.battle_type is BattleType.TACTICS:
        _grid_panel(battle, refresh_screen, can_move=not cpu_acting)

    if cpu_acting:
        _log_panel(battle)  # the player's controls come back when it's a person's turn
        return

    others = [c.character for c in battle.combatants if c.character is not current and c.character.health > 0]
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


def _combatant_chip(battle: Battle, combatant, *, is_current: bool) -> None:
    c = combatant.character
    alive = c.health > 0
    border = "#cc2222" if is_current else "#333"
    with ui.element("div").classes("dnd-card").style(
        f"padding: 6px 10px; border-color: {border}; opacity: {1.0 if alive else 0.4}; min-width: 140px;"
    ):
        with ui.row().classes("items-center").style("gap: 4px;"):
            ui.label(f"{_char_name(c)}{'  (down)' if not alive else ''}").style(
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
        if c.current_shapeshift is not None:
            ui.label(f"as {with_article(c.shapeshift)}").style("color: #aa8844; font-size: 10px;")
        if battle.battle_type is BattleType.TACTICS and battle.altitude_of(c):
            ui.label(f"{battle.altitude_of(c)} m up").style("color: #66aadd; font-size: 10px;")
        if c.ailments:
            ui.label(", ".join(a[0] for a in c.ailments)).style("color: #cc8844; font-size: 10px;")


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

        occupants_at: dict = {}  # top-left tile -> everyone whose body starts there, lowest first
        for c in sorted((c for c in battle.combatants if c.position is not None), key=lambda c: c.altitude):
            occupants_at.setdefault(c.position, []).append(c)
        with ui.element("div").style(
            f"display: grid; grid-template-columns: repeat({grid.cols}, 34px);"
            f"grid-template-rows: repeat({grid.rows}, 34px); gap: 2px; width: fit-content;"
        ):
            for r in range(grid.rows):
                for col in range(grid.cols):
                    _grid_cell(battle, (r, col), occupants_at.get((r, col), []), mode, grid_ui, refresh_screen)

    grid_ui()


def _grid_cell(battle: Battle, position, occupants: list, mode: dict, grid_ui, refresh_screen) -> None:
    r, col = position
    terrain = battle.grid.get(r, col)
    bg = _TERRAIN_COLORS.get(terrain, "#1a1a1a")

    def on_click() -> None:
        if not mode["moving"]:
            return
        outcome = battle.move(battle.current.character, position)
        if not outcome.success:
            ui.notify(f"Can't move there ({outcome.reason.replace('_', ' ')}).", type="negative")
            return
        mode["moving"] = False
        grid_ui.refresh()
        refresh_screen()

    with ui.element("div").style(
        f"width: 34px; height: 34px; background: {bg}; border: 1px solid #222;"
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
    is_current = character is battle.current.character
    token_color = "#3c9d3c" if character.ally else "#cc2222"
    ring = "2px solid white" if is_current else "1px solid #000"
    if body.altitude:
        ring = ring.replace("solid", "dashed")
    width, height = body.cols * 34 + (body.cols - 1) * 2 - 10, body.rows * 34 + (body.rows - 1) * 2 - 10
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
        ui.select(
            {f: f.name + (f" ({f.element})" if f.element else "") for f in current.attack_forms}, value=picked["form"],
            on_change=lambda e: picked.__setitem__("form", e.value),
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


async def _do_attack(battle: Battle, user, picked: dict, refresh_screen) -> None:
    element = None if picked["element"] == _NO_ELEMENT or picked["form"].element else picked["element"]
    result = await battle.attack(user, picked["target"], picked["form"], element=element)
    _notify_hit_result("Attack", result)
    refresh_screen()


def _action_panel(battle: Battle, current, others: list, refresh_screen) -> None:
    def first_elements(action) -> list:
        return [next(iter(action.available_elements), None)] * action.hits

    picked = {"action": current.actions[0], "targets": [others[0]], "elements": first_elements(current.actions[0])}

    ui.label("ACTIONS").style("color: #555; font-size: 10px; font-weight: bold; margin-top: 6px;")

    @ui.refreshable
    def action_row() -> None:
        action = picked["action"]
        with ui.row().classes("items-center").style("gap: 8px; flex-wrap: wrap;"):
            ui.select(
                {a: a.name for a in current.actions}, value=action,
                on_change=lambda e: (picked.__setitem__("action", e.value), picked.__setitem__("targets", []),
                                     picked.__setitem__("elements", first_elements(e.value)), action_row.refresh()),
            ).style(_SELECT_STYLE).props("dense outlined")

            # ui.select needs a scalar value when it's a single-select and a list value
            # when it's multiple — passing a list to a not-yet-multiple select leaves it
            # showing blank, so only pass a list once .props("multiple") is actually set.
            initial_value = picked["targets"] if action.targets > 1 else (picked["targets"][0] if picked["targets"] else None)
            target_select = ui.select(
                {c: _char_name(c) for c in others}, value=initial_value,
                on_change=lambda e: picked.__setitem__(
                    "targets", e.value if isinstance(e.value, list) else ([e.value] if e.value is not None else [])
                ),
            ).style(_SELECT_STYLE).props("dense outlined")
            if action.targets > 1:
                target_select.props("multiple")
                target_select.tooltip(f"Pick up to {action.targets} targets")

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
                ui.label(f"{cost} AP" + (f" (+{extra} for elements)" if extra else "")).style(
                    "color: #aaa; font-size: 11px;")

            cost_label()

            ui.button(
                "Use Action",
                on_click=lambda: _do_action(battle, current, picked, refresh_screen),
            ).classes("dnd-btn").style("padding: 4px 16px; font-size: 12px;")

        if action.description:
            ui.label(action.description).style("color: #666; font-size: 11px;")

        with ui.row().style("gap: 10px; flex-wrap: wrap;"):
            for badge in [
                f"range {action.range}",
                *([f"needs {action.requires_form}"] if action.requires_form else []),
                *([f"ends in {action.end_form}"] if action.end_form else []),
                *([f"pushes self {action.self_move[0]} {action.self_move[1]}"] if action.self_move else []),
                *([f"pushes target {action.target_move[0]} {action.target_move[1]}"] if action.target_move else []),
            ]:
                ui.label(badge).style("color: #555; font-size: 10px;")

    action_row()


async def _do_action(battle: Battle, user, picked: dict, refresh_screen) -> None:
    targets = picked["targets"] or []
    if not targets:
        ui.notify("Pick at least one target.", type="negative")
        return
    outcome = await battle.use_action(user, targets, picked["action"], elements=picked["elements"])
    if not outcome.success:
        ui.notify(f"Can't do that ({outcome.reason.replace('_', ' ')}).", type="negative")
    else:
        for target, hits in outcome.results.items():
            landed = sum(1 for h in hits if h.hit)
            total = sum(h.health_delta for h in hits)
            ui.notify(f"{picked['action'].name} on {_char_name(target)}: {landed}/{len(hits)} hits, {total:+.1f} HP",
                       type="negative" if total < 0 else "positive" if total > 0 else "info")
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
        ui.notify(f"Can't do that ({outcome.reason.replace('_', ' ')}).", type="negative")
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
        ui.notify(f"Can't do that ({outcome.reason.replace('_', ' ')}).", type="negative")
    refresh_screen()


async def _do_switch(battle: Battle, user, name, refresh_screen) -> None:
    outcome = battle.switch_traversal_form(user, name)
    if outcome.success:
        ui.notify(f"{_char_name(user)} switches to {name}." if name else f"{_char_name(user)} leaves their traversal form.", type="info")
    else:
        ui.notify(f"Can't do that ({outcome.reason.replace('_', ' ')}).", type="negative")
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
        ui.notify(f"Can't do that ({outcome.reason.replace('_', ' ')}).", type="negative")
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
        ui.notify(f"Can't do that ({outcome.reason.replace('_', ' ')}).", type="negative")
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
    if not result.success:
        ui.notify(f"Can't do that ({result.reason.replace('_', ' ')}).", type="negative")
        return
    if not result.hit:
        msg = f"{label} missed."
        if result.counter and result.counter.hit:
            msg += f" Countered for {result.counter.health_delta:+.1f} HP!"
        ui.notify(msg, type="negative" if (result.counter and result.counter.hit) else "info")
        return
    crit = " CRITICAL!" if result.critical else ""
    technical = f" TECHNICAL! (cures {result.technical_ailment})" if result.technical else ""
    ui.notify(
        f"{label}: {result.health_delta:+.1f} HP ({result.element}){crit}{technical}",
        type="negative" if result.health_delta < 0 else "positive" if result.health_delta > 0 else "info",
    )
    if result.reflected_delta:
        ui.notify(f"Reflected! You take {result.reflected_delta:+.1f} HP.", type="negative")


# ── End turn / battle / log ──────────────────────────────────────────────────────

async def _end_turn(battle: Battle, refresh_screen) -> None:
    battle.pass_turn(battle.current.character)
    state.cpu_stalled = False
    refresh_screen()


def _end_battle(refresh_screen) -> None:
    state.current_battle = None
    state.current_battle_is_test = False
    state.cpu_stalled = False
    refresh_screen()


def _log_panel(battle: Battle) -> None:
    ui.label("LOG").style("color: #555; font-size: 10px; font-weight: bold; margin-top: 4px;")
    with ui.column().style("gap: 2px; max-height: 140px; overflow-y: auto; width: 100%;"):
        for entry in reversed(battle.log[-30:]):
            ui.label(entry).style("color: #888; font-size: 11px;")
