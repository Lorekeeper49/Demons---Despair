"""
Battle screen — DM-run TACTICS or STRATEGY combat. See BATTLE_RULES.md for the ruleset;
core/battle.py is where it's actually implemented — this file is just the UI over it.

Setup screen (no battle in progress): pick battle type, allies, enemies, grid size
(TACTICS only), then Start. Attacks-per-turn is no longer a battle-wide setting — it's
each character's own `attack_limit` (see BATTLE_RULES.md), edited on their character sheet.

In-battle screen: turn/round header, HP + status strip, grid (TACTICS only — click a tile
to move within the active combatant's remaining speed), Attack / Action / Item / Guard
panels, battle log. Both modes share this exact UI; only core.battle.Battle's range checks
differ between them. Dice rolls pop a prompt_roll() dialog (see core/models.py) on top of
whichever of these panels triggered them — except for a CPU-controlled combatant's own rolls
(CPUEnemy/CPUAlly), which prompt_roll resolves straight off the RNG instead. `_run_ai_turns()`
is called after every turn-ending action so CPU-controlled combatants
(core.battle.Battle.take_ai_turn()) play themselves out automatically without waiting on a
human. Which side a character fights on is fixed by its class (see core.models), so the setup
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
from core.grid import Grid, SquareType
from core.i18n import options
from core.models import battle_copy
from core.store import characters, load_characters

_TERRAIN_COLORS = {
    SquareType.EMPTY:     "#000000",
    SquareType.DEFAULT:   "#1a1a1a",
    SquareType.DIFFICULT: "#3a2a10",
    SquareType.DANGEROUS: "#3a1010",
}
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


# If every living combatant is CPU-controlled but none of them can actually hurt the others (no
# attack forms, or Defense soaking up every hit), the AI turns would loop forever and freeze the
# whole app — so cap how many may run back to back.
_MAX_CONSECUTIVE_AI_TURNS = 200


async def _run_ai_turns(battle: Battle) -> None:
    """Play out however many CPU-controlled turns come up in a row (their own AI turn can
    itself land on another AI-controlled combatant) before handing control back to a human."""
    turns = 0
    while battle.current_is_ai:
        if turns >= _MAX_CONSECUTIVE_AI_TURNS:
            ui.notify(
                "The CPU combatants have stalled — they can't hurt each other (check attack forms "
                "and Defense). Use End Turn to step through, or end the battle.",
                type="warning",
            )
            return
        await battle.take_ai_turn()
        turns += 1
        await asyncio.sleep(0)  # give the UI's event loop a chance to run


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

    with ui.column().style("flex: 1; min-height: 0; overflow-y: auto; padding: 16px; gap: 12px; width: 100%;"):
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

        screen()


# ── Setup ─────────────────────────────────────────────────────────────────────────

def _setup_screen(refresh_screen, test: bool = False) -> None:
    picks = {"type": "TACTICS", "allies": set(), "enemies": set(), "rows": 6, "cols": 6}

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
                        value=picks["rows"], min=2, max=20,
                        on_change=lambda e: picks.__setitem__("rows", int(e.value or 6)),
                    ).style("width: 70px;").props("dense outlined")
                    ui.label("×").style("color: #888;")
                    ui.number(
                        value=picks["cols"], min=2, max=20,
                        on_change=lambda e: picks.__setitem__("cols", int(e.value or 6)),
                    ).style("width: 70px;").props("dense outlined")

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
    grid = Grid(rows=picks["rows"], cols=picks["cols"], default=SquareType.DEFAULT) if battle_type is BattleType.TACTICS else None

    try:
        battle = Battle(battle_type, allies, enemies, grid=grid)
        if battle_type is BattleType.TACTICS:
            # Allies start on the left edge facing the enemy line (right); enemies
            # start on the right edge facing back at them (left).
            for i, c in enumerate(allies):
                battle.place(c, (min(i, grid.rows - 1), 0), facing="right")
            for i, c in enumerate(enemies):
                battle.place(c, (min(i, grid.rows - 1), grid.cols - 1), facing="left")
        await battle.start()
    except ValueError as exc:
        ui.notify(str(exc), type="negative")
        return

    state.current_battle = battle
    state.current_battle_is_test = test
    await _run_ai_turns(battle)
    refresh_screen()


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
        ui.button(
            "End Turn", on_click=lambda: _end_turn(battle, refresh_screen)
        ).classes("dnd-btn").style("padding: 4px 14px; font-size: 12px; margin-left: auto;")

    with ui.row().style("flex-wrap: wrap; gap: 8px; width: 100%;"):
        for combatant in battle.combatants:
            _combatant_chip(battle, combatant, is_current=combatant.character is current)

    if battle.battle_type is BattleType.TACTICS:
        _grid_panel(battle, refresh_screen)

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
    if current.species_data and current.species_data.can_puppeteer:
        _control_panel(battle, current, refresh_screen)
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
        if c.ailments:
            ui.label(", ".join(a[0] for a in c.ailments)).style("color: #cc8844; font-size: 10px;")


def _grid_panel(battle: Battle, refresh_screen) -> None:
    grid = battle.grid
    mode = {"moving": False}

    @ui.refreshable
    def grid_ui() -> None:
        current = battle.current.character
        with ui.row().classes("items-center").style("gap: 8px; margin: 4px 0 6px;"):
            ui.label("GRID").style("color: #555; font-size: 10px; font-weight: bold;")
            ui.button(
                "Cancel move" if mode["moving"] else "Move",
                on_click=lambda: (mode.__setitem__("moving", not mode["moving"]), grid_ui.refresh()),
            ).classes("dnd-btn" if mode["moving"] else "dnd-btn-ghost").style(
                "font-size: 12px; padding: 4px 12px;"
            )
            ui.label(f"{battle.movement_remaining(current):.1f}m left this turn").style(
                "color: #888; font-size: 11px;"
            )

        occupant_at = {c.position: c for c in battle.combatants if c.position is not None}
        with ui.element("div").style(
            f"display: grid; grid-template-columns: repeat({grid.cols}, 34px);"
            f"grid-template-rows: repeat({grid.rows}, 34px); gap: 2px; width: fit-content;"
        ):
            for r in range(grid.rows):
                for col in range(grid.cols):
                    _grid_cell(battle, (r, col), occupant_at.get((r, col)), mode, grid_ui, refresh_screen)

    grid_ui()


def _grid_cell(battle: Battle, position, occupant, mode: dict, grid_ui, refresh_screen) -> None:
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
    ).on("click", on_click):
        if occupant:
            is_current = occupant.character is battle.current.character
            token_color = "#3c9d3c" if occupant.character.ally else "#cc2222"
            ring = "2px solid white" if is_current else "1px solid #000"
            ui.label(_char_name(occupant.character)[:1].upper()).style(
                f"width: 24px; height: 24px; border-radius: 50%; background: {token_color};"
                f"color: white; font-size: 12px; font-weight: bold; display: flex;"
                f"align-items: center; justify-content: center; border: {ring};"
            )
            ui.label(_FACING_ARROWS[occupant.facing]).style(
                f"position: absolute; font-size: 9px; color: #ccc; pointer-events: none;"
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
            {f: f.name for f in current.attack_forms}, value=picked["form"],
            on_change=lambda e: picked.__setitem__("form", e.value),
        ).style(_SELECT_STYLE).props("dense outlined")
        ui.select(
            {c: _char_name(c) for c in others}, value=picked["target"],
            on_change=lambda e: picked.__setitem__("target", e.value),
        ).style(_SELECT_STYLE).props("dense outlined")
        if current.known_elements:
            ui.select(
                _element_options(current.known_elements), value=picked["element"],
                on_change=lambda e: picked.__setitem__("element", e.value),
            ).style(_SELECT_STYLE).props("dense outlined").tooltip("Costs 3 AP to imbue")
        ui.button(
            "Attack", on_click=lambda: _do_attack(battle, current, picked, refresh_screen)
        ).classes("dnd-btn").style("padding: 4px 16px; font-size: 12px;")


async def _do_attack(battle: Battle, user, picked: dict, refresh_screen) -> None:
    element = None if picked["element"] == _NO_ELEMENT else picked["element"]
    result = await battle.attack(user, picked["target"], picked["form"], element=element)
    _notify_hit_result("Attack", result)
    await _run_ai_turns(battle)
    refresh_screen()


def _action_panel(battle: Battle, current, others: list, refresh_screen) -> None:
    picked = {"action": current.actions[0], "targets": [others[0]], "element": _NO_ELEMENT}

    ui.label("ACTIONS").style("color: #555; font-size: 10px; font-weight: bold; margin-top: 6px;")

    @ui.refreshable
    def action_row() -> None:
        action = picked["action"]
        with ui.row().classes("items-center").style("gap: 8px; flex-wrap: wrap;"):
            ui.select(
                {a: a.name for a in current.actions}, value=action,
                on_change=lambda e: (picked.__setitem__("action", e.value), picked.__setitem__("targets", []), action_row.refresh()),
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

            if action.available_elements:
                ui.select(
                    _element_options(action.available_elements), value=picked["element"],
                    on_change=lambda e: picked.__setitem__("element", e.value),
                ).style(_SELECT_STYLE).props("dense outlined")

            ui.button(
                "Use Action",
                on_click=lambda: _do_action(battle, current, picked, refresh_screen),
            ).classes("dnd-btn").style("padding: 4px 16px; font-size: 12px;")

        if action.description:
            ui.label(action.description).style("color: #666; font-size: 11px;")

        with ui.row().style("gap: 10px; flex-wrap: wrap;"):
            for badge in [
                f"range {action.range}",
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
    element = None if picked["element"] == _NO_ELEMENT else picked["element"]
    outcome = await battle.use_action(user, targets, picked["action"], element=element)
    if not outcome.success:
        ui.notify(f"Can't do that ({outcome.reason.replace('_', ' ')}).", type="negative")
    else:
        for target, hits in outcome.results.items():
            landed = sum(1 for h in hits if h.hit)
            total = sum(h.health_delta for h in hits)
            ui.notify(f"{picked['action'].name} on {_char_name(target)}: {landed}/{len(hits)} hits, {total:+.1f} HP",
                       type="negative" if total < 0 else "positive" if total > 0 else "info")
    await _run_ai_turns(battle)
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
    await _run_ai_turns(battle)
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
            [none, *(f.name for f in current.traversal_forms)], value=picked["name"],
            on_change=lambda e: picked.__setitem__("name", e.value),
        ).style(_SELECT_STYLE).props("dense outlined")
        button = ui.button(
            "Switch", on_click=lambda: _do_switch(battle, current, None if picked["name"] == none else picked["name"],
                                                  refresh_screen),
        ).classes("dnd-btn").style("padding: 4px 16px; font-size: 12px;")
        if not available:
            button.disable()
    ui.label("Once per turn; costs nothing and doesn't end your turn." if available else "Already switched this turn.").style(
        "color: #666; font-size: 11px;"
    )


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
    await _run_ai_turns(battle)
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
    await _run_ai_turns(battle)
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
    await _run_ai_turns(battle)
    refresh_screen()


def _end_battle(refresh_screen) -> None:
    state.current_battle = None
    state.current_battle_is_test = False
    refresh_screen()


def _log_panel(battle: Battle) -> None:
    ui.label("LOG").style("color: #555; font-size: 10px; font-weight: bold; margin-top: 4px;")
    with ui.column().style("gap: 2px; max-height: 140px; overflow-y: auto; width: 100%;"):
        for entry in reversed(battle.log[-30:]):
            ui.label(entry).style("color: #888; font-size: 11px;")
