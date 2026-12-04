"""What both front ends (desktop/pages/battle.py and mobile/screens/battle.py) need to set up a battle
and say what happened in it, without any UI: names in the chosen language, the map's terrain colours
and labels, building and placing a battle, and the one-line messages after a hit or an Action."""
from __future__ import annotations

from collections import Counter

from core.battle import Battle, BattleType, HitResult, MultiHitOutcome
from core.grid import DANGEROUS_DAMAGE_FRACTION, TERRAIN_MOVE_COST, Grid, SquareType
from core.i18n import options

MIN_GRID_SIZE, MAX_GRID_SIZE = 2, 20
CPU_STEP_DELAY = 1.0      # seconds to wait after each thing a CPU does (a move, an attack, an action...)
# If every living combatant is CPU-controlled but none of them can hurt the others (no attack forms,
# or Defense soaking up every hit), the CPU turns would go on forever — so after this many in a row
# with nobody's health changing, control is handed back.
MAX_QUIET_CPU_TURNS = 20

TERRAIN_COLORS = {
    SquareType.EMPTY:     "#000000",
    SquareType.DEFAULT:   "#1a1a1a",
    SquareType.DIFFICULT: "#6e5216",
    SquareType.DANGEROUS: "#8a1c1c",
}
TERRAIN_LABELS = {
    SquareType.DEFAULT:   "Default",
    SquareType.DIFFICULT: f"Difficult ({TERRAIN_MOVE_COST[SquareType.DIFFICULT]} movement to enter)",
    SquareType.DANGEROUS: f"Dangerous ({DANGEROUS_DAMAGE_FRACTION:.0%} of max health on entry)",
    SquareType.EMPTY:     "Void (can't be entered)",
}
FACING_ARROWS = {"up": "▲", "down": "▼", "left": "◀", "right": "▶"}


def display_name(character) -> str:
    """Its name in the chosen language (or the first one it has)."""
    lang = options.get("language", "English")
    keys = list(character.names.keys())
    return character.names.get(lang, character.names[keys[0]] if keys else "—")


def painted_grid(rows: int, cols: int, terrain: dict) -> Grid:
    """A rows×cols map, Default except for the painted tiles (`terrain`: (row, col) -> SquareType;
    any outside the map, from before it was made smaller, are ignored)."""
    grid = Grid(rows=rows, cols=cols, default=SquareType.DEFAULT)
    for (r, c), square in terrain.items():
        if r < grid.rows and c < grid.cols:
            grid.set(r, c, square)
    return grid


def starting_spots(battle: Battle, character, columns):
    """Where `character` could start (its top-left tile), going through `columns` in order: anywhere
    its whole body fits — no void, nobody already placed — so painting over a corner, or a big
    shapeshift, just moves people along."""
    for col in columns:
        for row in range(battle.grid.rows):
            if battle._body_refusal(character, (row, col)) is None:
                yield row, col


def new_battle(battle_type: BattleType, allies: list, enemies: list, *, test: bool = False,
               grid: Grid | None = None, fallen_leave: bool = False) -> Battle:
    """A battle ready to start(): for a test battle everyone is a battle_copy (nothing that happens is
    saved; the same character on both teams gets numbered copies), and on a map allies start on the
    left edge facing right, enemies on the right edge facing left. Raises ValueError if the teams
    aren't valid or the map hasn't room for everyone."""
    from core.models import battle_copy

    if not allies or not enemies:
        raise ValueError("Pick at least one ally and one enemy.")
    if test:
        total = Counter(display_name(c) for c in (*allies, *enemies))
        seen: Counter = Counter()

        def suffix(character) -> str:
            name = display_name(character)
            seen[name] += 1
            return f" ({seen[name]})" if total[name] > 1 else ""

        allies = [battle_copy(c, ally=True, name_suffix=suffix(c)) for c in allies]
        enemies = [battle_copy(c, ally=False, name_suffix=suffix(c)) for c in enemies]

    battle = Battle(battle_type, allies, enemies, grid=grid if battle_type is BattleType.TACTICS else None,
                    fallen_leave=fallen_leave)
    if battle_type is BattleType.TACTICS:
        for side, columns, facing in (
            (allies, range(grid.cols), "right"), (enemies, range(grid.cols - 1, -1, -1), "left"),
        ):
            for c in side:
                spot = next(starting_spots(battle, c, columns), None)
                if spot is None:
                    raise ValueError("The map doesn't have enough open space for everyone.")
                battle.place(c, spot, facing=facing)
    return battle


# ── Messages ─────────────────────────────────────────────────────────────────────
# Each is (text, kind): kind is "negative", "positive", "info" or "warning", for the toast's colour.

def refusal_message(reason: str) -> tuple[str, str]:
    return f"Can't do that ({reason.replace('_', ' ')}).", "negative"


def hit_messages(label: str, result: HitResult) -> list[tuple[str, str]]:
    """What an attack did, in a line or two."""
    if not result.success:
        return [refusal_message(result.reason)]
    if not result.hit:
        text = f"{label} missed."
        countered = result.counter is not None and result.counter.hit
        if countered:
            text += f" Countered for {result.counter.health_delta:+.1f} HP!"
        return [(text, "negative" if countered else "info")]
    crit = " CRITICAL!" if result.critical else ""
    technical = f" TECHNICAL! (cures {result.technical_ailment})" if result.technical else ""
    kind = "negative" if result.health_delta < 0 else "positive" if result.health_delta > 0 else "info"
    messages = [(f"{label}: {result.health_delta:+.1f} HP ({result.element}){crit}{technical}", kind)]
    if result.reflected_delta:
        messages.append((f"Reflected! You take {result.reflected_delta:+.1f} HP.", "negative"))
    return messages


def action_messages(action, outcome: MultiHitOutcome) -> list[tuple[str, str]]:
    """What an Action did to each target."""
    if not outcome.success:
        return [refusal_message(outcome.reason)]
    messages = []
    for target, hits in outcome.results.items():
        landed = sum(1 for h in hits if h.hit)
        total = sum(h.health_delta for h in hits)
        kind = "negative" if total < 0 else "positive" if total > 0 else "info"
        messages.append((f"{action.name} on {display_name(target)}: {landed}/{len(hits)} hits, {total:+.1f} HP", kind))
    return messages


def first_elements(action) -> list:
    """An Action's per-hit elements before anything's picked: its first element on every hit."""
    return [next(iter(action.available_elements), None)] * action.hits
