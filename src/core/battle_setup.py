"""What both front ends (desktop/pages/battle.py and mobile/screens/battle.py) need to set up a battle
and say what happened in it, without any UI: names in the chosen language, the map's terrain colours
and labels, building and placing a battle, and the one-line messages after a hit or an Action."""
from __future__ import annotations

from collections import Counter

from core.battle import Battle, BattleType, HitResult, MultiHitOutcome
from core.grid import DANGEROUS_DAMAGE_FRACTION, TERRAIN_MOVE_COST, Grid, SquareType
from core.i18n import options

from core.maps import MAX_MAP_SIZE as MAX_GRID_SIZE, MIN_MAP_SIZE as MIN_GRID_SIZE  # noqa: E402
CPU_STEP_DELAY = 1.0      # the phone's: seconds to wait after each thing a CPU does (a move, an attack...)
# The desktop's enemy speed setting (options["enemy_speed"]): its name, and the seconds to wait after each
# thing a CPU does. None waits for a click on Next.
DEFAULT_ENEMY_SPEED = "normal"
ENEMY_SPEEDS: dict[str, tuple[str, float | None]] = {
    "fast":   ("Fast (1 s)", 1.0),
    "normal": ("Normal (2.5 s)", 2.5),
    "slow":   ("Slow (5 s)", 5.0),
    "click":  ("Wait for my click", None),
}
# If every living combatant is CPU-controlled but none of them can hurt the others (no attack forms,
# or Defense soaking up every hit), the CPU turns would go on forever — so after this many in a row
# with nobody's health changing, control is handed back.
MAX_QUIET_CPU_TURNS = 20

TERRAIN_COLORS = {
    SquareType.EMPTY:     "#000000",
    SquareType.DEFAULT:   "#1a1a1a",
    SquareType.DIFFICULT: "#6e5216",
    SquareType.DANGEROUS: "#8a1c1c",
    SquareType.WATER:     "#1d4e89",
}
TERRAIN_LABELS = {
    SquareType.DEFAULT:   "Default",
    SquareType.DIFFICULT: f"Difficult ({TERRAIN_MOVE_COST[SquareType.DIFFICULT]} movement to enter)",
    SquareType.DANGEROUS: f"Dangerous ({DANGEROUS_DAMAGE_FRACTION:.0%} of max health on entry)",
    SquareType.WATER:     "Water (sea creatures' shapeshifts need it)",
    SquareType.EMPTY:     "Void (can't be entered)",
}
FACING_ARROWS = {"up": "▲", "down": "▼", "left": "◀", "right": "▶"}


def display_name(character) -> str:
    """Its name in the chosen language (or the first one it has)."""
    lang = options.get("language", "English")
    keys = list(character.names.keys())
    return character.names.get(lang, character.names[keys[0]] if keys else "—")


def enemy_speed() -> str:
    """The enemy speed picked in the options (the default if options.json holds anything else)."""
    speed = options.get("enemy_speed")
    return speed if isinstance(speed, str) and speed in ENEMY_SPEEDS else DEFAULT_ENEMY_SPEED


def enemy_step_delay() -> float | None:
    """Seconds to wait after each thing a CPU does, or None to wait for a click."""
    return ENEMY_SPEEDS[enemy_speed()][1]


def step_report(battle: Battle, mark: int) -> list[str]:
    """What's been logged since the log was `mark` long, without the lines that only say whose turn it
    is: what the CPU just did, for the screen to show while it waits."""
    return [line for line in battle.log[mark:] if not line.startswith("-- Round ")]


def painted_grid(rows: int, cols: int, terrain: dict) -> Grid:
    """A rows×cols map, Default except for the painted tiles (`terrain`: (row, col) -> SquareType;
    any outside the map, from before it was made smaller, are ignored)."""
    grid = Grid(rows=rows, cols=cols, default=SquareType.DEFAULT)
    for (r, c), square in terrain.items():
        if r < grid.rows and c < grid.cols:
            grid.set(r, c, square)
    return grid


def starting_spots(battle: Battle, character, columns, *, facing: str | None = None):
    """Where `character` could start (its top-left tile), going through `columns` in order: anywhere
    its whole body fits — no void, nobody already placed, inside the party's start zone if it's a party
    member and the battle has one — so painting over a corner, or a big shapeshift, just moves people
    along."""
    facing = facing or battle._combatant_for(character).facing
    for col in columns:
        for row in range(battle.grid.rows):
            if battle.placement_refusal(character, (row, col), facing=facing) is None:
                yield row, col


def places_themselves(character) -> bool:
    """A party member its player places at the start of a battle with a start zone (the DM places
    everyone else, or leaves them to be placed automatically)."""
    return character.ally and character.controller == "player"


def new_battle(battle_type: BattleType, allies: list, enemies: list, *, test: bool = False,
               grid: Grid | None = None, fallen_leave: bool = False, placements: dict | None = None,
               ally_zone=None) -> Battle:
    """A battle ready to start(): for a test battle everyone is a battle_copy (nothing that happens is
    saved; the same character on both teams gets numbered copies). Raises ValueError if the teams
    aren't valid or the map hasn't room for everyone.

    On a map (TACTICS):
    - `placements`: where the DM put people, {("allies" | "enemies", character as passed in):
      ((row, col), facing)}. A party member's must be inside `ally_zone` (all of its body).
    - `ally_zone`: the tiles the party may start on (a set of (row, col)), or None/empty for no zone.
    - Everyone else is placed automatically: enemies down the right edge facing left; the party down
      the left edge facing right, or with a zone, the first spots inside it, except player-controlled
      party members (places_themselves), who are left off the map for their players to place
      (Battle.unplaced / place) before start()."""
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

        copies = {}
        new_allies, new_enemies = [], []
        for team, members, out, ally in (("allies", allies, new_allies, True), ("enemies", enemies, new_enemies, False)):
            for c in members:
                copy = battle_copy(c, ally=ally, name_suffix=suffix(c))
                copies[(team, id(c))] = copy
                out.append(copy)
        allies, enemies = new_allies, new_enemies
    else:
        copies = {**{("allies", id(c)): c for c in allies}, **{("enemies", id(c)): c for c in enemies}}

    battle = Battle(battle_type, allies, enemies, grid=grid if battle_type is BattleType.TACTICS else None,
                    fallen_leave=fallen_leave)
    if battle_type is not BattleType.TACTICS:
        return battle
    zone = frozenset(ally_zone or ())
    if zone:
        battle.ally_zone = zone
    for (team, original), (position, facing) in (placements or {}).items():
        character = copies.get((team, id(original)))
        if character is None:
            continue  # (no longer picked for that team)
        refusal = battle.placement_refusal(character, tuple(position), facing=facing)
        if refusal is not None:
            raise ValueError(f"{display_name(character)} can't start there ({_PLACEMENT_REASONS.get(refusal, refusal)}).")
        battle.place(character, tuple(position), facing=facing)
    placed = {id(c) for c in allies + enemies if battle.body_of(c) is not None}
    for side, columns, facing in (
        (allies, range(grid.cols), "right"), (enemies, range(grid.cols - 1, -1, -1), "left"),
    ):
        for c in side:
            if id(c) in placed or (zone and places_themselves(c)):
                continue
            spot = next(starting_spots(battle, c, columns, facing=facing), None)
            if spot is None:
                raise ValueError("The party's start zone doesn't have room for everyone." if zone and c.ally
                                 else "The map doesn't have enough open space for everyone.")
            battle.place(c, spot, facing=facing)
    return battle


_PLACEMENT_REASONS = {
    "out_of_bounds": "its body doesn't fit on the map there",
    "invalid_tile": "that's void",
    "occupied": "someone's already there",
    "outside_start_zone": "outside the party's start zone",
}


def placement_message(reason: str) -> str:
    return f"Can't start there: {_PLACEMENT_REASONS.get(reason, reason.replace('_', ' '))}."


# ── Messages ─────────────────────────────────────────────────────────────────────
# Each is (text, kind): kind is "negative", "positive", "info" or "warning", for the toast's colour.

_REFUSAL_TEXT = {
    "fell": "The ground on the way there finished them off.",
    "needs_water": "That form needs water: its body has to be on a Water tile.",
    "beached": "Beached: it can't move until it changes form.",
}


def refusal_message(reason: str) -> tuple[str, str]:
    if reason in _REFUSAL_TEXT:
        return _REFUSAL_TEXT[reason], "negative"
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
