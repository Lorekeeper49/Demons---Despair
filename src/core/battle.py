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

import random
from dataclasses import dataclass, field
from enum import Enum, auto

from core.ailments import AILMENT_RULES, AilmentRule
from core.constants import ALL_ELEMENTS
from core.grid import Grid, SquareType
from core.models import Action, AttackForm, DemonCharacter, Item, prompt_roll
from core.species import canonical_shapeshift

_NO_RULE = AilmentRule()

Position = tuple[int, int]


def _chebyshev(a: Position, b: Position) -> int:
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]))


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
    turn_start_position: Position | None = None
    initiative: int = 0
    used_item_this_turn: bool = False
    switched_form_this_turn: bool = False  # Origins: one traversal-form switch per turn
    facing: str = "down"  # one of _FACING_VECTORS' keys — TACTICS only, meaningless in STRATEGY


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
    def __init__(
        self,
        battle_type: BattleType,
        allies: list[DemonCharacter],
        enemies: list[DemonCharacter],
        *,
        grid: Grid | None = None,
    ) -> None:
        if battle_type is BattleType.TACTICS and grid is None:
            raise ValueError("TACTICS battles require a grid")
        if not allies or not enemies:
            raise ValueError("a battle needs at least one combatant on each side")

        self.battle_type = battle_type
        self.grid = grid if battle_type is BattleType.TACTICS else None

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
            object.__setattr__(character, "controlled_by", None)

        self.combatants: list[Combatant] = [Combatant(c) for c in (*allies, *enemies)]
        self.turn_order: list[Combatant] = []  # sorted by initiative once start() rolls it
        self.turn_index: int = 0
        self.round: int = 0
        self.log: list[str] = []
        self._started = False

    # ── Setup (before start()) ───────────────────────────────────────────────────

    def place(self, character: DemonCharacter, position: Position, *, facing: str = "down") -> None:
        """Put a combatant on the grid, optionally facing a starting direction. TACTICS only, call before start()."""
        if self.battle_type is not BattleType.TACTICS:
            raise ValueError("place() only applies to TACTICS battles")
        r, c = position
        if not (0 <= r < self.grid.rows and 0 <= c < self.grid.cols):
            raise ValueError(f"{position} is outside the grid")
        if self.grid.get(r, c) == SquareType.EMPTY:
            raise ValueError(f"{position} is not a valid tile")
        if any(combatant.position == position for combatant in self.combatants):
            raise ValueError(f"{position} is already occupied")
        if facing not in _FACING_VECTORS:
            raise ValueError(f"invalid facing: {facing!r}")
        combatant = self._combatant_for(character)
        combatant.position = position
        combatant.facing = facing

    async def start(self) -> None:
        """Roll initiative (via prompt_roll — see BATTLE_RULES.md) and begin round 1."""
        if self.battle_type is BattleType.TACTICS:
            unplaced = [c.character for c in self.combatants if c.position is None]
            if unplaced:
                raise ValueError(f"not all combatants are placed on the grid: {[self._name(c) for c in unplaced]}")

        for combatant in self.combatants:
            [combatant.initiative] = await prompt_roll(20, combatant.character.initiative_bonus, combatant.character)
        self.turn_order = await self._resolve_initiative_order()
        self.turn_index = 0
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
        """Whether the combatant whose turn it is right now is CPU-controlled —
        lets callers (the UI) know to call take_ai_turn() instead of waiting on input. A CPU
        combatant a Puppeteer has taken over is not: a person plays that turn."""
        return (self._started and not self.is_over() and self.current.character.is_cpu
                and self.controller_of(self.current.character) is None)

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
        self._apply_overtime(self.current.character)
        self._apply_anyone_overtime()
        self._release_control(self.current.character)  # a taken-over turn is over once it ends

        start_index = self.turn_index
        while True:
            self.turn_index = (self.turn_index + 1) % len(self.turn_order)
            if self.turn_index == 0:
                self.round += 1
            combatant = self.turn_order[self.turn_index]
            character = combatant.character
            if character.health <= 0:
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
        combatant.turn_start_position = combatant.position
        combatant.used_item_this_turn = False
        combatant.switched_form_this_turn = False
        self._tick_durations(character)

    def _tick_durations(self, character: DemonCharacter) -> None:
        """
        Ailments and stat modifiers count down at the start of their owner's own turn.
        An ailment with turns=None (action-inflicted — see BATTLE_RULES.md) never ticks
        down; it lasts until something cures it.
        """
        remaining = []
        for name, turns in character.ailments:
            if turns is None:
                remaining.append((name, turns))
                continue
            turns -= 1
            if turns > 0:
                remaining.append((name, turns))
            else:
                self._on_ailment_removed(character, name)
        object.__setattr__(character, "ailments", remaining)
        object.__setattr__(
            character, "stat_modifiers",
            [(stat, amount, turns - 1) for stat, amount, turns in character.stat_modifiers if turns - 1 > 0],
        )

    def _maybe_end_turn(self, user: DemonCharacter) -> None:
        if user.attacks_remaining <= 0:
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
        if user is not self.current.character:
            return ControlOutcome(False, reason="not_your_turn")
        species = user.species_data
        if not (species and species.can_puppeteer):
            return ControlOutcome(False, reason="not_a_puppeteer")
        if self._blocks(user, "use_action"):  # it's a full action, like any Action
            return ControlOutcome(False, reason="prone" if user.has_ailment("PRONE") else "forgetful")
        if target is user or target.health <= 0:
            return ControlOutcome(False, reason="invalid_target")
        if self._is_friendly(user, target):
            return ControlOutcome(False, reason="not_an_opponent")
        if target.control_cost is None:
            return ControlOutcome(False, reason="uncontrollable")
        if target.controlled_by is not None:
            return ControlOutcome(False, reason="already_controlled")
        if user.action_points < target.control_cost:
            return ControlOutcome(False, reason="no_action_points")
        if user.attacks_remaining < 1:
            return ControlOutcome(False, reason="not_enough_attacks")

        # The attempt is made: the full action is spent whether or not the roll succeeds.
        user.action_points -= target.control_cost
        object.__setattr__(user, "attacks_remaining", user.attacks_remaining - 1)

        difficulty = target.puppet_difficulty
        bonus = user.get_stat_bonus("charisma")
        [roll] = await prompt_roll(20, bonus, user)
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

    # ── Origin traversal forms (see BATTLE_RULES.md's "Species" section) ───────────

    def can_switch_traversal_form(self, user: DemonCharacter) -> bool:
        """Whether it's `user`'s turn, they have a traversal form to switch to, and they haven't
        switched yet this turn."""
        return (self._started and user is self.current.character and bool(user.traversal_forms)
                and not self._combatant_for(user).switched_form_this_turn)

    def switch_traversal_form(self, user: DemonCharacter, name: str | None) -> ActionOutcome:
        """Change which traversal form `user` is in (None = none of them) — once per turn, and it
        costs nothing: no attack, no action points, and it doesn't end the turn. What a traversal
        form actually does isn't modeled in battle yet; this only tracks which one is active."""
        if user is not self.current.character:
            return ActionOutcome(False, reason="not_your_turn")
        combatant = self._combatant_for(user)
        if combatant.switched_form_this_turn:
            return ActionOutcome(False, reason="already_switched")
        if name is not None and not any(f.name == name for f in user.traversal_forms):
            return ActionOutcome(False, reason="unknown_form")
        if name == user.traversal_form:
            return ActionOutcome(False, reason="already_in_that_form")
        user.set_traversal_form(name)
        combatant.switched_form_this_turn = True
        self.log.append(
            f"{self._name(user)} switches to {name}." if name else f"{self._name(user)} leaves their traversal form."
        )
        return ActionOutcome(True)

    # ── Ailments (see BATTLE_RULES.md's "Ailments" and "Technical moves" sections) ──

    @staticmethod
    def _ailment_rule(name: str) -> AilmentRule:
        return AILMENT_RULES.get(name, _NO_RULE)

    def _add_ailment(self, character: DemonCharacter, name: str, turns: int | None, *, source: DemonCharacter | None = None) -> None:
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
            character.health += healed
            if healed:
                self.log.append(f"{self._name(character)} recovers {healed} HP from {name}.")
        elif rule.overtime_kind == "damage":
            delta, _reflected = self._apply_damage(character, 1.0, amount, 100, rule.overtime_element)
            self.log.append(f"{self._name(character)} takes {-delta:.0f} {rule.overtime_element} damage from {name}.")

    # ── Targeting & movement ─────────────────────────────────────────────────────

    def position_of(self, character: DemonCharacter) -> Position | None:
        return self._combatant_for(character).position

    def distance(self, a: DemonCharacter, b: DemonCharacter) -> int | None:
        """Chebyshev grid distance. None if either combatant has no position (STRATEGY)."""
        pa, pb = self.position_of(a), self.position_of(b)
        if pa is None or pb is None:
            return None
        return _chebyshev(pa, pb)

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

    def _in_melee_range(self, user: DemonCharacter, target: DemonCharacter) -> bool:
        if self.battle_type is BattleType.STRATEGY or target is user:
            return True
        dist = self.distance(user, target)
        return dist is not None and dist <= 1

    def move(self, character: DemonCharacter, position: Position) -> ActionOutcome:
        if self.battle_type is not BattleType.TACTICS:
            return ActionOutcome(False, reason="not_a_tactics_battle")
        if character is not self.current.character:
            return ActionOutcome(False, reason="not_your_turn")
        if self._blocks(character, "move"):
            return ActionOutcome(False, reason="locked")
        r, c = position
        if not (0 <= r < self.grid.rows and 0 <= c < self.grid.cols):
            return ActionOutcome(False, reason="out_of_bounds")
        if self.grid.get(r, c) == SquareType.EMPTY:
            return ActionOutcome(False, reason="invalid_tile")
        if any(combatant.position == position for combatant in self.combatants):
            return ActionOutcome(False, reason="occupied")

        combatant = self._combatant_for(character)
        start = combatant.turn_start_position or combatant.position
        if start is not None and _chebyshev(start, position) > character.speed:
            return ActionOutcome(False, reason="too_far")

        previous_position = combatant.position
        combatant.position = position
        if previous_position is not None and previous_position != position:
            # Voluntary movement turns you to face the way you walked; being forced to
            # move (see _apply_forced_move) does not.
            combatant.facing = self._facing_from_delta(previous_position, position)
        self.log.append(f"{self._name(character)} moves to {position}.")
        return ActionOutcome(True)

    def movement_remaining(self, character: DemonCharacter) -> float:
        """How much further this character could move right now this turn."""
        combatant = self._combatant_for(character)
        start = combatant.turn_start_position or combatant.position
        if start is None or combatant.position is None:
            return character.speed
        return max(0.0, character.speed - _chebyshev(start, combatant.position))

    @staticmethod
    def _facing_from_delta(start: Position, end: Position) -> str:
        dr, dc = end[0] - start[0], end[1] - start[1]
        if abs(dr) >= abs(dc):
            return "down" if dr > 0 else "up"
        return "right" if dc > 0 else "left"

    def _tile_is_free(self, position: Position) -> bool:
        r, c = position
        if not (0 <= r < self.grid.rows and 0 <= c < self.grid.cols):
            return False
        if self.grid.get(r, c) == SquareType.EMPTY:
            return False
        return not any(combatant.position == position for combatant in self.combatants)

    def _apply_forced_move(self, character: DemonCharacter, mover_facing: str, spec: tuple) -> None:
        """
        spec = (distance, direction), direction relative to mover_facing — see
        BATTLE_RULES.md. A no-op outside TACTICS. Moves tile-by-tile up to distance,
        stopping early (rather than failing outright) if the next tile isn't free, and
        does not turn the character to face the direction they were pushed.
        """
        if self.battle_type is not BattleType.TACTICS:
            return
        distance, direction = spec
        if direction not in ("forward", "back", "left", "right"):
            raise ValueError(f"invalid forced-movement direction: {direction!r}")
        dr, dc = _FACING_VECTORS[_RELATIVE_TURNS[mover_facing][direction]]

        combatant = self._combatant_for(character)
        moved = 0
        while moved < distance:
            next_position = (combatant.position[0] + dr, combatant.position[1] + dc)
            if not self._tile_is_free(next_position):
                break
            combatant.position = next_position
            moved += 1
        if moved:
            self.log.append(f"{self._name(character)} is forced {moved} tile(s) {direction}.")

    # ── Attacks ───────────────────────────────────────────────────────────────

    async def attack(
        self, user: DemonCharacter, target: DemonCharacter, form: AttackForm, *, element: str | None = None
    ) -> HitResult:
        if user is not self.current.character:
            return HitResult(False, reason="not_your_turn")
        if self._blocks(user, "attack"):
            return HitResult(False, reason="prone")
        if form.is_traversal:
            return HitResult(False, reason="traversal_form")  # for getting around the map, not for attacking
        if user.taunted_by is not None and user.taunted_by.health > 0 and target is not user.taunted_by:
            return HitResult(False, reason="taunted")
        if user.attacks_remaining < form.cost:
            return HitResult(False, reason="not_enough_attacks")
        if not self._in_range_form(user, target, form):
            return HitResult(False, reason="out_of_range")
        if element is not None:
            if self._blocks(user, "imbue"):
                return HitResult(False, reason="forgetful")
            if element not in user.known_elements:
                return HitResult(False, reason="unknown_element")
            if user.action_points < 3:
                return HitResult(False, reason="no_action_points")

        object.__setattr__(user, "attacks_remaining", user.attacks_remaining - form.cost)
        if element is not None:
            user.action_points -= 3
            object.__setattr__(user, "active_element", element)  # only matters to Dragonborn
        element = element or "BASIC"

        str_bonus = user.get_stat_bonus("strength")
        [d20] = await prompt_roll(20, str_bonus + form.bonus, self._roller(user))
        d100 = await self._roll_d100(user)

        had_paralysis = target.has_ailment("PARALYSIS")
        result = await self._resolve_hit(user, target, form.damage_multiplier, form.heal_multiplier, d20, d100, element)
        self._log_hit(user, target, form.name, result)

        if result.hit and form.is_melee and had_paralysis:
            rule = self._ailment_rule("PARALYSIS")
            if rule.melee_transfer_chance and random.random() < rule.melee_transfer_chance:
                turns = next((t for n, t in target.ailments if n == "PARALYSIS"), None)
                if self._remove_ailment(target, "PARALYSIS"):
                    self._add_ailment(user, "PARALYSIS", turns)
                    self.log.append(f"{self._name(user)} is paralyzed by the contact!")

        self._maybe_end_turn(user)
        return result

    async def use_action(
        self, user: DemonCharacter, targets: list[DemonCharacter], action: Action, *, element: str | None = None
    ) -> MultiHitOutcome:
        if user is not self.current.character:
            return MultiHitOutcome(False, reason="not_your_turn")
        if self._blocks(user, "use_action"):
            return MultiHitOutcome(False, reason="prone" if user.has_ailment("PRONE") else "forgetful")
        if action.self_move and self._blocks(user, "move"):
            return MultiHitOutcome(False, reason="locked")
        if user.taunted_by is not None and user.taunted_by.health > 0 and any(t is not user.taunted_by for t in targets):
            return MultiHitOutcome(False, reason="taunted")
        if user.action_points < action.cost:
            return MultiHitOutcome(False, reason="no_action_points")
        if user.attacks_remaining < action.attacks:
            return MultiHitOutcome(False, reason="not_enough_attacks")
        if not targets or len(targets) > action.targets:
            return MultiHitOutcome(False, reason="invalid_target_count")
        if not self._in_range_action(user, targets, action):
            return MultiHitOutcome(False, reason="out_of_range")
        if element is not None and element not in action.available_elements:
            return MultiHitOutcome(False, reason="unavailable_element")

        user.action_points -= action.cost
        object.__setattr__(user, "attacks_remaining", user.attacks_remaining - action.attacks)
        if element is not None:
            object.__setattr__(user, "active_element", element)  # only matters to Dragonborn
        element = element or "BASIC"
        user_facing = self._combatant_for(user).facing

        results: dict[DemonCharacter, list[HitResult]] = {}
        for target in targets:
            target_results: list[HitResult] = []
            for hit_index in range(action.hits):
                str_bonus = user.get_stat_bonus("strength")
                [d20] = await prompt_roll(20, str_bonus, self._roller(user))
                d100 = await self._roll_d100(user)
                result = await self._resolve_hit(
                    user, target, action.damage_multiplier, action.heal_multiplier, d20, d100, element,
                    allow_counter=False,  # only a plain weapon attack can be countered — see BATTLE_RULES.md
                    forced_movement=bool(action.target_move),  # LOCKED's technical trigger — see BATTLE_RULES.md
                    grant_meter=False,  # Actions never grant action meter — see BATTLE_RULES.md
                )
                if result.hit:
                    result.ailment_applied = self._maybe_apply_ailment(user, action, hit_index, d100, target)
                target_results.append(result)
                self._log_hit(user, target, f"{action.name} (hit {hit_index + 1}/{action.hits})", result)
            results[target] = target_results

            if action.target_move and any(r.hit for r in target_results):
                self._apply_forced_move(target, user_facing, action.target_move)

        if action.self_move:
            self._apply_forced_move(user, user_facing, action.self_move)

        self.next_turn()  # using an action always ends the turn
        return MultiHitOutcome(True, results=results)

    async def _roll_d100(self, user: DemonCharacter) -> int:
        [d100] = await prompt_roll(100, 0, self._roller(user))
        if d100 < 50 and not user.has_ailment("WEAK_RANGE"):
            d100 += 50
        return d100

    async def _resolve_hit(
        self, user: DemonCharacter, target: DemonCharacter,
        damage_mult: float, heal_mult: float, d20: int, d100: int, element: str,
        *, allow_counter: bool = True, forced_movement: bool = False, grant_meter: bool = True,
    ) -> HitResult:
        critical = d20 == 50 or self._always_crit(target)  # GROWING_WEAKNESS — see BATTLE_RULES.md
        natural_one = d20 == -20  # guaranteed miss, overriding evasion entirely — see BATTLE_RULES.md
        effective_evasion = 0 if target.guarding else target.evasion_class
        unmissable = self._unmissable(target)  # PARALYSIS — see BATTLE_RULES.md
        hit = not natural_one and (critical or unmissable or d20 > effective_evasion)

        if not hit:
            counter = None
            if allow_counter:
                # A natural 1 still gives the target a counter chance -- with advantage
                # on their counter roll. See BATTLE_RULES.md.
                counter = await self._attempt_counter(target, user, d100, advantage=1 if natural_one else 0)
            return HitResult(True, hit=False, element=element, counter=counter)

        used_d100 = d100 * 2 if critical else d100

        friendly = self._is_friendly(user, target)
        technical_ailment = None
        if not friendly:
            technical_ailment = self._check_technical(target, element, d20, forced_movement=forced_movement)

        if grant_meter:
            self._gain_meter_and_exp(user, used_d100, technical=technical_ailment is not None)

        if friendly:
            delta = self._apply_heal(user, target, heal_mult * self._heal_amplify(target), used_d100)
            reflected = 0.0
        else:
            was_standing = target.health > 0
            delta, reflected = self._apply_damage(
                target, damage_mult * self._damage_amplify(user), user.battle_stat("strength"), used_d100, element,
                technical=technical_ailment is not None, reflect_to=user,
            )
            if was_standing and target.health <= 0:
                self._note_kill(user, target)
            if technical_ailment:
                self._remove_ailment(target, technical_ailment)
            self._maybe_wake(target)

        return HitResult(
            True, hit=True, critical=critical, technical=technical_ailment is not None,
            technical_ailment=technical_ailment, health_delta=delta, reflected_delta=reflected, element=element,
        )

    async def _attempt_counter(
        self, defender: DemonCharacter, attacker: DemonCharacter, reused_d100: int, *, advantage: int = 0
    ) -> HitResult | None:
        if defender.health <= 0:
            return None
        str_bonus = defender.get_stat_bonus("strength")
        [d20] = await prompt_roll(20, str_bonus, defender, advantage=advantage)
        critical = d20 == 50 or self._always_crit(attacker)
        natural_one = d20 == -20
        effective_evasion = 0 if attacker.guarding else attacker.evasion_class
        unmissable = self._unmissable(attacker)
        hit = not natural_one and (critical or unmissable or d20 > effective_evasion)
        if not hit:
            return HitResult(True, hit=False, element="BASIC")

        used_d100 = reused_d100 * 2 if critical else reused_d100

        friendly = self._is_friendly(attacker, defender)
        technical_ailment = None
        if not friendly:
            technical_ailment = self._check_technical(attacker, "BASIC", d20)

        self._gain_meter_and_exp(defender, used_d100, technical=technical_ailment is not None)

        if friendly:
            delta = self._apply_heal(defender, attacker, 1.0 * self._heal_amplify(attacker), used_d100)
            reflected = 0.0
        else:
            was_standing = attacker.health > 0
            delta, reflected = self._apply_damage(
                attacker, 1.0 * self._damage_amplify(defender), defender.battle_stat("strength"), used_d100, "BASIC",
                technical=technical_ailment is not None, reflect_to=defender,
            )
            if was_standing and attacker.health <= 0:
                self._note_kill(defender, attacker)
            if technical_ailment:
                self._remove_ailment(attacker, technical_ailment)
            self._maybe_wake(attacker)

        return HitResult(
            True, hit=True, critical=critical, technical=technical_ailment is not None,
            technical_ailment=technical_ailment, health_delta=delta, reflected_delta=reflected, element="BASIC",
        )

    def _apply_damage(
        self, target: DemonCharacter, multiplier: float, strength: float, used_d100: int, element: str,
        *, technical: bool = False, reflect_to: DemonCharacter | None = None,
    ) -> tuple[float, float]:
        """Returns (target's own health delta, the REFLECT-redirected attacker's health
        delta — 0.0 unless target has REFLECT for this element and reflect_to is given)."""
        raw = multiplier * (strength * (used_d100 / 100.0))
        if technical:
            raw *= 1.5  # see BATTLE_RULES.md's "Technical moves" section
        affinity = target.affinity_to(element)  # a Dragonborn's follows the element it's using
        if element == "BASIC" and affinity == "weak":
            affinity = "normal"  # BASIC can have any other affinity, but is never a weakness
        object.__setattr__(target, "discovered_elements", target.discovered_elements | {element})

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
            before = target.health
            target.health += int(raw * 0.5)  # health caps itself at max_health
            return target.health - before, 0.0
        elif affinity == "reflect":
            damage = self._after_defense(reflect_to, raw)
            reflect_to.health -= damage
            return 0.0, -damage

        damage = self._after_defense(target, raw)
        target.health -= damage
        return -damage, 0.0

    @staticmethod
    def _after_defense(victim: DemonCharacter, raw: float) -> int:
        """The damage `victim` actually takes from `raw` (already through affinities, criticals,
        technical and so on): whole points, minus their defense, never below 0. See
        BATTLE_RULES.md's "Defense" section."""
        return max(0, int(raw) - victim.battle_stat("defense"))

    def _note_kill(self, killer: DemonCharacter, victim: DemonCharacter) -> None:
        """A Skinwalker that kills something can take its shape: it gains the victim's species'
        shapeshift form, if that species has one (core.species.SHAPESHIFTS) and the Skinwalker
        doesn't already have a form of it — one form per species, the first stays. Nothing
        happens for anyone else."""
        species = killer.species_data
        if not (species and species.collects_shapeshifts):
            return
        key = canonical_shapeshift(victim.species)
        if key is None:
            return
        if killer.learn_shapeshift(key):
            self.log.append(f"{self._name(killer)} can now shapeshift into a {key}!")
        else:
            self.log.append(f"{self._name(killer)} already has a {key} form — the first one stays.")

    def _apply_heal(self, user: DemonCharacter, target: DemonCharacter, multiplier: float, used_d100: int) -> float:
        raw = multiplier * (user.battle_stat("support") * (used_d100 / 100.0))
        before = target.health
        target.health += int(raw)  # health caps itself at max_health
        return target.health - before

    def _gain_action_meter(self, character: DemonCharacter, gain: float) -> None:
        character.action_meter += gain
        while character.action_meter >= 100:
            character.action_meter -= 100
            character.action_points += 1

    def _gain_meter_and_exp(self, character: DemonCharacter, used_d100: int, *, technical: bool) -> None:
        """Only ever called for a plain attack or a counter — Actions never grant action
        meter at all. A technical hit doubles the meter gained and grants a point of
        technique exp. See BATTLE_RULES.md."""
        gain = (character.technique * used_d100) / 100.0
        if technical:
            gain *= 2
        self._gain_action_meter(character, gain)
        if technical:
            character.increase_stat("technique", 1)

    def _maybe_apply_ailment(self, user: DemonCharacter, action: Action, hit_index: int, d100: int, target: DemonCharacter) -> str | None:
        for ailment, chance, hits in action.inflict_ailments:
            applies_to_hit = hits == "ALL" or hit_index in hits
            if applies_to_hit and d100 <= chance:
                # No duration is specified for action-inflicted ailments (unlike items,
                # which always give one) — treated as lasting until cured. See BATTLE_RULES.md.
                self._add_ailment(target, ailment, None, source=user)
                return ailment
        return None

    # ── Items ─────────────────────────────────────────────────────────────────

    def use_item(self, user: DemonCharacter, target: DemonCharacter, item: Item) -> ActionOutcome:
        if user is not self.current.character:
            return ActionOutcome(False, reason="not_your_turn")
        if self._blocks(user, "use_item"):
            return ActionOutcome(False, reason="enraged")
        combatant = self._combatant_for(user)
        if combatant.used_item_this_turn:
            return ActionOutcome(False, reason="already_used_item")
        if user.attacks_remaining < 1:
            return ActionOutcome(False, reason="not_enough_attacks")
        if not self._in_melee_range(user, target):
            return ActionOutcome(False, reason="out_of_range")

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

    def guard(self, character: DemonCharacter) -> ActionOutcome:
        if character is not self.current.character:
            return ActionOutcome(False, reason="not_your_turn")
        if self._blocks(character, "guard"):
            return ActionOutcome(False, reason="prone" if character.has_ailment("PRONE") else "enraged")
        combatant = self._combatant_for(character)
        if character.attacks_remaining < character.attack_limit or combatant.used_item_this_turn:
            return ActionOutcome(False, reason="already_acted")

        object.__setattr__(character, "guarding", True)
        self.log.append(f"{self._name(character)} guards.")
        self.next_turn()
        return ActionOutcome(True)

    # ── AI (CPU-controlled combatants) ───────────────────────────────────────────
    # v1 heuristic, not a spec'd system — see BATTLE_RULES.md's "AI (CPU-controlled
    # combatants)" section for what CPU_diff does and what this doesn't do yet (no Actions,
    # no Items; plain attacks and guarding only).

    async def take_ai_turn(self) -> None:
        """
        Play out the current combatant's turn automatically if it's CPU-controlled
        (a no-op otherwise, or once the battle is over). An AI turn can end on another
        AI-controlled combatant, so callers should call this in a loop, not just once.
        """
        character = self.current.character
        if not character.is_cpu or self.is_over():
            return

        diff = character.CPU_diff
        opponents = [c.character for c in self.combatants
                     if c.character.ally != character.ally and c.character.health > 0]
        if not opponents:
            self.next_turn()
            return

        if self._blocks(character, "attack"):
            self.next_turn()  # e.g. PRONE -- v1 AI doesn't use items, nothing else to do
            return

        combatant = self._combatant_for(character)
        first_move = character.attacks_remaining == character.attack_limit and not combatant.used_item_this_turn
        badly_hurt = character.health <= character.max_health * 0.25
        if first_move and badly_hurt and not self._blocks(character, "guard") \
                and random.random() < min(1.0, 0.2 * diff):
            self.guard(character)
            return

        while (not self.is_over() and self.current.character is character
               and character.attacks_remaining > 0):
            opponents = [o for o in opponents if o.health > 0]
            target = self._ai_pick_target(character, opponents, diff)
            if target is None:
                break

            form = self._ai_pick_form(character, target)
            if form is None and self.battle_type is BattleType.TACTICS:
                self._ai_move_toward(character, target)
                form = self._ai_pick_form(character, target)
            if form is None:
                break

            element = self._ai_pick_element(character, target, diff)
            await self.attack(character, target, form, element=element)

        if not self.is_over() and self.current.character is character:
            self.next_turn()  # nothing left it could do -- don't leave the battle stuck

    def _ai_pick_target(self, character: DemonCharacter, opponents: list[DemonCharacter], diff: int) -> DemonCharacter | None:
        if character.taunted_by is not None and character.taunted_by.health > 0:
            return character.taunted_by  # TAUNTED -- no choice in the matter, see BATTLE_RULES.md
        if not opponents:
            return None
        if diff <= 1:
            return random.choice(opponents)
        # Higher difficulty: prefer a target it already knows a weakness on (via elements
        # it's both discovered on them AND knows itself); otherwise go for the kill,
        # picking whoever has the least health.
        known = set(character.known_elements)
        weak_targets = [
            o for o in opponents
            if any(o.affinity_to(e) == "weak" for e in o.discovered_elements & known)
        ]
        return min(weak_targets or opponents, key=lambda o: o.health)

    def _ai_pick_form(self, character: DemonCharacter, target: DemonCharacter) -> AttackForm | None:
        usable = [f for f in character.attack_forms
                  if character.attacks_remaining >= f.cost and self._in_range_form(character, target, f)]
        if not usable:
            return None
        return max(usable, key=lambda f: f.damage_multiplier)

    def _ai_pick_element(self, character: DemonCharacter, target: DemonCharacter, diff: int) -> str | None:
        if diff <= 1 or character.action_points < 3 or not character.known_elements:
            return None
        if self._blocks(character, "imbue"):
            return None
        for element in target.discovered_elements & set(character.known_elements):
            if target.affinity_to(element) == "weak":
                return element
        return None

    def _ai_move_toward(self, character: DemonCharacter, target: DemonCharacter) -> None:
        """Best-effort single move toward target, within this turn's remaining speed —
        a brute-force scan of the grid, fine at the grid sizes this game uses. TACTICS only."""
        if self.battle_type is not BattleType.TACTICS:
            return
        combatant = self._combatant_for(character)
        start = combatant.turn_start_position or combatant.position
        target_pos = self.position_of(target)
        if start is None or combatant.position is None or target_pos is None:
            return

        best, best_dist = combatant.position, _chebyshev(combatant.position, target_pos)
        for r in range(self.grid.rows):
            for c in range(self.grid.cols):
                pos = (r, c)
                if _chebyshev(start, pos) > character.speed:
                    continue
                if pos != combatant.position and not self._tile_is_free(pos):
                    continue
                dist = _chebyshev(pos, target_pos)
                if dist < best_dist:
                    best, best_dist = pos, dist
        if best != combatant.position:
            self.move(character, best)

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

    def _log_hit(self, user: DemonCharacter, target: DemonCharacter, label: str, result: HitResult) -> None:
        if not result.hit:
            note = " — countered!" if result.counter and result.counter.hit else ""
            self.log.append(f"{self._name(user)}'s {label} misses {self._name(target)}{note}.")
            if result.counter and result.counter.hit:
                self.log.append(f"{self._name(target)} counters for {result.counter.health_delta:+.1f} HP.")
            return
        crit = " (critical!)" if result.critical else ""
        technical = f" (technical! cures {result.technical_ailment})" if result.technical else ""
        ailment = f" — inflicts {result.ailment_applied}" if result.ailment_applied else ""
        self.log.append(
            f"{self._name(user)}'s {label} hits {self._name(target)} "
            f"({result.health_delta:+.1f} HP, {result.element}){crit}{technical}{ailment}."
        )
        if result.reflected_delta:
            self.log.append(
                f"{self._name(target)}'s REFLECT sends it back — {self._name(user)} takes "
                f"{result.reflected_delta:+.1f} HP."
            )

    @staticmethod
    def _name(character: DemonCharacter) -> str:
        keys = list(character.names.keys())
        return character.names.get("English", character.names[keys[0]] if keys else "—")
