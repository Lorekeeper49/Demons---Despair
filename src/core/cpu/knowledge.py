"""
What the CPUs know about the battle.

BattleKnowledge is the record of what has happened in the open, kept by core.battle.Battle as it
goes. KnowledgeView is one CPU's read of it, which is the only way decide.py gets at anything about
an opponent: it shows what that CPU's level (levels.py) has unlocked, and nothing else. A CPU fully
knows itself and its teammates.

Everything is learned by watching, so what a party member's items do is never recorded: an item
could be gone a moment later. Estimates (stats, current health) are the true value times a bias
that's fixed per side, per target and per stat, so a CPU misjudges someone the same way all fight
long and its mistakes can be read, and they are never exact.
"""
from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.cpu.levels import CPULevel

if TYPE_CHECKING:
    from core.battle import Battle

_NOBODY = None  # who "caused" an element to show that nobody aimed: an ailment tick, a hazard
_SMALLEST_BIAS = 0.2  # a bias is at least this share of the current error bound, so never zero


@dataclass
class Infliction:
    """A character was seen putting an ailment on someone with an Action."""
    round: int
    source: object
    victim: object
    ailment: str


class BattleKnowledge:
    def __init__(self) -> None:
        self.affinities_seen: dict = {}     # target -> element -> who was behind it
        self.elements_used: dict = {}       # attacker -> elements they've been seen hitting with
        self.actions_seen: dict = {}        # character -> {Action name: Action}
        self.forms_seen: dict = {}          # character -> {form name: form}
        self.observed: Counter = Counter()  # (character, stat) -> how many times it was on show
        self.biases: dict = {}              # (side, character, stat) -> this side's misjudgment of it
        self.focus: dict = {}               # side -> (round, who that side last damaged)
        self.last_action: dict = {}         # character -> the round they last used an Action
        self.last_heal: dict = {}           # character -> the round they were last healed
        self.healers: set = set()           # everyone who's been seen healing someone
        self.last_guard: dict = {}          # character -> the round they last guarded
        self.last_cure: dict = {}           # (character, ailment) -> the round it was last cured
        self.inflictions: list[Infliction] = []

    def saw_element(self, target, element: str, *, by=_NOBODY) -> None:
        self.affinities_seen.setdefault(target, {}).setdefault(element, set()).add(by)
        if by is not _NOBODY:
            self.elements_used.setdefault(by, set()).add(element)

    def saw_form(self, user, form) -> None:
        self.forms_seen.setdefault(user, {})[form.name] = form

    def saw_action(self, user, action, round_: int) -> None:
        self.actions_seen.setdefault(user, {})[action.name] = action
        self.last_action[user] = round_

    def saw_roll(self, target) -> None:
        self.observed[target, "dexterity"] += 1

    def saw_damage(self, user, target, side: bool, round_: int) -> None:
        for stat in ("defense", "max_health", "health"):
            self.observed[target, stat] += 1
        self.observed[user, "strength"] += 1
        self.focus[side] = (round_, target)

    def saw_heal(self, user, target, round_: int) -> None:
        self.observed[user, "support"] += 1
        self.observed[target, "health"] += 1
        self.last_heal[target] = round_
        self.healers.add(user)

    def saw_guard(self, character, round_: int) -> None:
        self.last_guard[character] = round_

    def saw_inflict(self, user, target, ailment: str, round_: int) -> None:
        self.inflictions.append(Infliction(round_, user, target, ailment))

    def saw_cure(self, target, ailment: str, round_: int) -> None:
        self.last_cure[target, ailment] = round_

    def bias(self, side: bool, character, stat: str) -> float:
        """This side's fixed misjudgment of a stat, from -1 to 1 and never 0: the share of the
        current error bound its estimate is off by."""
        key = (side, character, stat)
        if key not in self.biases:
            self.biases[key] = random.choice((-1, 1)) * random.uniform(_SMALLEST_BIAS, 1.0)
        return self.biases[key]


class KnowledgeView:
    """What one CPU, playing `actor`'s turn at level `level`, knows. Anyone on `actor`'s side right
    now counts as a teammate, which includes a character a Puppeteer has taken over."""

    def __init__(self, battle: Battle, actor, level: CPULevel) -> None:
        self.battle = battle
        self.actor = actor
        self.level = level
        self.log = battle.knowledge
        self.side = battle._side(actor)

    def _teammate(self, character) -> bool:
        return self.battle._is_friendly(self.actor, character)

    # ── Affinities (level 3) ────────────────────────────────────────────────────────

    def affinity(self, target, element: str) -> str | None:
        """How `target` reacts to `element`, or None if this CPU doesn't know that yet. Below the
        level where teammates share, it only counts what its own hits (or nobody's) have shown."""
        known = self._teammate(target)
        if not known and self.level.knows("affinities"):
            seen = self.log.affinities_seen.get(target, {}).get(element, ())
            known = bool(seen) and (self.level.knows("teamwork") or _NOBODY in seen or self.actor in seen)
        if not known:
            return None
        affinity = target.affinity_to(element)
        return "normal" if element == "BASIC" and affinity == "weak" else affinity

    # ── Abilities (level 4), inflicts (5), cures (6) ───────────────────────────────────

    def species(self, target):
        """The target's species row, whose powers are common knowledge — or None."""
        return target.species_data if self._teammate(target) or self.level.knows("abilities") else None

    def actions(self, target) -> list:
        if self._teammate(target):
            return list(target.actions)
        if not self.level.knows("abilities"):
            return []
        return list(self.log.actions_seen.get(target, {}).values())

    def inflicts(self, target) -> set[str]:
        """The ailments `target` is known to be able to inflict."""
        if not (self._teammate(target) or self.level.knows("inflicts")):
            return set()
        return {ailment for action in self.actions(target) for ailment, _chance, _hits in action.inflict_ailments}

    def has_shown_a_cure(self, target) -> bool:
        """Has `target` used anything curing at all? The coarse read a level 5 CPU gets: level 6 is
        where it starts knowing exactly which ailments they can take off."""
        if not self.level.knows("inflicts"):
            return False
        return any(action.cure_ailments for action in self.actions(target))

    def cures(self, target) -> set[str]:
        """The ailments `target` is known to be able to cure."""
        if not (self._teammate(target) or self.level.knows("cures")):
            return set()
        return {ailment for action in self.actions(target) for ailment in action.cure_ailments}

    def setups(self) -> list[Infliction]:
        """Ailments opponents have put on this side that are still on (level 10)."""
        if not self.level.knows("oracle"):
            return []
        return [i for i in self.log.inflictions
                if self._teammate(i.victim) and not self._teammate(i.source)
                and i.victim.has_ailment(i.ailment) and i.source.health > 0]

    # ── Estimates (levels 7 and 8) ──────────────────────────────────────────────────

    def error_bound(self, target, stat: str) -> float:
        """How far off this CPU's estimate of that stat can be right now, as a fraction."""
        level = self.level
        narrowed = level.estimate_error - level.refine_rate * self.log.observed[target, stat]
        return max(level.estimate_floor, narrowed)

    def _estimate(self, target, stat: str, true_value: float) -> float:
        bound = self.error_bound(target, stat)
        # max(): a true 0 would stay exactly 0 under a multiplier, and estimates are never exact.
        return max(true_value, 1) * (1 + self.log.bias(self.side, target, stat) * bound)

    def stat(self, target, stat: str) -> float | None:
        """`target`'s stat ("strength", "defense", "max_health"...), or None if it can't be known.
        A teammate's is exact, items included. An opponent's is an estimate of the stat itself,
        since what an item has done to it isn't known."""
        if self._teammate(target):
            return target.max_health if stat == "max_health" else target.battle_stat(stat)
        if not self.level.knows("stats"):
            return None
        return self._estimate(target, stat, getattr(target, stat))

    def health(self, target) -> float | None:
        """`target`'s current health, or None if it can't be known."""
        if self._teammate(target):
            return target.health
        if not self.level.knows("health"):
            return None
        return self._estimate(target, "health", target.health)
