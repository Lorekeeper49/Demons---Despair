"""
Framework-agnostic battle engine — see BATTLE_RULES.md for the actual ruleset this
implements; that document is the spec, this module is the code.

TACTICS and STRATEGY battles share everything except how range is judged: TACTICS
combatants occupy a Grid and AttackForm.range is checked against actual grid distance
(Chebyshev — diagonal steps count as 1); STRATEGY has no grid and everything is always
in range.

Battle-transient character state (action_points, action_meter, attacks_remaining, guarding,
ailments, stat_modifiers, discovered_elements, taunted_by, active_element, controlled_by) lives directly
on DemonCharacter rather than on this module's Combatant wrapper, set via
object.__setattr__ to skip DemonCharacter.__setattr__'s save-on-every-write (see its
module docstring) — everything in that list is already excluded from DemonCharacter.__iter__.
Permanent-progression fields (health, action_points, action_meter, locker) go through
normal attribute assignment on purpose, so those changes do get saved.
"""
from __future__ import annotations

import heapq
import math
import random
from dataclasses import dataclass, field
from enum import Enum, auto

from core.ailments import AILMENT_RULES, AilmentRule
from core.constants import ALL_ELEMENTS
from core.cpu.decide import play_turn
from core.cpu.knowledge import BattleKnowledge
from core.geometry import Body, gap, body_distance, oriented  # Body/body_distance: also core.battle's own API
from core.grid import (
    CHARACTER_SIZE, DANGEROUS_DAMAGE_ELEMENT, DANGEROUS_DAMAGE_FRACTION, FALL_DAMAGE_ELEMENT, FALL_DAMAGE_FRACTION,
    MAX_ALTITUDE, SPRINT_AP_COST, SPRINT_SPEED_MULTIPLIER, TAKEOFF_SPEED, TERRAIN_MOVE_COST, Grid, SquareType,
)
from core.attack_forms import BURROW, FLY, WALK, OriginForm
from core.models import Action, AttackForm, DemonCharacter, Item, prompt_roll
from core.shapeshifts import SHAPESHIFT_POOL, canonical_shapeshift, with_article

_NO_RULE = AilmentRule()

Position = tuple[int, int]

# Evading an attack trains speed: a miss whose to-hit result was over this earns the target this much
# speed exp (see Battle._note_evasion).
EVASION_ROLL_OVER = 10
EVASION_SPEED_EXP = 1

# Action points (see BATTLE_RULES.md's "Action meter → action points"): a plain attack's or counter's
# meter gain is multiplied by this, and every turn a character takes ends with it gaining
# technique × TURN_END_AP_FRACTION action points (rounded down).
ACTION_METER_MULTIPLIER = 5
TURN_END_AP_FRACTION = 0.5

# An ailment an Action inflicts affects this many of the afflicted's own turns (an Item's carry their own
# number): it counts down as each of those turns starts and wears off as the one after the last starts,
# so a Poison deals its damage at the end of three turns — see BATTLE_RULES.md's "Ailments".
ACTION_AILMENT_TURNS = 3

# However much Defense a target has, a damaging hit always does at least this fraction of its damage
# before Defense (rounded up, so any hit that would do damage does at least 1) — BATTLE_RULES.md's "Defense".
MIN_DAMAGE_FRACTION = 0.05


class BattleType(Enum):
    TACTICS = auto()
    STRATEGY = auto()


# Absolute facing -> (row delta, col delta) for a single step that way on the grid.
_FACING_VECTORS: dict[str, Position] = {
    "up": (-1, 0), "down": (1, 0), "left": (0, -1), "right": (0, 1),
}
# Absolute facing -> {relative direction -> absolute facing}, for self_move/target_move
# (see BATTLE_RULES.md — "forward"/"left"/"right"/"back" are relative to the ACTING
# character's own facing, not the target's).
_RELATIVE_TURNS: dict[str, dict[str, str]] = {
    "up":    {"forward": "up",    "back": "down",  "left": "left",  "right": "right"},
    "down":  {"forward": "down",  "back": "up",    "left": "right", "right": "left"},
    "left":  {"forward": "left",  "back": "right", "left": "down",  "right": "up"},
    "right": {"forward": "right", "back": "left",  "left": "up",    "right": "down"},
}


@dataclass
class Combatant:
    """Per-battle state that doesn't belong directly on the character — see module docstring."""
    character: DemonCharacter
    position: Position | None = None
    movement_used: int = 0   # movement spent so far this turn (terrain costs — see Battle.move)
    initiative: int = 0
    used_item_this_turn: bool = False
    switched_form_this_turn: bool = False  # Origins: one traversal-form switch per turn
    facing: str = "down"  # one of _FACING_VECTORS' keys — TACTICS only, meaningless in STRATEGY
    cpu_steps: int = 0    # things the CPU has done this turn (core.cpu.decide caps them)
    cpu_moves: int = 0    # how many of those were moves
    element_used: str | None = None  # the last element used this turn (a Dragonborn takes it on at the end)
    altitude: int = 0     # meters off the ground (only a flyer is ever above 0) — see Battle.change_altitude
    sprinting: bool = False  # sprinted this turn: double speed, may take off, can't guard
    cpu_acted: bool = False   # the CPU attacked, used an Action, an item or took control this turn
    cpu_idle_turns: int = 0   # CPU turns in a row it couldn't do any of that (core.cpu.decide's patience)
    # "up"; "knocked_out" (a party member at 0 health: still on the map, can be targeted, healed back
    # up, or finished off through its death gauge); "out" (left the battle until it's over: off the
    # map, can't be targeted); "dead" (off the map for good). See Battle._fall / BATTLE_RULES.md.
    standing: str = "up"
    death_gauge: float | None = None  # a knocked-out party member's other health; set at its first knockout
    # Free repositioning (Battle.reposition): (position, facing) where this turn's uncommitted move
    # started, or None. Nothing's spent until it's committed (_commit_move) by acting or the turn ending.
    move_anchor: tuple | None = None


@dataclass
class Route:
    """The cheapest walk to a tile — see Battle.routes."""
    cost: int
    hazards: int                  # Dangerous tiles entered along the way
    path: tuple[Position, ...]    # every tile entered, in order, ending on the destination


@dataclass
class ActionOutcome:
    """Outcome of a roll-free action: move, guard, item use."""
    success: bool
    reason: str = ""


@dataclass
class ControlOutcome(ActionOutcome):
    """Outcome of Battle.take_control(). `success` means the attempt was made (the cost is spent
    and the turn is over); `controlled` is whether the Charisma roll beat the target's difficulty."""
    controlled: bool = False
    roll: int | None = None          # the Puppeteer's Charisma roll (a natural 20 is 50, a natural 1 is -20)
    difficulty: float | None = None  # the target's puppet_difficulty


@dataclass
class HitResult:
    """Outcome of one resolved roll — an attack, a single hit of an action, or a counter."""
    success: bool
    reason: str = ""                      # failure reason, only set when success is False
    hit: bool = False                     # whether the roll connected (only meaningful if success)
    critical: bool = False
    technical: bool = False               # see BATTLE_RULES.md's "Technical moves" section
    technical_ailment: str | None = None  # the ailment technical removed from the target, if any
    health_delta: float = 0.0             # the TARGET's health change: negative = damaged, positive = healed
    reflected_delta: float = 0.0          # the ATTACKER's health change from a REFLECT affinity, if any
    element: str = "BASIC"
    ailment_applied: str | None = None
    counter: "HitResult | None" = None    # set when a miss triggered a counter attempt


@dataclass
class MultiHitOutcome:
    """Outcome of use_action() — one HitResult list per target."""
    success: bool
    reason: str = ""
    results: dict = field(default_factory=dict)  # DemonCharacter -> list[HitResult]


class Battle:
    players_view = False  # True: a player's copy of the DM's battle (core/table_battle.py)

    def __init__(
        self,
        battle_type: BattleType,
        allies: list[DemonCharacter],
        enemies: list[DemonCharacter],
        *,
        grid: Grid | None = None,
        fallen_leave: bool = False,
    ) -> None:
        """`fallen_leave`: a party member who drops to 0 health leaves the battle until it's over (and
        comes back at full health — see aftermath) instead of being knocked out."""
        if battle_type is BattleType.TACTICS and grid is None:
            raise ValueError("TACTICS battles require a grid")
        if not allies or not enemies:
            raise ValueError("a battle needs at least one combatant on each side")

        self.battle_type = battle_type
        self.grid = grid if battle_type is BattleType.TACTICS else None
        self.fallen_leave = fallen_leave
        for character in (*allies, *enemies):
            if getattr(character, "dead", False):
                raise ValueError(f"{self._name(character)} is dead and can't fight")

        # Which side a character fights for is fixed by its class (DemonCharacter/DemonAlly/
        # CPUAlly are the party's, DemonEnemy/CPUEnemy are against it) — a battle can't
        # reassign it, only refuse a character put on the wrong side.
        for character in allies:
            if not character.ally:
                raise ValueError(f"{self._name(character)} is an enemy and can't fight on the party's side")
        for character in enemies:
            if character.ally:
                raise ValueError(f"{self._name(character)} is on the party's side and can't be an enemy")
        for character in (*allies, *enemies):
            object.__setattr__(character, "guarding", False)
            object.__setattr__(character, "ailments", [])
            object.__setattr__(character, "stat_modifiers", [])
            object.__setattr__(character, "discovered_elements", set())
            object.__setattr__(character, "attacks_remaining", 0)
            object.__setattr__(character, "action_points", character.technique)
            object.__setattr__(character, "action_meter", 0.0)
            object.__setattr__(character, "taunted_by", None)
            object.__setattr__(character, "active_element", None)
            # An Origin or a Skinwalker starts out with the affinities of the form it's already in.
            object.__setattr__(character, "affinity_form", self._form_for_affinities(character))
            object.__setattr__(character, "controlled_by", None)

        self.combatants: list[Combatant] = [Combatant(c) for c in (*allies, *enemies)]
        self.turn_order: list[Combatant] = []  # sorted by initiative once start() rolls it
        self.turn_index: int = 0
        self.round: int = 0
        self.log: list[str] = []
        # What just happened to whom, for a screen to show over the map: dicts with "who" (the
        # character), "kind" ("damage"/"heal"/"ailment"/"miss") and "amount"/"label". A screen takes
        # them as it draws (clearing the list); only the last MAX_EVENTS are kept.
        self.events: list[dict] = []
        self._event_label: str | None = None
        self.happened: list[tuple[int, dict]] = []  # the last events again, numbered, for core/table_battle.py
        self.knowledge = BattleKnowledge()  # what the CPUs have seen so far — see core/cpu/knowledge.py
        self.turns_taken: int = 0           # goes up every time a turn ends
        self._started = False
        self.starting = False               # rolling initiative (start())
        # The DM's party start zone (TACTICS): the tiles the party may start on, every tile of the body.
        # None = anywhere. Only place() reads it, before start(); see core.battle_setup.new_battle.
        self.ally_zone: frozenset | None = None

    # ── Setup (before start()) ───────────────────────────────────────────────────

    def place(self, character: DemonCharacter, position: Position, *, facing: str = "down") -> None:
        """Put a combatant on the grid, optionally facing a starting direction. TACTICS only, call before start()."""
        if self.battle_type is not BattleType.TACTICS:
            raise ValueError("place() only applies to TACTICS battles")
        if self._started or self.starting:
            raise ValueError("place() is for before the battle starts")
        if facing not in _FACING_VECTORS:
            raise ValueError(f"invalid facing: {facing!r}")
        refusal = self.placement_refusal(character, position, facing=facing)
        if refusal == "out_of_bounds":
            raise ValueError(f"{position} is outside the grid (or the body doesn't fit there)")
        if refusal == "invalid_tile":
            raise ValueError(f"{position} is not a valid tile")
        if refusal == "occupied":
            raise ValueError(f"{position} is already occupied")
        if refusal == "outside_start_zone":
            raise ValueError(f"{position} isn't inside the party's start zone (all of the body must be)")
        combatant = self._combatant_for(character)
        combatant.position = position
        combatant.facing = facing

    def placement_refusal(self, character: DemonCharacter, position: Position, *, facing: str = "down") -> str | None:
        """Why `character` couldn't start with its top-left tile on `position`: the body checks
        (out_of_bounds / invalid_tile / occupied), or outside_start_zone for a party member any of
        whose tiles is outside `ally_zone`. None if it could."""
        refusal = self._body_refusal(character, position, facing=facing)
        if refusal is None and self.ally_zone is not None and character.ally:
            if not all(tile in self.ally_zone for tile in self.body_of(character, anchor=position, facing=facing).tiles):
                return "outside_start_zone"
        return refusal

    def unplace(self, character: DemonCharacter) -> None:
        """Take a combatant back off the grid before the battle starts (to place it again)."""
        if self._started or self.starting:
            raise ValueError("unplace() is for before the battle starts")
        self._combatant_for(character).position = None

    @property
    def unplaced(self) -> list[DemonCharacter]:
        """TACTICS: who isn't on the grid yet (start() refuses until nobody is)."""
        if self.battle_type is not BattleType.TACTICS:
            return []
        return [c.character for c in self.combatants if c.position is None]

    async def start(self) -> None:
        """Roll initiative (via prompt_roll — see BATTLE_RULES.md) and begin round 1."""
        if self.battle_type is BattleType.TACTICS:
            unplaced = [c.character for c in self.combatants if c.position is None]
            if unplaced:
                raise ValueError(f"not all combatants are placed on the grid: {[self._name(c) for c in unplaced]}")

        for combatant in self.combatants:
            if combatant.character.health <= 0:  # down from before (a real battle saves health)
                self._fall(combatant.character, 100, explode=False)
        self.starting = True
        try:
            for combatant in self.combatants:
                [combatant.initiative] = await prompt_roll(20, combatant.character.initiative_bonus,
                                                           combatant.character, bonus_from="initiative")
            self.turn_order = await self._resolve_initiative_order()
        finally:
            self.starting = False
        self.turn_index = 0
        while self.turn_order[self.turn_index].character.health <= 0 and self.turn_index < len(self.turn_order) - 1:
            self.turn_index += 1  # nobody who's down goes first
        self.round = 1
        self._started = True
        self._begin_turn(self.current)
        self.log.append(
            f"Round 1 — {self._name(self.current.character)} goes first (initiative {self.current.initiative})."
        )

    @staticmethod
    def _initiative_sort_key(combatant: Combatant) -> float:
        """A natural 20 (roulette result 50) always goes first and a natural 1 (roulette
        result -20) always goes last, no matter what anyone else rolled — not just
        "extreme enough to usually win" — see BATTLE_RULES.md."""
        if combatant.initiative == 50:
            return float("inf")
        if combatant.initiative == -20:
            return float("-inf")
        return combatant.initiative

    async def _resolve_initiative_order(self) -> list[Combatant]:
        """Sort combatants by their already-rolled initiative, breaking any tie (same
        roll, including two natural 20s or two natural 1s) by having just the tied group
        roll an extra plain d20 amongst themselves, repeating until that group is settled.
        See BATTLE_RULES.md."""
        async def order_group(group: list[Combatant]) -> list[Combatant]:
            if len(group) <= 1:
                return group
            tiebreaks = {}
            for combatant in group:
                [tiebreaks[id(combatant)]] = await prompt_roll(20, 0, combatant.character)
            buckets: dict[int, list[Combatant]] = {}
            for combatant in group:
                buckets.setdefault(tiebreaks[id(combatant)], []).append(combatant)
            ordered = []
            for value in sorted(buckets, reverse=True):
                ordered.extend(await order_group(buckets[value]))
            return ordered

        primary_buckets: dict[float, list[Combatant]] = {}
        for combatant in self.combatants:
            primary_buckets.setdefault(self._initiative_sort_key(combatant), []).append(combatant)

        result = []
        for key in sorted(primary_buckets, reverse=True):
            result.extend(await order_group(primary_buckets[key]))
        return result

    @property
    def started(self) -> bool:
        return self._started

    @property
    def current_is_ai(self) -> bool:
        """Whether the CPU is playing the current turn — lets callers (the UI) know to call
        take_ai_turn() instead of waiting on input. A taken-over turn belongs to whoever took it
        over: a person's Puppeteer plays a CPU combatant's turn, and a CPU Puppeteer plays anyone's."""
        if not self._started or self.is_over():
            return False
        character = self.current.character
        return (self.controller_of(character) or character).is_cpu

    # ── Turn flow ─────────────────────────────────────────────────────────────

    @property
    def current(self) -> Combatant:
        return self.turn_order[self.turn_index]

    def next_turn(self) -> None:
        # Overtime ailments (BURN/POISON/REGENERATION on the character whose turn is
        # ending) fire once per turn that ends, however it ends (attacks running out, an
        # action, a pass, a guard, or a stun skip below). SLEEP's "anyone's turn ends"
        # cadence is checked against every living combatant right here, once per call to
        # next_turn() — not repeated for every stunned combatant skipped below, since a
        # stunned skip doesn't really "take" a turn to end in the first place.
        self._commit_move(self.current.character, advance_on_death=False)  # where they stand now counts
        self._settle_affinities(self.current.character)
        self._gain_turn_end_ap(self.current.character)
        self._apply_overtime(self.current.character)
        self._apply_anyone_overtime()
        self._release_control(self.current.character)  # a taken-over turn is over once it ends
        self.turns_taken += 1

        start_index = self.turn_index
        while True:
            self.turn_index = (self.turn_index + 1) % len(self.turn_order)
            if self.turn_index == 0:
                self.round += 1
            combatant = self.turn_order[self.turn_index]
            character = combatant.character
            if character.health <= 0:
                if self.is_knocked_out(character):
                    # A knocked-out character's turn is skipped, but its ailments still count down.
                    self._tick_durations(character)
                if self.turn_index == start_index:
                    break  # nobody else is alive; is_over() will be True
                continue

            # _begin_turn ticks durations first (same as it always has), so whether a
            # stun is still active reflects THIS turn's own countdown, not last turn's.
            self._begin_turn(combatant)
            if not self._is_stunned(character):
                break
            self.log.append(f"{self._name(character)} can't act and their turn is skipped.")
            self._release_control(character)  # a stunned character's taken-over turn is lost
            self._apply_overtime(character)
            if self.turn_index == start_index:
                break  # nobody else can act; is_over() / a stalemate is on the caller
        controller = self.controller_of(self.current.character)
        by = f" (controlled by {self._name(controller)})" if controller else ""
        self.log.append(f"-- Round {self.round}: {self._name(self.current.character)}'s turn{by} --")

    def pass_turn(self, character: DemonCharacter) -> ActionOutcome:
        """
        Voluntarily end your turn right now, whatever state it's in — before acting,
        after some attacks but not all of them, after moving, whenever. Unlike guard(),
        there's no restriction on when this is allowed; it costs nothing and changes
        nothing about the character besides ending their turn.
        """
        if character is not self.current.character:
            return ActionOutcome(False, reason="not_your_turn")
        self.log.append(f"{self._name(character)} passes their turn.")
        self.next_turn()
        return ActionOutcome(True)

    def _begin_turn(self, combatant: Combatant) -> None:
        character = combatant.character
        object.__setattr__(character, "attacks_remaining", character.attack_limit)
        object.__setattr__(character, "guarding", False)
        combatant.movement_used = 0
        combatant.move_anchor = None
        combatant.cpu_steps = 0
        combatant.cpu_moves = 0
        combatant.used_item_this_turn = False
        combatant.switched_form_this_turn = False
        combatant.element_used = None
        combatant.sprinting = False
        combatant.cpu_acted = False
        self._tick_durations(character)

    def _settle_affinities(self, character: DemonCharacter) -> None:
        """As a turn ends: a Dragonborn takes on the affinities of the element it used last this
        turn (if it used any), and an Origin those of the traversal form it's in. Until its next turn
        ends, that's how it reacts to being hit — see BATTLE_RULES.md's "Species" section."""
        species = character.species_data
        if species is None:
            return
        used = self._combatant_for(character).element_used
        if species.takes_active_element and used is not None:
            object.__setattr__(character, "active_element", used)
        if species.takes_traversal_affinities or species.collects_shapeshifts:
            object.__setattr__(character, "affinity_form", self._form_for_affinities(character))

    @staticmethod
    def _form_for_affinities(character: DemonCharacter) -> str | None:
        """The form whose affinities an Origin (its traversal form) or a Skinwalker (its shapeshift)
        takes on; None for anyone else."""
        species = character.species_data
        if species and species.takes_traversal_affinities:
            return character.traversal_form
        if species and species.collects_shapeshifts:
            return character.shapeshift
        return None

    def _tick_durations(self, character: DemonCharacter) -> None:
        """
        Ailments and stat modifiers count down at the start of their owner's own turn (and on a
        knocked-out character's skipped one). An ailment's turns are how many more of its owner's
        turns it affects: it counts down as each starts, and one at 0 as a turn starts wears off
        instead — so turns=3 affects three turns (shown as 2, 1, "last turn" during them). An
        ailment with turns=None never ticks down; it lasts until something cures it (nothing gives
        one now — an Action's last ACTION_AILMENT_TURNS — but a battle could hold one).
        """
        remaining = []
        for name, turns in character.ailments:
            if turns is None:
                remaining.append((name, turns))
            elif turns > 0:
                remaining.append((name, turns - 1))
            else:
                self._on_ailment_removed(character, name)
        object.__setattr__(character, "ailments", remaining)
        object.__setattr__(
            character, "stat_modifiers",
            [(stat, amount, turns - 1) for stat, amount, turns in character.stat_modifiers if turns - 1 > 0],
        )

    def _maybe_end_turn(self, user: DemonCharacter) -> None:
        if self.current.character is user and (user.attacks_remaining <= 0 or not self.is_up(user)):
            self.next_turn()

    # ── Puppeteers (see BATTLE_RULES.md's "Species" section) ───────────────────────

    def controller_of(self, character: DemonCharacter) -> DemonCharacter | None:
        """The Puppeteer playing `character`'s turn right now — only during the turn it took
        over, and only while that Puppeteer is still standing."""
        puppeteer = character.controlled_by
        if puppeteer is None or not self._started or character is not self.current.character:
            return None
        if puppeteer.health <= 0:
            self._release_control(character)
            return None
        return puppeteer

    @staticmethod
    def _release_control(character: DemonCharacter) -> None:
        if character.controlled_by is not None:
            object.__setattr__(character, "controlled_by", None)

    def _side(self, character: DemonCharacter) -> bool:
        """Which side `character` is acting for right now: its own, unless a Puppeteer is
        playing its turn, in which case it acts for the Puppeteer's side."""
        return (self.controller_of(character) or character).ally

    def _is_friendly(self, a: DemonCharacter, b: DemonCharacter) -> bool:
        return self._side(a) == self._side(b)

    def _roller(self, character: DemonCharacter) -> DemonCharacter:
        """Whose dice get rolled for `character`'s actions: the Puppeteer's, if one is playing it."""
        return self.controller_of(character) or character

    def control_targets(self, user: DemonCharacter) -> list[DemonCharacter]:
        """Who `user` could take over right now, ignoring its AP/attacks: living opponents that can
        be controlled at all (control_cost isn't None) and aren't already someone's puppet."""
        return [
            c.character for c in self.combatants
            if c.character is not user and c.character.health > 0 and not self._is_friendly(user, c.character)
            and c.character.control_cost is not None and c.character.controlled_by is None
        ]

    async def take_control(self, user: DemonCharacter, target: DemonCharacter) -> ControlOutcome:
        """
        A Puppeteer takes over an opponent's next turn — a full action: it ends the user's turn,
        uses one of their attacks and costs the *target's* `control_cost` in action points (None
        means that target can't be controlled at all). The Puppeteer then has to succeed a
        **Charisma roll** against the target's `puppet_difficulty` — a d20 plus their Charisma
        bonus, which succeeds if the result is at least the difficulty. The cost is spent and the
        turn ends either way; only on success does the Puppeteer play the target's next turn: the
        target acts for the Puppeteer's side, rolled for by the Puppeteer, then goes back to
        normal. Whatever a taken-over turn does to a non-opponent, it does as the Puppeteer's side
        would. See BATTLE_RULES.md.
        """
        refusal = self.control_refusal(user, target)
        if refusal:
            return ControlOutcome(False, reason=refusal)

        # The attempt is made: the full action is spent whether or not the roll succeeds.
        user.action_points -= target.control_cost
        object.__setattr__(user, "attacks_remaining", user.attacks_remaining - 1)

        difficulty = target.puppet_difficulty
        bonus = user.get_stat_bonus("charisma")
        [roll] = await prompt_roll(
            20, bonus, self._roller(user), bonus_from="Charisma",
            result_note=lambda r: f"Needs {difficulty}: " + ("takes control" if r >= difficulty else "fails"))
        controlled = roll >= difficulty
        if controlled:
            object.__setattr__(target, "controlled_by", user)
            self.log.append(
                f"{self._name(user)} takes control of {self._name(target)} "
                f"({target.control_cost} AP, Charisma {roll} vs {difficulty}) — they will play its next turn."
            )
        else:
            self.log.append(
                f"{self._name(user)} fails to take control of {self._name(target)} "
                f"({target.control_cost} AP spent, Charisma {roll} vs {difficulty})."
            )
        self.next_turn()  # using a full action always ends the turn
        return ControlOutcome(True, controlled=controlled, roll=roll, difficulty=difficulty)

    def control_refusal(self, user: DemonCharacter, target: DemonCharacter) -> str | None:
        """Why take_control() would refuse this right now (None = it wouldn't)."""
        if user is not self.current.character:
            return "not_your_turn"
        species = user.species_data
        if not (species and species.can_puppeteer):
            return "not_a_puppeteer"
        if self._blocks(user, "use_action"):  # it's a full action, like any Action
            return "prone" if user.has_ailment("PRONE") else "forgetful"
        if target is user or target.health <= 0:
            return "invalid_target"
        if self._is_friendly(user, target):
            return "not_an_opponent"
        if target.control_cost is None:
            return "uncontrollable"
        if target.controlled_by is not None:
            return "already_controlled"
        if user.action_points < target.control_cost:
            return "no_action_points"
        if user.attacks_remaining < 1:
            return "not_enough_attacks"
        return None

    # ── Origin traversal forms (see BATTLE_RULES.md's "Species" section) ───────────

    def can_switch_traversal_form(self, user: DemonCharacter) -> bool:
        """Whether it's `user`'s turn, they have a traversal form to switch to, and they haven't
        switched yet this turn."""
        return (self._started and user is self.current.character and bool(user.traversal_forms)
                and not self._combatant_for(user).switched_form_this_turn)

    def switch_traversal_form(self, user: DemonCharacter, name: str | None) -> ActionOutcome:
        """Change which traversal form `user` is in (None = none of them) — once per turn, and it
        costs nothing: no attack, no action points, and it doesn't end the turn. The form changes how
        it moves straight away (speed_of, movement_mode); its affinities follow when the turn ends."""
        if user is not self.current.character:
            return ActionOutcome(False, reason="not_your_turn")
        combatant = self._combatant_for(user)
        if combatant.switched_form_this_turn:
            return ActionOutcome(False, reason="already_switched")
        if name is not None and not any(f.name == name for f in user.traversal_forms):
            return ActionOutcome(False, reason="unknown_form")
        if name == user.traversal_form:
            return ActionOutcome(False, reason="already_in_that_form")
        if not self._commit_move(user):
            return ActionOutcome(False, reason="fell")
        form = next((f for f in user.traversal_forms if f.name == name), None)
        if self._would_fall(user, form.movement if form else WALK) and self._landing_spot(user) is None:
            return ActionOutcome(False, reason="no_room")  # it would fall with nowhere to land
        user.set_traversal_form(name)
        combatant.switched_form_this_turn = True
        self.log.append(
            f"{self._name(user)} switches to {name}." if name else f"{self._name(user)} leaves their traversal form."
        )
        self._fall_if_grounded(user)
        return ActionOutcome(True)

    @staticmethod
    def traversal_form_of(character: DemonCharacter) -> OriginForm | None:
        return next((f for f in character.traversal_forms if f.name == character.traversal_form), None)

    def _body_form(self, character: DemonCharacter):
        """What's shaping how it moves: a Skinwalker's shapeshift or an Origin's traversal form (both
        have `speed_bonus` and `movement`), or None."""
        return character.current_shapeshift or self.traversal_form_of(character)

    def base_speed_of(self, character: DemonCharacter) -> int:
        """Speed, plus what the traversal form or shapeshift it's in adds — not counting a sprint."""
        form = self._body_form(character)
        return character.speed + (form.speed_bonus if form else 0)

    def speed_of(self, character: DemonCharacter) -> int:
        """Its speed this turn: base_speed_of, doubled (SPRINT_SPEED_MULTIPLIER) while sprinting."""
        sprinting = self._combatant_for(character).sprinting
        return self.base_speed_of(character) * (SPRINT_SPEED_MULTIPLIER if sprinting else 1)

    def movement_mode(self, character: DemonCharacter) -> str:
        """How it gets around: core.attack_forms.WALK, FLY or BURROW, from its traversal form or
        shapeshift."""
        form = self._body_form(character)
        return form.movement if form else WALK

    @staticmethod
    def size_of(character: DemonCharacter) -> tuple[int, int, int]:
        """Its body's (x, y, z): a shapeshift's size, a Demon's type's size, otherwise CHARACTER_SIZE."""
        shape = character.current_shapeshift
        if shape:
            return shape.dimensions
        demon = character.current_demon_type
        return demon.dimensions if demon else CHARACTER_SIZE

    def altitude_of(self, character: DemonCharacter) -> int:
        """Meters off the ground (always 0 in Strategy, which has no map)."""
        return self._combatant_for(character).altitude

    def body_of(
        self, character: DemonCharacter, *, anchor: Position | None = None, facing: str | None = None,
        altitude: int | None = None, size: tuple | None = None,
    ) -> Body | None:
        """Its Body as it is — or with any of those changed, to ask "what if". None without a position
        (STRATEGY)."""
        combatant = self._combatant_for(character)
        anchor = combatant.position if anchor is None else anchor
        if anchor is None:
            return None
        x, y, z = self.size_of(character) if size is None else size
        rows, cols = oriented(x, y, combatant.facing if facing is None else facing)
        return Body(anchor[0], anchor[1], rows, cols, combatant.altitude if altitude is None else altitude, z)

    # ── Skinwalker shapeshifts (see BATTLE_RULES.md's "Species" section) ─────────────

    def can_switch_shapeshift(self, user: DemonCharacter) -> bool:
        """Whether it's `user`'s turn, it's a Skinwalker with a shapeshift to change into, and it
        hasn't switched yet this turn."""
        species = user.species_data
        return (self._started and user is self.current.character and bool(species and species.collects_shapeshifts)
                and bool(user.shapeshift_forms) and not self._combatant_for(user).switched_form_this_turn)

    def shapeshift_refusal(self, user: DemonCharacter, name: str | None) -> str | None:
        """Why switch_shapeshift() would refuse this right now (None = it wouldn't)."""
        if user is not self.current.character:
            return "not_your_turn"
        species = user.species_data
        if not (species and species.collects_shapeshifts):
            return "not_a_skinwalker"
        if self._combatant_for(user).switched_form_this_turn:
            return "already_switched"
        key = canonical_shapeshift(name) if name is not None else None
        if name is not None and (key not in user.shapeshift_forms or key not in SHAPESHIFT_POOL):
            return "unknown_form"
        if key == user.shapeshift:
            return "already_in_that_form"
        if self._water_shape(key) and self.battle_type is not BattleType.TACTICS:
            return "needs_water"  # (STRATEGY has no terrain, so no water)
        if self.battle_type is BattleType.TACTICS:
            spot = self._room_for(user, key)
            if spot is None:
                return self._no_room_reason(user, key)
            shape = SHAPESHIFT_POOL.get(key)
            if self._would_fall(user, shape.movement if shape else WALK) \
                    and self._landing_spot(user, near=spot, size=self._size_named(key)) is None:
                return "no_room"  # it would fall with nowhere to land
        return None

    @staticmethod
    def _size_named(name: str | None) -> tuple[int, int, int]:
        return SHAPESHIFT_POOL[name].dimensions if name else CHARACTER_SIZE

    def _room_for(self, user: DemonCharacter, name: str | None, *, water: bool | None = None) -> Position | None:
        """Where `user`'s top-left tile would be in that shape: where it is now if the body fits there,
        otherwise the nearest spot whose body still covers the tile it's on. None if there's no room.
        A sea creature's shape (needs_water) also needs its body on Water there; water=False skips that."""
        size = self._size_named(name)
        water = self._water_shape(name) if water is None else water
        rows, cols = oriented(size[0], size[1], self._combatant_for(user).facing)
        r, c = self.position_of(user)
        spots = sorted(((r - dr, c - dc) for dr in range(rows) for dc in range(cols)),
                       key=lambda p: (abs(p[0] - r) + abs(p[1] - c)))
        return next((spot for spot in spots if self._body_refusal(user, spot, size=size) is None
                     and (not water or self._in_water(user, anchor=spot, size=size))), None)

    def _no_room_reason(self, user: DemonCharacter, name: str | None) -> str:
        """Why _room_for found nothing: the body fits, just not on Water (needs_water), or it doesn't fit."""
        if self._water_shape(name) and self._room_for(user, name, water=False) is not None:
            return "needs_water"
        return "no_room"

    # ── Water: sea creatures' shapeshifts (Shapeshift.needs_water; BATTLE_RULES.md's "Water") ──

    @staticmethod
    def _water_shape(name: str | None) -> bool:
        shape = SHAPESHIFT_POOL.get(name) if name else None
        return bool(shape and shape.needs_water)

    def _in_water(
        self, character: DemonCharacter, *, anchor: Position | None = None, size: tuple | None = None,
        facing: str | None = None,
    ) -> bool:
        """Whether its body (as it is, or with any of those changed) is in water: on the ground with at
        least one of its tiles on Water. Never in STRATEGY, which has no terrain."""
        if self.battle_type is not BattleType.TACTICS:
            return False
        body = self.body_of(character, anchor=anchor, size=size, facing=facing)
        return body is not None and body.altitude == 0 and any(
            0 <= r < self.grid.rows and 0 <= c < self.grid.cols and self.grid.get(r, c) == SquareType.WATER
            for r, c in body.tiles)

    def is_beached(self, character: DemonCharacter, *, anchor: Position | None = None,
                   facing: str | None = None) -> bool:
        """A Skinwalker in a sea creature's shape out of water (where it is, or at `anchor`): it can't
        move until it changes form. Others can still push it, back into the water too."""
        return (self.battle_type is BattleType.TACTICS and self._water_shape(getattr(character, "shapeshift", None))
                and self.position_of(character) is not None
                and not self._in_water(character, anchor=anchor, facing=facing))

    def switch_shapeshift(self, user: DemonCharacter, name: str | None) -> ActionOutcome:
        """A Skinwalker turns into one of its shapeshifts (None = back into its own body) — once per
        turn, shared with nothing else, and it costs nothing: no attack, no action points, and it
        doesn't end the turn. Its attacks, speed, movement and size change straight away (a bigger
        body needs room, see _room_for); its affinities follow when the turn ends."""
        refusal = self.shapeshift_refusal(user, name)
        if refusal:
            return ActionOutcome(False, reason=refusal)
        if not self._commit_move(user):
            return ActionOutcome(False, reason="fell")
        combatant = self._combatant_for(user)
        key = canonical_shapeshift(name) if name is not None else None
        if self.battle_type is BattleType.TACTICS:
            combatant.position = self._room_for(user, key)
        user.set_shapeshift(key)
        combatant.switched_form_this_turn = True
        self.log.append(
            f"{self._name(user)} turns into {with_article(key)}." if key else f"{self._name(user)} returns to their own body."
        )
        self._fall_if_grounded(user)
        return ActionOutcome(True)

    # ── Flight and sprinting (see BATTLE_RULES.md's "Movement & speed" section) ──────

    def _would_fall(self, character: DemonCharacter, movement: str) -> bool:
        return self.battle_type is BattleType.TACTICS and self.altitude_of(character) > 0 and movement != FLY

    def _landing_spot(
        self, character: DemonCharacter, *, near: Position | None = None, size: tuple | None = None,
    ) -> Position | None:
        """The nearest spot (to `near`, by default where it is) where its body fits on the ground."""
        near = self.position_of(character) if near is None else near
        spots = sorted(((r, c) for r in range(self.grid.rows) for c in range(self.grid.cols)),
                       key=lambda p: (max(abs(p[0] - near[0]), abs(p[1] - near[1])), abs(p[0] - near[0]) + abs(p[1] - near[1])))
        return next((s for s in spots if self._body_refusal(character, s, size=size, altitude=0) is None), None)

    def _fall_if_grounded(self, character: DemonCharacter) -> None:
        """Something off the ground that can't fly any more drops: onto the nearest spot its body fits,
        taking FALL_DAMAGE_FRACTION of its max health per meter fallen (through Defense), and whatever
        the ground it lands on does. See BATTLE_RULES.md."""
        if not self._would_fall(character, self.movement_mode(character)):
            return
        combatant = self._combatant_for(character)
        meters = combatant.altitude
        landing = combatant.position = self._landing_spot(character)
        combatant.altitude = 0
        delta, _reflected = self._apply_damage(
            character, 1.0, character.max_health * FALL_DAMAGE_FRACTION * meters, 100, FALL_DAMAGE_ELEMENT,
        )
        self.log.append(f"{self._name(character)} falls {meters} m to {landing}: {delta:+.0f} HP.")
        self._enter_tile(character, None)
        if character.health <= 0 and character is self.current.character:
            self.next_turn()

    def can_take_off(self, character: DemonCharacter) -> bool:
        """Taking off needs TAKEOFF_SPEED (traversal form or shapeshift included), or a sprint."""
        return self.base_speed_of(character) >= TAKEOFF_SPEED or self._combatant_for(character).sprinting

    def altitude_refusal(self, character: DemonCharacter, altitude: int) -> str | None:
        """Why change_altitude() would refuse this right now (None = it wouldn't)."""
        if self.battle_type is not BattleType.TACTICS:
            return "not_a_tactics_battle"
        if character is not self.current.character:
            return "not_your_turn"
        if self._blocks(character, "move"):
            return "locked"
        if isinstance(altitude, bool) or not isinstance(altitude, int) or altitude < 0:
            return "invalid_altitude"
        if MAX_ALTITUDE is not None and altitude > MAX_ALTITUDE:
            return "too_high"
        now = self.altitude_of(character)
        if altitude == now:
            return "already_there"
        if self.movement_mode(character) != FLY:
            return "cant_fly"
        if now == 0 and not self.can_take_off(character):
            return "too_slow_to_take_off"
        if abs(altitude - now) > self.movement_remaining(character):
            return "too_far"
        position = self.position_of(character)
        for level in range(min(now, altitude), max(now, altitude) + 1):
            refusal = self._body_refusal(character, position, altitude=level)
            if refusal:
                return refusal  # someone in the way, or landing on void
        return None

    def change_altitude(self, character: DemonCharacter, altitude: int) -> ActionOutcome:
        """A flyer goes up or down to `altitude` meters, straight up or down from where it is, for 1
        movement a meter. Leaving the ground (taking off) needs TAKEOFF_SPEED or a sprint; after that
        only movement. See BATTLE_RULES.md's "Movement & speed" section."""
        refusal = self.altitude_refusal(character, altitude)
        if refusal:
            return ActionOutcome(False, reason=refusal)
        if not self._commit_move(character):
            return ActionOutcome(False, reason="fell")
        combatant = self._combatant_for(character)
        was = combatant.altitude
        combatant.movement_used += abs(altitude - was)
        combatant.altitude = altitude
        verb = "takes off to" if was == 0 else "lands" if altitude == 0 else "rises to" if altitude > was else "drops to"
        self.log.append(f"{self._name(character)} {verb}{'' if altitude == 0 else f' {altitude} m'}.")
        if altitude == 0:
            self._enter_tile(character, None)
            if character.health <= 0:
                self.next_turn()
        return ActionOutcome(True)

    def sprint_refusal(self, character: DemonCharacter) -> str | None:
        """Why sprint() would refuse this right now (None = it wouldn't)."""
        if self.battle_type is not BattleType.TACTICS:
            return "not_a_tactics_battle"
        if character is not self.current.character:
            return "not_your_turn"
        combatant = self._combatant_for(character)
        if combatant.sprinting:
            return "already_sprinting"
        if self._blocks(character, "move"):
            return "locked"
        if character.action_points < SPRINT_AP_COST:
            return "no_action_points"
        return None

    def sprint(self, character: DemonCharacter) -> ActionOutcome:
        """Spend SPRINT_AP_COST action points to sprint for the rest of the turn: speed doubled
        (SPRINT_SPEED_MULTIPLIER, movement already spent stays spent), a flyer may take off however
        slow it is, and it can't guard this turn."""
        refusal = self.sprint_refusal(character)
        if refusal:
            return ActionOutcome(False, reason=refusal)
        character.action_points -= SPRINT_AP_COST
        self._combatant_for(character).sprinting = True
        self.log.append(f"{self._name(character)} sprints.")
        return ActionOutcome(True)

    # ── Ailments (see BATTLE_RULES.md's "Ailments" and "Technical moves" sections) ──

    @staticmethod
    def _ailment_rule(name: str) -> AilmentRule:
        return AILMENT_RULES.get(name, _NO_RULE)

    MAX_EVENTS = 100

    def _note_event(self, character: DemonCharacter, kind: str, *, amount: float | None = None,
                    label: str | None = None) -> None:
        """Record something for the screen to show over `character` (see self.events)."""
        event = {"who": character, "kind": kind, "amount": amount, "label": label}
        self.events.append(event)
        self.happened.append((self.happened[-1][0] + 1 if self.happened else 1, event))
        del self.events[:-self.MAX_EVENTS], self.happened[:-self.MAX_EVENTS]

    def _add_ailment(self, character: DemonCharacter, name: str, turns: int | None, *, source: DemonCharacter | None = None) -> None:
        """Ailments don't stack: getting one you already have restarts it at `turns` instead (never
        shortening it, and one with no end stays endless) — BATTLE_RULES.md's "Ailments"."""
        self._note_event(character, "ailment", label=name)
        existing = [t for n, t in character.ailments if n == name]
        if existing:
            old = existing[0]
            turns = None if old is None or turns is None else max(old, turns)
            object.__setattr__(character, "ailments",
                               [(n, turns if n == name else t) for n, t in character.ailments])
        else:
            object.__setattr__(character, "ailments", [*character.ailments, (name, turns)])
        if name == "TAUNTED" and source is not None:
            object.__setattr__(character, "taunted_by", source)

    def _remove_ailment(self, character: DemonCharacter, name: str) -> bool:
        """Remove one instance of the named ailment, if present. Returns whether it was there."""
        for i, (existing, _turns) in enumerate(character.ailments):
            if existing == name:
                object.__setattr__(character, "ailments", character.ailments[:i] + character.ailments[i + 1:])
                self._on_ailment_removed(character, name)
                return True
        return False

    def _on_ailment_removed(self, character: DemonCharacter, name: str) -> None:
        """Side effects of an ailment going away, however it happens (expiry, a cure, or
        a technical hit) — currently just clearing TAUNTED's forced target."""
        if name == "TAUNTED" and character.taunted_by is not None:
            object.__setattr__(character, "taunted_by", None)

    def _is_stunned(self, character: DemonCharacter) -> bool:
        return any(self._ailment_rule(name).stuns for name, _turns in character.ailments)

    def _always_crit(self, character: DemonCharacter) -> bool:
        return any(self._ailment_rule(name).always_crit for name, _turns in character.ailments)

    def _unmissable(self, character: DemonCharacter) -> bool:
        return any(self._ailment_rule(name).unmissable for name, _turns in character.ailments)

    def _blocks(self, character: DemonCharacter, what: str) -> bool:
        """what is one of: attack, use_action, guard, use_item, move, imbue."""
        return any(what in self._ailment_rule(name).blocks for name, _turns in character.ailments)

    def _damage_amplify(self, character: DemonCharacter) -> float:
        amplify = 1.0
        for name, _turns in character.ailments:
            rule = self._ailment_rule(name)
            if rule.damage_amplify:
                amplify *= rule.damage_amplify
        return amplify

    def _heal_amplify(self, character: DemonCharacter) -> float:
        amplify = 1.0
        for name, _turns in character.ailments:
            rule = self._ailment_rule(name)
            if rule.support_heal_amplify:
                amplify *= rule.support_heal_amplify
        return amplify

    def _check_technical(self, target: DemonCharacter, element: str, d20: int, *, forced_movement: bool = False) -> str | None:
        """The name of the ailment that makes this hit technical against target, if any —
        see BATTLE_RULES.md's "Technical moves" section."""
        for name, _turns in target.ailments:
            rule = self._ailment_rule(name)
            if rule.technical_on_nat20 and d20 == 50:
                return name
            if rule.technical_elements and element in rule.technical_elements:
                return name
            if rule.technical_except_elements and element not in rule.technical_except_elements:
                return name
            if rule.technical_on_forced_movement and forced_movement:
                return name
        return None

    def _maybe_wake(self, character: DemonCharacter) -> None:
        """SLEEP has a chance to end whenever the sleeper is successfully hit."""
        for name, _turns in list(character.ailments):
            rule = self._ailment_rule(name)
            if rule.wake_chance_on_hit and random.random() < rule.wake_chance_on_hit:
                self._remove_ailment(character, name)

    def _apply_overtime(self, character: DemonCharacter) -> None:
        """Ailments whose overtime effect fires at the end of the afflicted's OWN turn
        (BURN, POISON, REGENERATION)."""
        if character.health <= 0:
            return
        for name, _turns in list(character.ailments):
            rule = self._ailment_rule(name)
            if rule.overtime == "own_turn_end":
                self._tick_overtime(character, name, rule)

    def _apply_anyone_overtime(self) -> None:
        """Ailments whose overtime effect fires whenever ANYONE's turn ends (SLEEP) —
        checked against every living combatant once per turn that ends."""
        for combatant in self.combatants:
            character = combatant.character
            if character.health <= 0:
                continue
            for name, _turns in list(character.ailments):
                rule = self._ailment_rule(name)
                if rule.overtime == "anyone_turn_end":
                    self._tick_overtime(character, name, rule)

    def _tick_overtime(self, character: DemonCharacter, name: str, rule: AilmentRule) -> None:
        # 10% of max health per tick — not a formula the source rules specify, see
        # BATTLE_RULES.md's "Assumption" note under Ailments.
        amount = character.max_health * 0.1
        if rule.overtime_kind == "heal":
            healed = min(int(amount), character.max_health - character.health)
            self._change_health(character, healed)
            if healed:
                self.log.append(f"{self._name(character)} recovers {healed} HP from {name}.")
        elif rule.overtime_kind == "damage":
            delta, _reflected = self._apply_damage(character, 1.0, amount, 100, rule.overtime_element,
                                                   ignore_defense=True)
            self.log.append(f"{self._name(character)} takes {-delta:.0f} {rule.overtime_element} damage from {name}.")

    # ── Targeting & movement ─────────────────────────────────────────────────────

    def position_of(self, character: DemonCharacter) -> Position | None:
        return self._combatant_for(character).position

    def distance(self, a: DemonCharacter, b: DemonCharacter) -> int | None:
        """Distance between the nearest parts of their bodies, height included (see body_distance).
        None if either combatant has no position (STRATEGY)."""
        return self.distance_from(a, b)

    def distance_from(
        self, character: DemonCharacter, other: DemonCharacter, *, anchor: Position | None = None,
        altitude: int | None = None,
    ) -> int | None:
        """How far `character` is from `other` — or would be, with its top-left tile on `anchor` and/or
        at `altitude`."""
        a, b = self.body_of(character, anchor=anchor, altitude=altitude), self.body_of(other)
        return None if a is None or b is None else body_distance(a, b)

    def tiles_of(self, character: DemonCharacter) -> list[Position]:
        """Every tile its body covers, whatever its altitude (none in STRATEGY)."""
        body = self.body_of(character)
        return [] if body is None else body.tiles

    def _others(self, character: DemonCharacter | None) -> list[Body]:
        return [b for c in self.combatants if c.character is not character for b in [self.body_of(c.character)] if b]

    def _body_refusal(
        self, character: DemonCharacter, anchor: Position, *, size: tuple | None = None, facing: str | None = None,
        altitude: int | None = None,
    ) -> str | None:
        """Why its body (as it is, or with any of those changed) couldn't be with its top-left tile on
        `anchor`: out_of_bounds, invalid_tile (on the ground over void) or occupied (overlapping
        someone, height included — a flyer can hover over a shorter body). None if it could."""
        body = self.body_of(character, anchor=anchor, size=size, facing=facing, altitude=altitude)
        if not all(0 <= r < self.grid.rows and 0 <= c < self.grid.cols for r, c in body.tiles):
            return "out_of_bounds"
        if body.altitude == 0 and any(self.grid.get(*tile) == SquareType.EMPTY for tile in body.tiles):
            return "invalid_tile"
        if any(body_distance(body, other) == 0 for other in self._others(character)):
            return "occupied"
        return None

    def _in_range_form(self, user: DemonCharacter, target: DemonCharacter, form: AttackForm) -> bool:
        if self.battle_type is BattleType.STRATEGY:
            return True
        dist = self.distance(user, target)
        return dist is not None and dist <= form.range

    def _in_range_action(self, user: DemonCharacter, targets: list[DemonCharacter], action: Action) -> bool:
        if self.battle_type is BattleType.STRATEGY:
            return True
        return all(self.distance(user, target) is not None and self.distance(user, target) <= action.range
                   for target in targets)

    # ── Area Actions ──────────────────────────────────────────────────────────

    def area_tiles(self, user: DemonCharacter, action: Action, center: Position | None = None) -> set[Position]:
        """The map tiles an area Action covers (TACTICS): a circle, `action.radius` meters (tiles) from
        the centre of the tile it's aimed at (`center`, area "target"), from the nearest tile of the
        user's body (area "user"), or from the nearest tile of the user's body anywhere along its
        self_move, from where it starts to where it stops (area "path": the rush). A tile is in it if
        its centre is. Height doesn't count: anyone over a covered tile is in it, however high. See
        BATTLE_RULES.md's "Area Actions"."""
        if self.grid is None or not action.area:
            return set()
        if action.area == "path":
            sources = self.path_tiles(user, action)
        elif action.area == "user":
            sources = self.tiles_of(user)
        else:
            sources = [center] if center is not None else []
        if not sources:
            return set()
        reach = int(action.radius)
        squared = action.radius ** 2
        tiles = set()
        for sr, sc in sources:
            for r in range(max(0, sr - reach), min(self.grid.rows, sr + reach + 1)):
                for c in range(max(0, sc - reach), min(self.grid.cols, sc + reach + 1)):
                    if (r - sr) ** 2 + (c - sc) ** 2 <= squared:
                        tiles.add((r, c))
        return tiles

    def path_tiles(self, user: DemonCharacter, action: Action) -> set[Position]:
        """Every tile the user's body covers on a "path" Action's rush: where it is now, and each step
        of its self_move (forced_path: it stops early where its body wouldn't fit)."""
        if self.grid is None or not action.self_move or self.position_of(user) is None:
            return set()
        facing = self._combatant_for(user).facing
        anchors = [self.position_of(user), *self.forced_path(user, facing, action.self_move)]
        return {tile for anchor in anchors for tile in self.body_of(user, anchor=anchor).tiles}

    def area_targets(self, user: DemonCharacter, action: Action, center: Position | None = None) -> list[DemonCharacter]:
        """Who an area Action catches (TACTICS): everyone still standing with any tile of their body in
        area_tiles, except the user — teammates included (they get its support, enemies its damage)."""
        tiles = self.area_tiles(user, action, center)
        return [c.character for c in self.combatants
                if c.character is not user and self.in_fight(c.character) and c.position is not None
                and tiles.intersection(self.tiles_of(c.character))]

    def _distance_to_tile(self, user: DemonCharacter, tile: Position) -> int:
        """How far a tile (on the ground) is from the user's body, like any range: height included."""
        return body_distance(self.body_of(user), Body(*tile))

    def _area_aim_refusal(self, user: DemonCharacter, action: Action, center: Position | None, *,
                          ignore_range: bool) -> str | None:
        if action.area != "target":
            return None
        if center is None:
            return "no_center"
        if not (0 <= center[0] < self.grid.rows and 0 <= center[1] < self.grid.cols):
            return "out_of_bounds"
        if not ignore_range and self._distance_to_tile(user, center) > action.range:
            return "out_of_range"
        return None

    def is_close(self, user: DemonCharacter, target: DemonCharacter) -> bool:
        """Within 1 tile of each other, for a form's melee_damage_multiplier. Only on a grid: in
        Strategy nobody has a position, so nobody is close."""
        if self.battle_type is not BattleType.TACTICS or target is user:
            return False
        dist = self.distance(user, target)
        return dist is not None and dist <= 1

    def _in_melee_range(self, user: DemonCharacter, target: DemonCharacter) -> bool:
        if self.battle_type is BattleType.STRATEGY or target is user:
            return True
        dist = self.distance(user, target)
        return dist is not None and dist <= 1

    def routes(self, start: Position, mover: DemonCharacter | None = None) -> dict[Position, Route]:
        """The cheapest way for `mover`'s body (top-left tile on `start`) to every spot it can reach
        and stop on, keyed by where its top-left tile would be — a step in any of the 8 directions
        costing what the ground it steps onto costs (TERRAIN_MOVE_COST; for a big body, the dearest of
        the tiles it newly covers). Walking goes around void and other characters, and a big body
        only goes where all of it fits. How `mover` gets around (movement_mode) changes that: a flyer
        pays 1 a step and can fly over void, a burrower passes under other characters, and neither is
        hurt by Dangerous tiles — but nobody can stop on void or on someone else. When two routes cost
        the same, the one hurting over fewer Dangerous tiles wins. `start` itself isn't in the result.
        With no `mover`, a 1x1 walker standing on `start`. It keeps its facing and altitude all the
        way (see move and change_altitude); a flyer off the ground passes over anyone it clears, and
        can stop over void."""
        if mover is None:
            mover = next((c.character for c in self.combatants if c.position == start), None)
        mode = self.movement_mode(mover) if mover is not None else WALK
        shape = self.body_of(mover, anchor=start) if mover is not None else Body(*start)
        # It keeps its height all the way, so the only bodies it can bump into are the ones whose
        # meters overlap its own: their tiles are what's blocked.
        blocked = {tile for other in self._others(mover)
                   if gap(other.altitude, other.height, shape.altitude, shape.height) == 0 for tile in other.tiles}

        offsets = [(dr, dc) for dr in range(shape.rows) for dc in range(shape.cols)]
        rows, cols, cells = self.grid.rows, self.grid.cols, self.grid  # cells[r][c]: the terrain there
        looked_at: dict[Position, tuple | None] = {}
        # A sea creature's shape can leave the water, but wherever none of it is on Water it's beached:
        # it can stop there and go no further (see is_beached).
        sea_creature = (mover is not None and shape.altitude == 0
                        and self._water_shape(getattr(mover, "shapeshift", None)))

        def look(anchor: Position) -> tuple | None:
            """(its tiles, whether any is void, whether any is blocked, whether any is Water) there; None if
            off the map."""
            if anchor not in looked_at:
                tiles = frozenset((anchor[0] + dr, anchor[1] + dc) for dr, dc in offsets)
                if all(0 <= r < rows and 0 <= c < cols for r, c in tiles):
                    looked_at[anchor] = (tiles, any(cells[r][c] == SquareType.EMPTY for r, c in tiles),
                                         not blocked.isdisjoint(tiles),
                                         any(cells[r][c] == SquareType.WATER for r, c in tiles))
                else:
                    looked_at[anchor] = None
            return looked_at[anchor]

        best: dict[Position, Route] = {}
        queue: list[tuple[int, int, Position, tuple[Position, ...]]] = [(0, 0, start, ())]
        settled = set()
        while queue:
            cost, hazards, position, path = heapq.heappop(queue)
            if position in settled:
                continue
            settled.add(position)
            here = look(position)
            if position != start and not here[2] and (shape.altitude > 0 or not here[1]):
                best[position] = Route(cost, hazards, path)
            if sea_creature and not here[3]:
                continue  # beached here
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    step = (position[0] + dr, position[1] + dc)
                    if step in settled:
                        continue
                    there = look(step)
                    if there is None or (mode != FLY and there[1]) or (mode != BURROW and there[2]):
                        continue
                    entered = [cells[r][c] for r, c in there[0] - here[0]]
                    step_cost = 1 if mode == FLY else max(TERRAIN_MOVE_COST[t] for t in entered)
                    hurts = mode == WALK and shape.altitude == 0 and SquareType.DANGEROUS in entered
                    heapq.heappush(queue, (cost + step_cost, hazards + hurts, step, (*path, step)))
        return best

    def reachable_routes(self, character: DemonCharacter) -> dict[Position, Route]:
        """routes() from where `character` stands, limited to what it has left to spend this turn."""
        position = self._combatant_for(character).position
        remaining = self.movement_remaining(character)
        return {tile: route for tile, route in self.routes(position, character).items() if route.cost <= remaining}

    def move_refusal(self, character: DemonCharacter, position: Position) -> str | None:
        """Why move() would refuse this right now (None = it wouldn't)."""
        if self.battle_type is not BattleType.TACTICS:
            return "not_a_tactics_battle"
        if character is not self.current.character:
            return "not_your_turn"
        if self._blocks(character, "move"):
            return "locked"
        if self.is_beached(character):
            return "beached"
        refusal = self._body_refusal(character, position)
        if refusal:
            return refusal
        route = self.routes(self._combatant_for(character).position, character).get(position)
        if route is None:
            return "no_path"
        if route.cost > self.movement_remaining(character):
            return "too_far"
        return None

    def move(self, character: DemonCharacter, position: Position) -> ActionOutcome:
        if not self._commit_move(character):  # (a person's free repositioning, before a real move)
            return ActionOutcome(False, reason="fell")
        refusal = self.move_refusal(character, position)
        if refusal:
            return ActionOutcome(False, reason=refusal)

        combatant = self._combatant_for(character)
        route = self.routes(combatant.position, character)[position]
        previous_position = combatant.position
        combatant.movement_used += route.cost
        self.log.append(f"{self._name(character)} moves to {position}.")
        for tile in route.path:
            previous, combatant.position = combatant.position, tile
            self._enter_tile(character, previous)
            if character.health <= 0:
                break
        # Voluntary movement turns you to face the way you walked; being forced to
        # move (see _apply_forced_move) does not. A long body turns with it — if it fits that way.
        # (Not one the ground killed: it's off the map.)
        facing = self._facing_from_delta(previous_position, combatant.position) if combatant.position else combatant.facing
        if facing != combatant.facing:
            if self._body_refusal(character, combatant.position, facing=facing) is None:
                combatant.facing = facing
            else:
                self.log.append(f"{self._name(character)} has no room to turn {facing}.")
        if character.health <= 0:
            self.next_turn()  # the ground finished them off
        return ActionOutcome(True)

    # ── Free repositioning (the desktop's movement ring) ────────────────────────────
    # A person can move anywhere their movement reaches from where this turn's move started, as often
    # as they like: nothing's spent and the ground does nothing until the move counts — when they
    # attack, use an Action, change altitude or form, or the turn ends (_commit_move). Then the path
    # from the start to where they stand is walked for real (its cost spent, Dangerous tiles hurting)
    # and the next ring starts from there. move() is the one-step version the CPU uses.

    def move_start(self, character: DemonCharacter) -> Position | None:
        """Where `character`'s uncommitted move started (None if nothing's pending)."""
        anchor = self._combatant_for(character).move_anchor
        return anchor[0] if anchor else None

    def reposition_routes(self, character: DemonCharacter) -> dict[Position, Route]:
        """Every spot reposition() could take `character` to right now: routes from where its move
        started, within what it has left to spend (the start itself isn't in it)."""
        combatant = self._combatant_for(character)
        if combatant.position is None or self.battle_type is not BattleType.TACTICS:
            return {}
        start, start_facing = combatant.move_anchor or (combatant.position, combatant.facing)
        now = combatant.position, combatant.facing
        combatant.position, combatant.facing = start, start_facing  # routes measure the body from there
        try:
            routes = self.routes(start, character)
        finally:
            combatant.position, combatant.facing = now
        remaining = self.movement_remaining(character)
        return {tile: route for tile, route in routes.items() if route.cost <= remaining}

    def reposition_refusal(self, character: DemonCharacter, position: Position) -> str | None:
        """Why reposition() would refuse this right now (None = it wouldn't)."""
        if self.battle_type is not BattleType.TACTICS:
            return "not_a_tactics_battle"
        if character is not self.current.character:
            return "not_your_turn"
        if self._blocks(character, "move"):
            return "locked"
        if position == self.move_start(character):
            return None  # back where the move started
        anchor = self._combatant_for(character).move_anchor
        if self.is_beached(character, anchor=anchor[0] if anchor else None, facing=anchor[1] if anchor else None):
            return "beached"
        if position not in self.reposition_routes(character):
            refusal = self._body_refusal(character, position)
            return refusal or "too_far"
        return None

    def reposition(self, character: DemonCharacter, position: Position) -> ActionOutcome:
        """Put `character` on `position` without spending anything yet (see the section comment);
        it turns to face the way it went, if its body fits that way. Back on the start = no move."""
        refusal = self.reposition_refusal(character, position)
        if refusal:
            return ActionOutcome(False, reason=refusal)
        combatant = self._combatant_for(character)
        start, start_facing = combatant.move_anchor or (combatant.position, combatant.facing)
        if position == start:
            combatant.position, combatant.facing, combatant.move_anchor = start, start_facing, None
            return ActionOutcome(True)
        combatant.move_anchor = (start, start_facing)
        combatant.position = position
        facing = self._facing_from_delta(start, position)
        fits = self._body_refusal(character, position, facing=facing) is None
        combatant.facing = facing if fits else start_facing
        return ActionOutcome(True)

    def _commit_move(self, character: DemonCharacter, *, advance_on_death: bool = True) -> bool:
        """Make `character`'s pending move count: spend the path's cost from where it started and walk
        it for real (Dangerous tiles hurt). Returns whether it's still up afterwards; one the ground
        finished off ends its turn (unless `advance_on_death` is False — next_turn is already doing it)."""
        combatant = self._combatant_for(character)
        if combatant.move_anchor is None:
            return True
        end, end_facing = combatant.position, combatant.facing
        start, start_facing = combatant.move_anchor
        combatant.move_anchor = None
        combatant.position, combatant.facing = start, start_facing
        route = self.routes(start, character).get(end)
        if route is None:  # (nothing on its own turn should make that happen: stay put, free)
            combatant.position, combatant.facing = end, end_facing
            return True
        combatant.movement_used += route.cost
        self.log.append(f"{self._name(character)} moves to {end}.")
        for tile in route.path:
            previous, combatant.position = combatant.position, tile
            self._enter_tile(character, previous)
            if character.health <= 0:
                break
        if combatant.position is not None:
            combatant.facing = end_facing
        if character.health <= 0:
            if advance_on_death and character is self.current.character:
                self.next_turn()
            return False
        return True

    def movement_remaining(self, character: DemonCharacter) -> float:
        """How much further this character could move right now this turn: its speed (traversal
        form included) minus what the tiles it has moved onto this turn cost."""
        return max(0.0, self.speed_of(character) - self._combatant_for(character).movement_used)

    def _enter_tile(
        self, character: DemonCharacter, previous: Position | None, *, by: DemonCharacter | None = None,
    ) -> None:
        """What the ground `character` just stepped (or landed) onto from `previous` does to them, walking
        or pushed (`by` = who pushed them): any Dangerous tile its body newly covers deals damage — once
        a step, however many — unless they're off the ground, flying over it or burrowing under it.
        `previous` None means it all counts as new (a landing). See BATTLE_RULES.md's "Terrain" section."""
        if not self.in_fight(character):
            return  # it died on the way down: it isn't on the map any more
        body = self.body_of(character)
        position = body.anchor
        entered = set(body.tiles) - set(self.body_of(character, anchor=previous).tiles if previous else ())
        if body.altitude > 0 or self.movement_mode(character) != WALK \
                or not any(self.grid.get(*t) == SquareType.DANGEROUS for t in entered):
            return
        was_standing = character.health > 0
        delta, _reflected = self._apply_damage(
            character, 1.0, character.max_health * DANGEROUS_DAMAGE_FRACTION, 100, DANGEROUS_DAMAGE_ELEMENT,
        )
        self.log.append(f"Dangerous ground at {position}: {self._name(character)} {delta:+.0f} HP.")
        if by is not None and by is not character and was_standing and character.health <= 0:
            self._note_kill(by, character)

    @staticmethod
    def _facing_from_delta(start: Position, end: Position) -> str:
        dr, dc = end[0] - start[0], end[1] - start[1]
        if abs(dr) >= abs(dc):
            return "down" if dr > 0 else "up"
        return "right" if dc > 0 else "left"

    def forced_path(self, character: DemonCharacter, mover_facing: str, spec: tuple) -> list[Position]:
        """Where a push of `spec` = (distance, direction) would take `character` (its top-left tile, a
        step at a time), up to distance, stopping early once its whole body wouldn't fit. The
        direction is relative to mover_facing — see BATTLE_RULES.md."""
        distance, direction = spec
        if direction not in ("forward", "back", "left", "right"):
            raise ValueError(f"invalid forced-movement direction: {direction!r}")
        dr, dc = _FACING_VECTORS[_RELATIVE_TURNS[mover_facing][direction]]
        position = self._combatant_for(character).position
        path = []
        while position is not None and len(path) < distance:
            position = (position[0] + dr, position[1] + dc)
            if self._body_refusal(character, position) is not None:
                break
            path.append(position)
        return path

    def _apply_forced_move(
        self, character: DemonCharacter, mover_facing: str, spec: tuple, *, by: DemonCharacter | None = None,
    ) -> None:
        """
        Push `character` along forced_path() — a no-op outside TACTICS. Being pushed onto a
        Dangerous tile hurts like walking onto one; a push doesn't turn the character to face the
        direction they were pushed. `by` = who's doing the pushing.
        """
        if self.battle_type is not BattleType.TACTICS or not self.in_fight(character):
            return  # (one the hit killed or sent off isn't on the map to push)
        combatant = self._combatant_for(character)
        path = self.forced_path(character, mover_facing, spec)
        moved = 0
        for tile in path:
            previous, combatant.position = combatant.position, tile
            moved += 1
            self._enter_tile(character, previous, by=by)
            if character.health <= 0:
                break
        if moved:
            self.log.append(f"{self._name(character)} is forced {moved} tile(s) {spec[1]}.")

    # ── Attacks ───────────────────────────────────────────────────────────────

    def attack_refusal(
        self, user: DemonCharacter, target: DemonCharacter, form: AttackForm, element: str | None = None,
        *, ignore_range: bool = False,
    ) -> str | None:
        """Why attack() would refuse this right now (None = it wouldn't). `ignore_range` asks
        whether it would work from somewhere else on the map."""
        if user is not self.current.character:
            return "not_your_turn"
        if self._blocks(user, "attack"):
            return "prone"
        if form.is_traversal:
            return "traversal_form"  # for getting around the map, not for attacking
        if not self.in_fight(target):
            return "not_in_battle"
        if user.taunted_by is not None and user.taunted_by.health > 0 and target is not user.taunted_by:
            return "taunted"
        if user.attacks_remaining < form.cost:
            return "not_enough_attacks"
        if not ignore_range and not self._in_range_form(user, target, form):
            return "out_of_range"
        if element is not None and form.element is not None:
            return "form_has_element"  # it's already that form's element; nothing to imbue
        if element is not None:
            if self._blocks(user, "imbue"):
                return "forgetful"
            if element not in user.known_elements:
                return "unknown_element"
            if user.action_points < 3:
                return "no_action_points"
        return None

    async def attack(
        self, user: DemonCharacter, target: DemonCharacter, form: AttackForm, *, element: str | None = None
    ) -> HitResult:
        refusal = self.attack_refusal(user, target, form, element)
        if refusal:
            return HitResult(False, reason=refusal)
        if not self._commit_move(user):
            return HitResult(False, reason="fell")  # the ground on the way finished them off

        self.knowledge.saw_form(user, form)
        object.__setattr__(user, "attacks_remaining", user.attacks_remaining - form.cost)
        if element is not None:
            user.action_points -= 3
        element = element or form.element  # a Dragonborn's form is always its own element, for free
        if element is not None:
            self._combatant_for(user).element_used = element
        element = element or "BASIC"

        # The to-hit bonus is the form's alone (not Strength): see BATTLE_RULES.md's "Resolving an attack".
        [d20] = await prompt_roll(20, form.bonus, self._roller(user), bonus_from=form.name)

        had_paralysis = target.has_ailment("PARALYSIS")
        damage_multiplier = form.damage_multiplier
        if self.is_close(user, target):
            damage_multiplier *= form.melee_damage_multiplier
        d100 = await self._roll_d100(user, target, d20, damage_multiplier, form.heal_multiplier)
        mark = len(self.log)
        result = await self._resolve_hit(user, target, damage_multiplier, form.heal_multiplier, d20, d100, element)
        self._log_hit(user, target, form.name, result, at=mark)

        if result.hit and form.is_melee and had_paralysis:
            rule = self._ailment_rule("PARALYSIS")
            if rule.melee_transfer_chance and random.random() < rule.melee_transfer_chance:
                turns = next((t for n, t in target.ailments if n == "PARALYSIS"), None)
                if self._remove_ailment(target, "PARALYSIS"):
                    self._add_ailment(user, "PARALYSIS", turns)
                    self.log.append(f"{self._name(user)} is paralyzed by the contact!")

        self._maybe_end_turn(user)
        return result

    # ── Forms an Action needs or leaves you in (see BATTLE_RULES.md's "Actions") ────

    def current_form_of(self, character: DemonCharacter) -> str | None:
        """The form it's in, by the name an Action's requires_form/end_form uses: an Origin's traversal
        form, a Skinwalker's shapeshift, or a Dragonborn's element form (the element it has used this
        turn, otherwise the one it took on last). None for anyone else, or when it's in none."""
        species = character.species_data
        if species is None:
            return None
        if species.takes_traversal_affinities:
            return character.traversal_form
        if species.collects_shapeshifts:
            return character.shapeshift
        if species.takes_active_element:
            form = self._element_form(character, self._combatant_for(character).element_used or character.active_element)
            return form.name if form else None
        return None

    @staticmethod
    def _element_form(character: DemonCharacter, element: str | None) -> AttackForm | None:
        """A Dragonborn's form of that element."""
        return next((f for f in character.known_forms if element is not None and f.element == element), None)

    def _is_in_form(self, character: DemonCharacter, name: str) -> bool:
        current = self.current_form_of(character)
        species = character.species_data
        if species and species.collects_shapeshifts:  # shapeshifts go by canonical name (aliases, any case)
            return current is not None and current == canonical_shapeshift(name)
        return current == name

    def _end_form_refusal(self, user: DemonCharacter, name: str) -> str | None:
        """Why `user` couldn't end an Action in the form `name`: it doesn't have that form, or (on the
        map) the body wouldn't fit / it would fall with nowhere to land. None if it could."""
        species = user.species_data
        if species and species.takes_traversal_affinities:
            form = next((f for f in user.traversal_forms if f.name == name), None)
            if form is None:
                return "unknown_form"
            if name != user.traversal_form and self._would_fall(user, form.movement) and self._landing_spot(user) is None:
                return "no_room"
            return None
        if species and species.collects_shapeshifts:
            key = canonical_shapeshift(name)
            if key not in user.shapeshift_forms or key not in SHAPESHIFT_POOL:
                return "unknown_form"
            if key == user.shapeshift:
                return None
            if self.battle_type is not BattleType.TACTICS:
                return "needs_water" if self._water_shape(key) else None
            spot = self._room_for(user, key)
            if spot is None:
                return self._no_room_reason(user, key)
            if self._would_fall(user, SHAPESHIFT_POOL[key].movement) \
                    and self._landing_spot(user, near=spot, size=self._size_named(key)) is None:
                return "no_room"
            return None
        if species and species.takes_active_element:
            return None if any(f.name == name and f.element for f in user.known_forms) else "unknown_form"
        return "unknown_form"  # nobody else has a form to be in

    def _apply_end_form(self, user: DemonCharacter, name: str) -> None:
        """Put `user` in the form an Action ends in (checked beforehand by _end_form_refusal; the
        Action's own self_move can still leave a bigger body without room, and then it stays as it is)."""
        species = user.species_data
        if species and species.takes_traversal_affinities:
            if user.traversal_form != name:
                user.set_traversal_form(name)
                self.log.append(f"{self._name(user)} ends in {name}.")
                self._fall_if_grounded(user)
        elif species and species.collects_shapeshifts:
            key = canonical_shapeshift(name)
            if key == user.shapeshift:
                return
            if self.battle_type is BattleType.TACTICS:
                spot = self._room_for(user, key)
                if spot is None:
                    self.log.append(f"{self._name(user)} has no room to turn into {with_article(key)}.")
                    return
                self._combatant_for(user).position = spot
            user.set_shapeshift(key)
            self.log.append(f"{self._name(user)} ends as {with_article(key)}.")
            self._fall_if_grounded(user)
        elif species and species.takes_active_element:
            form = next(f for f in user.known_forms if f.name == name)
            self._combatant_for(user).element_used = form.element
            self.log.append(f"{self._name(user)} ends in {name}.")

    @staticmethod
    def action_elements(action: Action, element: str | None = None, elements: list[str] | None = None) -> list[str] | None:
        """The element of each of the Action's hits: `elements` (one per hit), or `element` for every
        hit, or (given neither) its first available element. None if they don't fit the Action."""
        if elements is not None:
            elements = list(elements)
            if len(elements) != action.hits:
                return None
        else:
            element = element if element is not None else next(iter(action.available_elements), None)
            elements = [element] * action.hits
        if not elements or any(e not in action.available_elements for e in elements):
            return None
        return elements

    def action_cost(self, action: Action, element: str | None = None, elements: list[str] | None = None) -> int:
        """Action points it costs with those elements: its cost, plus 1 for each different element
        past the first."""
        chosen = self.action_elements(action, element, elements)
        return action.cost_with(chosen) if chosen else action.cost

    def action_refusal(
        self, user: DemonCharacter, targets: list[DemonCharacter], action: Action, element: str | None = None,
        *, elements: list[str] | None = None, ignore_range: bool = False, center: Position | None = None,
    ) -> str | None:
        """Why use_action() would refuse this right now (None = it wouldn't). `ignore_range` asks
        whether it would work from somewhere else on the map. An area Action in TACTICS ignores
        `targets` (it catches whoever's in its circle — area_targets) and, around a target spot, needs
        `center`: the tile it's aimed at."""
        if user is not self.current.character:
            return "not_your_turn"
        on_map = bool(action.area) and self.battle_type is BattleType.TACTICS
        if on_map:
            aim = self._area_aim_refusal(user, action, center, ignore_range=ignore_range)
            if aim is not None:
                return aim
            targets = self.area_targets(user, action, center)
        if self._blocks(user, "use_action"):
            return "prone" if user.has_ailment("PRONE") else "forgetful"
        if action.self_move and self._blocks(user, "move"):
            return "locked"
        if action.self_move and self.is_beached(user):
            return "beached"
        taunter = user.taunted_by
        if taunter is not None and taunter.health > 0 and (
                taunter not in targets if action.area else any(t is not taunter for t in targets)):
            return "taunted"  # (an area Action is fine as long as it catches the taunter)
        if action.requires_form is not None and not self._is_in_form(user, action.requires_form):
            return "wrong_form"
        if not action.available_elements:
            return "no_element"  # an old Action from before every Action needed one
        chosen = self.action_elements(action, element, elements)
        if chosen is None:
            return "unavailable_element"
        if user.action_points < action.cost_with(chosen):
            return "no_action_points"
        if user.attacks_remaining < action.attacks:
            return "not_enough_attacks"
        if on_map:
            if not targets:
                return "nobody_caught"
        elif any(not self.in_fight(t) for t in targets):
            return "not_in_battle"
        elif not targets or len(targets) > action.target_limit or (action.area and user in targets):
            return "invalid_target_count"
        elif not action.area and not ignore_range and not self._in_range_action(user, targets, action):
            return "out_of_range"
        if action.end_form is not None:
            return self._end_form_refusal(user, action.end_form)
        return None

    async def use_action(
        self, user: DemonCharacter, targets: list[DemonCharacter], action: Action, *,
        element: str | None = None, elements: list[str] | None = None, center: Position | None = None,
    ) -> MultiHitOutcome:
        """Every target takes each of its hits; hit i has the element elements[i] (or `element` for
        all of them, or the Action's first element). The first element is free, each other different
        one costs 1 more AP. Afterwards the user ends in the Action's end_form, if it has one, and the
        turn is over. An area Action in TACTICS hits everyone in its circle instead of `targets`
        (aimed at `center`, for one around a target spot). See BATTLE_RULES.md's "Actions"."""
        refusal = self.action_refusal(user, targets, action, element, elements=elements, center=center)
        if refusal:
            return MultiHitOutcome(False, reason=refusal)
        if not self._commit_move(user):
            return MultiHitOutcome(False, reason="fell")
        if action.area and self.battle_type is BattleType.TACTICS:
            targets = self.area_targets(user, action, center)
            where = ("around them" if action.area == "user" else "as they rush" if action.area == "path"
                     else f"around row {center[0] + 1}, column {center[1] + 1}")
            self.log.append(f"{self._name(user)} uses {action.name} {where}, catching "
                            f"{', '.join(self._name(t) for t in targets)}.")

        chosen = self.action_elements(action, element, elements)
        self.knowledge.saw_action(user, action, self.round)
        user.action_points -= action.cost_with(chosen)
        object.__setattr__(user, "attacks_remaining", user.attacks_remaining - action.attacks)
        self._combatant_for(user).element_used = chosen[-1]
        user_facing = self._combatant_for(user).facing
        # A rush ("path" area) moves first and then hits everyone it passed; any other self_move comes
        # after the hits. If the rush kills the user (a Dangerous tile), nobody gets hit.
        rush = action.area == "path" and self.battle_type is BattleType.TACTICS
        if rush:
            self._apply_forced_move(user, user_facing, action.self_move)
            if user.health <= 0:
                targets = []

        results: dict[DemonCharacter, list[HitResult]] = {}
        for target in targets:
            target_results: list[HitResult] = []
            for hit_index in range(action.hits):
                # A user that goes down (a Reflect, an explosion) stops; a target that's gone takes no more.
                if not self.is_up(user) or not self.in_fight(target):
                    break
                [d20] = await prompt_roll(20, action.bonus, self._roller(user),  # the Action's bonus alone
                                          bonus_from=action.name)
                d100 = await self._roll_d100(user, target, d20, action.damage_multiplier, action.heal_multiplier)
                mark = len(self.log)
                result = await self._resolve_hit(
                    user, target, action.damage_multiplier, action.heal_multiplier, d20, d100, chosen[hit_index],
                    allow_counter=False,  # only a plain weapon attack can be countered — see BATTLE_RULES.md
                    forced_movement=bool(action.target_move),  # LOCKED's technical trigger — see BATTLE_RULES.md
                    grant_meter=False,  # Actions never grant action meter — see BATTLE_RULES.md
                )
                if result.hit:
                    result.ailment_applied = await self._maybe_apply_ailment(user, action, hit_index, target)
                target_results.append(result)
                self._log_hit(user, target, f"{action.name} (hit {hit_index + 1}/{action.hits})", result, at=mark)
            results[target] = target_results

            if any(r.hit for r in target_results):
                self._cure_on_hit(target, action)
                if action.target_move:
                    self._apply_forced_move(target, user_facing, action.target_move, by=user)

        if action.self_move and not rush:
            self._apply_forced_move(user, user_facing, action.self_move)
        if action.end_form is not None and user.health > 0:
            self._apply_end_form(user, action.end_form)

        if self.current.character is user:  # (a fall that ended it has already moved the turn on)
            self.next_turn()  # using an action always ends the turn
        return MultiHitOutcome(True, results=results)

    def _cure_on_hit(self, target: DemonCharacter, action: Action) -> None:
        """An Action's cure_ailments come off a target it landed at least one hit on — see
        BATTLE_RULES.md's "Actions" section."""
        for name in action.cure_ailments:
            cured = False
            while self._remove_ailment(target, name):
                cured = True
            if cured:
                self.knowledge.saw_cure(target, name, self.round)
                self.log.append(f"{self._name(target)} is cured of {name}.")

    async def _roll_d100(self, user: DemonCharacter, target: DemonCharacter | None = None, d20: int = 0,
                         damage_mult: float = 1.0, heal_mult: float = 1.0) -> int:
        """A hit's d100: the percentage of the hit's power it does (under 50 gets +50, unless the user
        has WEAK_RANGE). With the target and the hit's d20, the roll prompt also shows what that comes
        to: the percentage, doubled for a critical, times the hit's multiplier — see _resolve_hit."""
        def counts_as(d100: int) -> int:
            return d100 + 50 if d100 < 50 and not user.has_ailment("WEAK_RANGE") else d100

        note = None
        if target is not None:
            friendly = self._is_friendly(user, target)
            multiplier, stat = (heal_mult, "Support") if friendly else (damage_mult, "Strength")
            heals = multiplier >= 0 if friendly else multiplier < 0
            critical = d20 == 50 or self._always_crit(target)

            def note(d100: int) -> str:
                percent = counts_as(d100)
                text = f"Counts as {percent}%" + (" (under 50 gets +50)" if percent != d100 else "")
                if critical:
                    percent *= 2
                    text += f", doubled by the critical to {percent}%"
                if abs(multiplier) != 1:
                    text += f"; × {abs(multiplier):g} = {percent * abs(multiplier):g}%"
                return text + f" of {stat} as {'healing' if heals else 'damage'}, if it lands"

        [d100] = await prompt_roll(100, 0, self._roller(user), result_note=note)
        return counts_as(d100)

    async def _resolve_hit(
        self, user: DemonCharacter, target: DemonCharacter,
        damage_mult: float, heal_mult: float, d20: int, d100: int, element: str,
        *, allow_counter: bool = True, forced_movement: bool = False, grant_meter: bool = True,
    ) -> HitResult:
        # A teammate gets the support (heal_mult × Support), anyone else the damage (damage_mult ×
        # Strength) — and a negative multiplier turns it around: negative support hurts the teammate
        # (as damage, through affinities and Defense), negative damage heals the enemy (as a heal).
        # See BATTLE_RULES.md's "Negative multipliers".
        friendly = self._is_friendly(user, target)
        multiplier, stat = (heal_mult, "support") if friendly else (damage_mult, "strength")
        heals = multiplier >= 0 if friendly else multiplier < 0

        critical = d20 == 50 or self._always_crit(target)  # GROWING_WEAKNESS — see BATTLE_RULES.md
        natural_one = d20 == -20  # guaranteed miss, overriding evasion entirely — see BATTLE_RULES.md
        effective_evasion = 0 if target.guarding else target.evasion_class
        unmissable = self._unmissable(target)  # PARALYSIS — see BATTLE_RULES.md
        # A heal never misses (not even on a natural 1): the d20 only decides whether it's a critical.
        hit = heals or (not natural_one and (critical or unmissable or d20 > effective_evasion))
        if not heals:
            self.knowledge.saw_roll(target)

        if not hit:
            self._note_event(target, "miss")
            self._note_evasion(target, user, d20)
            counter = None
            if allow_counter and self.is_up(target):  # someone knocked out can't hit back
                # A natural 1 still gives the target a counter chance -- with advantage
                # on their counter roll. See BATTLE_RULES.md.
                counter = await self._attempt_counter(target, user, d100, advantage=1 if natural_one else 0)
            return HitResult(True, hit=False, element=element, counter=counter)

        used_d100 = d100 * 2 if critical else d100

        technical_ailment = None
        if not friendly and not heals:
            technical_ailment = self._check_technical(target, element, d20, forced_movement=forced_movement)

        if grant_meter:
            self._gain_meter_and_exp(user, used_d100, technical=technical_ailment is not None)

        if heals:
            delta = self._apply_heal(user, target, abs(multiplier) * self._heal_amplify(target), used_d100, stat)
            if friendly:
                self.knowledge.saw_heal(user, target, self.round)
            reflected = 0.0
        else:
            was_standing = target.health > 0
            delta, reflected = self._apply_damage(
                target, abs(multiplier) * self._damage_amplify(user), user.battle_stat(stat), used_d100, element,
                technical=technical_ailment is not None, reflect_to=user,
            )
            if not friendly:
                self.knowledge.saw_damage(user, target, self._side(user), self.round)
            if was_standing and target.health <= 0:
                self._note_kill(user, target)
            if technical_ailment:
                self._remove_ailment(target, technical_ailment)
            self._maybe_wake(target)

        return HitResult(
            True, hit=True, critical=critical, technical=technical_ailment is not None,
            technical_ailment=technical_ailment, health_delta=delta, reflected_delta=reflected, element=element,
        )

    def _note_evasion(self, evader: DemonCharacter, attacker: DemonCharacter, d20: int) -> None:
        """A real dodge: an attack (or counter) on `evader` whose to-hit result was over
        EVASION_ROLL_OVER and still missed earns it EVASION_SPEED_EXP speed exp. A natural 1 (-20) never
        counts, and nor does a missed heal on a teammate. See BATTLE_RULES.md's "Characters" section."""
        if d20 > EVASION_ROLL_OVER and not self._is_friendly(attacker, evader):
            evader.increase_stat("speed", EVASION_SPEED_EXP)

    async def _attempt_counter(
        self, defender: DemonCharacter, attacker: DemonCharacter, reused_d100: int, *, advantage: int = 0
    ) -> HitResult | None:
        if defender.health <= 0:
            return None
        [d20] = await prompt_roll(20, 0, defender, advantage=advantage, bonus_from="counter")  # no form, no bonus
        critical = d20 == 50 or self._always_crit(attacker)
        natural_one = d20 == -20
        effective_evasion = 0 if attacker.guarding else attacker.evasion_class
        unmissable = self._unmissable(attacker)
        hit = not natural_one and (critical or unmissable or d20 > effective_evasion)
        if not hit:
            self._note_event(attacker, "miss")
            self._note_evasion(attacker, defender, d20)
            return HitResult(True, hit=False, element="BASIC")

        used_d100 = reused_d100 * 2 if critical else reused_d100

        friendly = self._is_friendly(attacker, defender)
        technical_ailment = None
        if not friendly:
            technical_ailment = self._check_technical(attacker, "BASIC", d20)

        self._gain_meter_and_exp(defender, used_d100, technical=technical_ailment is not None)

        if friendly:
            delta = self._apply_heal(defender, attacker, 1.0 * self._heal_amplify(attacker), used_d100)
            self.knowledge.saw_heal(defender, attacker, self.round)
            reflected = 0.0
        else:
            was_standing = attacker.health > 0
            delta, reflected = self._apply_damage(
                attacker, 1.0 * self._damage_amplify(defender), defender.battle_stat("strength"), used_d100, "BASIC",
                technical=technical_ailment is not None, reflect_to=defender,
            )
            self.knowledge.saw_damage(defender, attacker, self._side(defender), self.round)
            if was_standing and attacker.health <= 0:
                self._note_kill(defender, attacker)
            if technical_ailment:
                self._remove_ailment(attacker, technical_ailment)
            self._maybe_wake(attacker)

        return HitResult(
            True, hit=True, critical=critical, technical=technical_ailment is not None,
            technical_ailment=technical_ailment, health_delta=delta, reflected_delta=reflected, element="BASIC",
        )

    def _apply_damage(self, target: DemonCharacter, *args, **kwargs) -> tuple[float, float]:
        """_apply_damage_now, with what it does to health labelled with its element on the screen."""
        element = args[3] if len(args) > 3 else kwargs.get("element")
        was, self._event_label = self._event_label, element
        try:
            return self._apply_damage_now(target, *args, **kwargs)
        finally:
            self._event_label = was

    def _apply_damage_now(
        self, target: DemonCharacter, multiplier: float, strength: float, used_d100: int, element: str,
        *, technical: bool = False, reflect_to: DemonCharacter | None = None, ignore_defense: bool = False,
    ) -> tuple[float, float]:
        """Returns (target's own health delta, the REFLECT-redirected attacker's health
        delta — 0.0 unless target has REFLECT for this element and reflect_to is given).
        `ignore_defense`: Defense isn't subtracted (damage over time — see BATTLE_RULES.md's "Defense")."""
        raw = multiplier * (strength * (used_d100 / 100.0))
        if technical:
            raw *= 1.5  # see BATTLE_RULES.md's "Technical moves" section
        affinity = target.affinity_to(element)  # a Dragonborn's follows the element it's using
        if element == "BASIC" and affinity == "weak":
            affinity = "normal"  # BASIC can have any other affinity, but is never a weakness
        object.__setattr__(target, "discovered_elements", target.discovered_elements | {element})
        self.knowledge.saw_element(target, element, by=reflect_to)

        if target.guarding and affinity in ("normal", "weak"):
            # Guarding treats every element as at least a resist -- including your own
            # weakness -- but doesn't downgrade an immunity or absorb, since those are
            # already better than a guard gives you. See BATTLE_RULES.md.
            affinity = "resist"
        if affinity == "reflect" and reflect_to is None:
            # No attacker to reflect onto (an overtime tick, say) -- see BATTLE_RULES.md.
            affinity = "immune"

        if affinity == "weak":
            raw *= 2
        elif affinity == "resist":
            raw *= 0.5
        elif affinity == "immune":
            raw = 0.0
        elif affinity == "absorb":
            return self._change_health(target, int(raw * 0.5)), 0.0  # health caps itself at max_health
        elif affinity == "reflect":
            damage = self._after_defense(reflect_to, raw)
            self._change_health(reflect_to, -damage, d100=used_d100)
            return 0.0, -damage

        damage = max(0, int(raw)) if ignore_defense else self._after_defense(target, raw)
        return self._change_health(target, -damage, d100=used_d100), 0.0

    @staticmethod
    def _after_defense(victim: DemonCharacter, raw: float) -> int:
        """The damage `victim` actually takes from `raw` (already through affinities, criticals,
        technical and so on). See BATTLE_RULES.md's "Defense" section."""
        return Battle.defended_damage(raw, victim.battle_stat("defense"))

    @staticmethod
    def defended_damage(raw: float, defense: int) -> int:
        """Whole points of `raw` damage minus `defense`, but never under MIN_DAMAGE_FRACTION of `raw`
        (rounded up) — so Defense never shrugs a hit off entirely. 0 when `raw` is 0 or less."""
        if raw <= 0:
            return 0
        return max(int(raw) - defense, math.ceil(raw * MIN_DAMAGE_FRACTION))

    def _note_kill(self, killer: DemonCharacter, victim: DemonCharacter) -> None:
        """A Skinwalker that kills something can take its shape: it gains the victim's species'
        shapeshift form, if that species has one (core.shapeshifts.SHAPESHIFT_POOL) and the Skinwalker
        doesn't already have a form of it — one form per species, the first stays. Nothing
        happens for anyone else."""
        species = killer.species_data
        if not (species and species.collects_shapeshifts):
            return
        key = canonical_shapeshift(victim.species)
        if key is None:
            return
        if killer.learn_shapeshift(key):
            self.log.append(f"{self._name(killer)} can now shapeshift into {with_article(key)}!")
        else:
            self.log.append(f"{self._name(killer)} already has {with_article(key)} form — the first one stays.")

    def _apply_heal(self, user: DemonCharacter, target: DemonCharacter, multiplier: float, used_d100: int,
                    stat: str = "support") -> float:
        """Heal `target` by multiplier × the user's `stat` (Support, or Strength for a negative-damage
        hit) × d100/100. No Defense or affinities: it's a heal."""
        raw = multiplier * (user.battle_stat(stat) * (used_d100 / 100.0))
        return self._change_health(target, int(raw))  # health caps itself at max_health

    def _gain_turn_end_ap(self, character: DemonCharacter) -> None:
        """Every turn a character takes ends with it gaining half its technique (rounded down) in
        action points — a turn skipped for a stun, or for being down, gives none."""
        if not self.is_up(character):
            return
        gain = int(character.technique * TURN_END_AP_FRACTION)
        if gain > 0:
            character.action_points += gain
            self.log.append(f"{self._name(character)} gains {gain} action point{'s' if gain != 1 else ''}.")

    def _gain_action_meter(self, character: DemonCharacter, gain: float) -> None:
        character.action_meter += gain
        while character.action_meter >= 100:
            character.action_meter -= 100
            character.action_points += 1

    def _gain_meter_and_exp(self, character: DemonCharacter, used_d100: int, *, technical: bool) -> None:
        """Only ever called for a plain attack or a counter — Actions never grant action
        meter at all. A technical hit doubles the meter gained and grants a point of
        technique exp. See BATTLE_RULES.md."""
        gain = ACTION_METER_MULTIPLIER * (character.technique * used_d100) / 100.0
        if technical:
            gain *= 2
        self._gain_action_meter(character, gain)
        if technical:
            character.increase_stat("technique", 1)

    async def _maybe_apply_ailment(self, user: DemonCharacter, action: Action, hit_index: int,
                                   target: DemonCharacter) -> str | None:
        """After a hit lands: if any of the Action's ailments can come from this hit, the user rolls
        its own d100 for them (not the hit's d100, which is never under 50 — see _roll_d100 — and
        not doubled by a crit), and the first one whose chance it's at or under applies. A TAUNTED
        never lands on the user's own side (an area Action catches teammates too): it would force
        them to attack the user. See BATTLE_RULES.md's "Actions"."""
        friendly = self._is_friendly(user, target)
        entries = [(ailment, chance) for ailment, chance, hits in action.inflict_ailments
                   if (hits == "ALL" or hit_index in hits) and not (ailment == "TAUNTED" and friendly)]
        if not entries:
            return None
        def note(roll: int) -> str:
            landed = next((ailment for ailment, chance in entries if roll <= chance), None)
            chances = ", ".join(f"{ailment} at {chance} or under" for ailment, chance in entries)
            return f"{landed} lands" if landed else f"No ailment ({chances})"

        [roll] = await prompt_roll(100, 0, self._roller(user), bonus_from="ailment", result_note=note)
        for ailment, chance in entries:
            if roll <= chance:
                # An Action's ailments wear off on their own (an Item's carry their own duration).
                self._add_ailment(target, ailment, ACTION_AILMENT_TURNS, source=user)
                self.knowledge.saw_inflict(user, target, ailment, self.round)
                return ailment
        return None

    # ── Items ─────────────────────────────────────────────────────────────────

    def item_refusal(self, user: DemonCharacter, target: DemonCharacter) -> str | None:
        """Why use_item() would refuse this right now (None = it wouldn't)."""
        if user is not self.current.character:
            return "not_your_turn"
        if self._blocks(user, "use_item"):
            return "enraged"
        if self._combatant_for(user).used_item_this_turn:
            return "already_used_item"
        if not self.in_fight(target):
            return "not_in_battle"
        if user.attacks_remaining < 1:
            return "not_enough_attacks"
        if not self._in_melee_range(user, target):
            return "out_of_range"
        return None

    def use_item(self, user: DemonCharacter, target: DemonCharacter, item: Item) -> ActionOutcome:
        refusal = self.item_refusal(user, target)
        if refusal:
            return ActionOutcome(False, reason=refusal)

        combatant = self._combatant_for(user)
        combatant.used_item_this_turn = True
        object.__setattr__(user, "attacks_remaining", user.attacks_remaining - 1)

        for name in item.cures:
            self._remove_ailment(target, name)
        for name, turns in item.inflicts:
            self._add_ailment(target, name, turns, source=user)
        object.__setattr__(target, "stat_modifiers", [*target.stat_modifiers, *item.stat_modifiers])

        user.locker = [i for i in user.locker if i is not item]  # consumed — a real, saved change

        self.log.append(f"{self._name(user)} uses {item.name} on {self._name(target)}.")
        self._maybe_end_turn(user)
        return ActionOutcome(True)

    # ── Guard ─────────────────────────────────────────────────────────────────

    def guard_refusal(self, character: DemonCharacter) -> str | None:
        """Why guard() would refuse this right now (None = it wouldn't)."""
        if character is not self.current.character:
            return "not_your_turn"
        if self._blocks(character, "guard"):
            return "prone" if character.has_ailment("PRONE") else "enraged"
        if character.attacks_remaining < character.attack_limit or self._combatant_for(character).used_item_this_turn:
            return "already_acted"
        if self._combatant_for(character).sprinting:
            return "sprinting"  # sprinting and guarding don't go together
        return None

    def guard(self, character: DemonCharacter) -> ActionOutcome:
        refusal = self.guard_refusal(character)
        if refusal:
            return ActionOutcome(False, reason=refusal)

        object.__setattr__(character, "guarding", True)
        self.knowledge.saw_guard(character, self.round)
        self.log.append(f"{self._name(character)} guards.")
        self.next_turn()
        return ActionOutcome(True)

    # ── AI (CPU-controlled combatants) ───────────────────────────────────────────

    async def take_ai_turn(self, on_step=None) -> None:
        """
        Play the current turn automatically if the CPU is the one playing it (a no-op otherwise, or
        once the battle is over) — the decisions are core/cpu/decide.py's, at the level in
        BATTLE_RULES.md's "AI (CPU-controlled combatants)" section. An AI turn can end on another
        AI-controlled combatant, so callers should call this in a loop, not just once.

        `on_step`, an optional coroutine function, is awaited after every single thing the CPU does
        (a move, an attack, an action...), which is how the UI paces and redraws a turn; it may
        raise to stop there, and calling this again carries on with the same turn.
        """
        if self.current_is_ai:
            await play_turn(self, on_step)

    # ── Elements (for UI) ─────────────────────────────────────────────────────

    def element_report(self, target: DemonCharacter) -> dict[str, str]:
        """element -> affinity for a discovered element, or '?' for one the target
        hasn't been hit with yet this battle. BASIC can have any affinity like any other
        element, except weak is downgraded to normal — it's never a weakness."""
        report = {}
        for element in ALL_ELEMENTS:
            if element not in target.discovered_elements:
                report[element] = "?"
                continue
            affinity = target.affinity_to(element)
            if element == "BASIC" and affinity == "weak":
                affinity = "normal"
            report[element] = affinity
        return report

    # ── Knocked out, death and explosions (see BATTLE_RULES.md's "Falling") ────────

    def is_up(self, character: DemonCharacter) -> bool:
        """Still standing: above 0 health and in the battle."""
        return self._combatant_for(character).standing == "up"

    def is_knocked_out(self, character: DemonCharacter) -> bool:
        """A party member at 0 health: on the map, can be targeted, healed back up or finished off."""
        return self._combatant_for(character).standing == "knocked_out"

    def in_fight(self, character: DemonCharacter) -> bool:
        """Can be targeted (and takes up space): up, or knocked out. Not once it's left or died."""
        return self._combatant_for(character).standing in ("up", "knocked_out")

    def standing_of(self, character: DemonCharacter) -> str:
        """"up", "knocked_out", "out" (left until the battle's over) or "dead"."""
        return self._combatant_for(character).standing

    def death_gauge_of(self, character: DemonCharacter) -> float | None:
        """A party member's death gauge, once it's been knocked out this battle (None before)."""
        return self._combatant_for(character).death_gauge

    def _change_health(self, character: DemonCharacter, delta: float, *, d100: int = 100) -> float:
        """_change_health_now, noting what it did for the screen (self.events): the health (or, for
        someone knocked out, the death gauge) it took or gave, labelled with the element doing it."""
        combatant = self._combatant_for(character)
        health, gauge = character.health, combatant.death_gauge
        result = self._change_health_now(character, delta, d100=d100)
        change = (character.health - health) + ((combatant.death_gauge or 0) - (gauge or 0) if gauge is not None else 0)
        if delta and (change or delta < 0):
            self._note_event(character, "heal" if change > 0 else "damage", amount=change, label=self._event_label)
        return result

    def _change_health_now(self, character: DemonCharacter, delta: float, *, d100: int = 100) -> float:
        """The one way a hit, a heal or anything else changes health in battle; returns what it did.
        Up: health changes, and dropping to 0 is a fall (_fall). Knocked out: any healing gets it
        back up from 0, and damage comes off its death gauge instead, which never refills this battle;
        when that runs out, it dies. Left or dead: nothing. `d100`: the d100 of the hit doing it (100
        for anything without one), which sizes an explosion."""
        combatant = self._combatant_for(character)
        if combatant.standing in ("out", "dead"):
            return 0.0
        if combatant.standing == "knocked_out":
            if delta > 0:
                character.health += delta  # (it was 0)
                if character.health > 0:
                    combatant.standing = "up"
                    self.log.append(f"{self._name(character)} gets back up with {character.health:.0f} HP.")
                return character.health
            if delta < 0:
                combatant.death_gauge = max(0.0, combatant.death_gauge + delta)
                self.log.append(f"{self._name(character)}'s death gauge: {combatant.death_gauge:.0f} left.")
                if combatant.death_gauge <= 0:
                    self._die(character, d100)
            return delta
        before = character.health
        character.health += delta  # health clamps itself to 0..max
        if before > 0 and character.health <= 0:
            self._fall(character, d100)
        return character.health - before

    def _fall(self, character: DemonCharacter, d100: int, *, explode: bool = True) -> None:
        """Down to 0 health. A party member is knocked out (its death gauge starts at half its max
        health, the first time this battle) — or, in a battle where the fallen leave, leaves until it's
        over. An enemy explodes (dies), or leaves if its `on_defeat` is "knock_out". `explode` False:
        it was already down when the battle started, so nothing goes off."""
        combatant = self._combatant_for(character)
        object.__setattr__(character, "guarding", False)
        if character.ally:
            if self.fallen_leave:
                self._leave(character, "is out of the fight until the battle's over")
                return
            combatant.standing = "knocked_out"
            if combatant.death_gauge is None:
                combatant.death_gauge = character.max_health / 2
            self.log.append(f"{self._name(character)} is knocked out! "
                            f"(death gauge {combatant.death_gauge:.0f}/{character.max_health / 2:.0f})")
        elif getattr(character, "on_defeat", "explode") == "knock_out" or not explode:
            self._leave(character, "is knocked out and leaves the battle")
        else:
            self._die(character, d100)

    def _leave(self, character: DemonCharacter, why: str) -> None:
        combatant = self._combatant_for(character)
        combatant.standing = "out"
        combatant.position = None  # it doesn't take up space any more
        self.log.append(f"{self._name(character)} {why}.")

    def _die(self, character: DemonCharacter, d100: int) -> None:
        """Dead: gone from the map, and it explodes (see _explode). A party member stays dead after a
        real battle (aftermath)."""
        combatant = self._combatant_for(character)
        body = self.body_of(character)
        combatant.standing = "dead"
        combatant.position = None
        self.log.append(f"{self._name(character)} dies!")
        self._explode(character, body, d100)

    @staticmethod
    def blast_radius(size: tuple) -> float:
        """The radius of a sphere twice the volume of an x×y×z body (meters)."""
        x, y, z = size
        return (3 * 2 * x * y * z / (4 * math.pi)) ** (1 / 3)

    def blast_targets(self, character: DemonCharacter, body: Body | None) -> list[DemonCharacter]:
        """Who an explosion of `character` catches: on the map, everyone still in the fight with any
        part of their body inside a sphere twice its body's volume, centred on its body; with no map,
        everyone still in the fight (every attack is in range in Strategy)."""
        others = [c.character for c in self.combatants if c.character is not character and self.in_fight(c.character)]
        if body is None:
            return others
        radius = self.blast_radius((body.rows, body.cols, body.height))
        centre = (body.row + body.rows / 2, body.col + body.cols / 2, body.altitude + body.height / 2)
        caught = []
        for other in others:
            box = self.body_of(other)
            if box is None:
                continue
            spans = ((box.row, box.row + box.rows), (box.col, box.col + box.cols),
                     (box.altitude, box.altitude + box.height))
            distance = math.sqrt(sum(max(low - point, 0.0, point - high) ** 2
                                     for point, (low, high) in zip(centre, spans)))
            if distance <= radius:
                caught.append(other)
        return caught

    def _explode(self, character: DemonCharacter, body: Body | None, d100: int) -> None:
        """Half its max health × the d100 of the hit that finished it (as a percentage): its own side
        takes that much BASIC damage (through affinities and Defense), the other side is healed that
        much, everyone in the blast at once. It can finish its teammates, who explode in turn."""
        amount = character.max_health / 2 * d100 / 100
        caught = self.blast_targets(character, body)
        if not caught:
            self.log.append(f"{self._name(character)} explodes, catching nobody.")
            return
        self.log.append(f"{self._name(character)} explodes ({amount:.0f}), catching "
                        f"{', '.join(self._name(c) for c in caught)}.")
        for other in caught:
            if other.ally is character.ally:
                self._apply_damage(other, 1.0, amount, 100, "BASIC")
            else:
                self._change_health(other, int(amount))

    def aftermath(self) -> None:
        """Once a REAL battle (never a test one) is over: a party member who died stays dead (saved),
        and in a battle where the fallen leave, those who left are back at full health. A knocked-out
        one stays at 0 health. Death gauges are per battle, so they're gone with it."""
        for combatant in self.combatants:
            character = combatant.character
            if not character.ally:
                continue
            if combatant.standing == "dead":
                character.dead = True
            elif combatant.standing == "out":
                character.health = character.max_health

    # ── State ─────────────────────────────────────────────────────────────────

    def is_over(self) -> bool:
        return not self._side_alive(True) or not self._side_alive(False)

    def winner(self) -> str | None:
        """"allies", "enemies", or None while the battle is still going."""
        if not self.is_over():
            return None
        return "allies" if self._side_alive(True) else "enemies"

    def _side_alive(self, ally: bool) -> bool:
        return any(c.character.health > 0 for c in self.combatants if c.character.ally is ally)

    def _combatant_for(self, character: DemonCharacter) -> Combatant:
        for combatant in self.combatants:
            if combatant.character is character:
                return combatant
        raise ValueError("character is not part of this battle")

    def _log_hit(
        self, user: DemonCharacter, target: DemonCharacter, label: str, result: HitResult, *, at: int | None = None,
    ) -> None:
        """Log a hit. `at`: where the log was before it was resolved, so the hit comes before what it
        caused (a knock-out, a death, explosions), which were logged while resolving it."""
        lines = []
        if not result.hit:
            note = " — countered!" if result.counter and result.counter.hit else ""
            lines.append(f"{self._name(user)}'s {label} misses {self._name(target)}{note}.")
            if result.counter and result.counter.hit:
                lines.append(f"{self._name(target)} counters for {result.counter.health_delta:+.1f} HP.")
        else:
            crit = " (critical!)" if result.critical else ""
            technical = f" (technical! cures {result.technical_ailment})" if result.technical else ""
            ailment = f" — inflicts {result.ailment_applied}" if result.ailment_applied else ""
            lines.append(
                f"{self._name(user)}'s {label} hits {self._name(target)} "
                f"({result.health_delta:+.1f} HP, {result.element}){crit}{technical}{ailment}."
            )
            if result.reflected_delta:
                lines.append(
                    f"{self._name(target)}'s REFLECT sends it back — {self._name(user)} takes "
                    f"{result.reflected_delta:+.1f} HP."
                )
        position = len(self.log) if at is None else at
        self.log[position:position] = lines

    @staticmethod
    def _name(character: DemonCharacter) -> str:
        keys = list(character.names.keys())
        return character.names.get("English", character.names[keys[0]] if keys else "—")
