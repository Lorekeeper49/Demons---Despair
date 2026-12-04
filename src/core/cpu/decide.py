"""
How a CPU plays a turn. Every step, it lists everything legal it could do (through Battle's own
*_refusal checks, so there's one set of rules), scores each option as far as its level allows, and
does the best one through the normal Battle methods, the same way a person's click would. Level 1
doesn't score anything, it just picks at random.

Scores are in "hits": 1.0 is about what one plain hit from this character is worth. Anything not
worth more than doing nothing (0) is left alone. These numbers are layered heuristics, not a solver;
the weights are the _WEIGHT constants below and the per-level numbers in levels.py.

Which side anyone is on always comes from Battle._is_friendly, never `.ally`: a CPU Puppeteer can be
playing someone else's turn, for its own side, at its own level.
"""
from __future__ import annotations

import random
from contextlib import contextmanager
from dataclasses import dataclass, field
from itertools import combinations
from typing import TYPE_CHECKING

from core.ailments import AILMENT_RULES
from core.cpu.knowledge import KnowledgeView
from core.cpu.levels import level_for
from core.geometry import body_distance
from core.grid import MAX_ALTITUDE, SPRINT_AP_COST, SquareType
from core.party import d20_bonus_for
from core.shapeshifts import SHAPESHIFT_POOL
from core.species import ELEMENT_CHART

if TYPE_CHECKING:
    from core.battle import Battle

MAX_STEPS_PER_TURN = 12  # however confused a CPU gets, its turn ends
MAX_MOVES_PER_TURN = 2
_MAX_TARGET_SETS = 40    # a many-target Action could otherwise mean thousands of options

_AVERAGE_D100 = 0.75     # the d100 roll is 50-100 unless the user has WEAK_RANGE
_IMBUE_COST = 3

_AFFINITY_FACTOR = {"weak": 2.0, "normal": 1.0, "resist": 0.5, "immune": 0.0, "absorb": -0.5, "reflect": -1.0}

_AP_WEIGHT = 0.15            # what one AP is worth
_EXPLORE_WEIGHT = 0.9        # trying an element it hasn't seen on this target
_ACTION_EXPLORE_WEIGHT = 0.2  # the same, through an Action: its element comes free, so it only picks between them
_HAZARD_WEIGHT = 1.0         # each Dangerous tile it would walk or be pushed onto
_PUSH_ONTO_HAZARD_WEIGHT = 1.5
_APPROACH_WEIGHT = 0.2       # each tile closer to being in range of someone
_CHOKEPOINT_WEIGHT = 1.0
_ADJACENT_WHEN_RANGED_WEIGHT = 0.5
_DANGER_ZONE_WEIGHT = 0.4    # each opponent whose seen multi-target or inflicting Action reaches here
_FOCUS_FACTOR = 1.2
_HEALTH_FOCUS_FACTOR = 1.4   # once it can see how close someone is to dropping
_ANALYST_FOCUS_FACTOR = 1.6
_HEALER_THREAT = 0.75
_KILL_WEIGHT = 3.0
_TEAM_KILL_WEIGHT = 1.5
_TEAM_KILL_SHARE = 0.5       # how low someone's health has to be to plan a team kill on them
_LOW_HEALTH_WEIGHT = 1.5
_PUNISH_HEAL_WEIGHT = 0.75
_COMBO_WEIGHT = 0.5
_SPRINT_AP_WEIGHT = 2.0       # how dear a sprint's AP is, next to the same AP spent elsewhere
_AIR_SAFETY_WEIGHT = 0.4      # each opponent it gets out of reach of by flying higher
_FORM_AFFINITY_WEIGHT = 0.5  # an Origin's traversal form, for how it takes what opponents have been hitting with
_AILMENT_WEIGHT = 0.8
_CURE_WEIGHT = 0.8
_MOVE_DISCOUNT = 0.9         # a hit next step is worth a little less than a hit now
_WORTH_MOVING = 0.05         # a move has to improve things by more than this, or it stays put
_IDLE_GUARD = 0.1            # guarding when nothing suggests it: better than nothing, worse than advancing
_BURST_GUARD_HEALTH = 0.7    # known burst only makes it guard once it's this hurt
_LOW_HEALTH_GUARD = 0.25
_MAX_BURST_THREAT = 4.0      # however big a seen Action is, it only adds so much to someone's threat


@dataclass
class Option:
    """One thing the CPU could do right now."""
    kind: str  # attack, action, item, guard, move, control, switch, pass
    target: object = None
    targets: list = field(default_factory=list)
    form: object = None
    action: object = None
    item: object = None
    element: str | None = None
    position: tuple | None = None
    route: object = None
    traversal: str | None = None
    shapeshift: str | None = None
    altitude: int | None = None
    center: tuple | None = None  # where an area Action around a target spot is aimed (TACTICS)
    score: float = 0.0


async def play_turn(battle: Battle, on_step=None) -> None:
    """Play the current CPU turn until it ends. See Battle.take_ai_turn."""
    actor = battle.current.character
    combatant = battle._combatant_for(actor)
    turn = battle.turns_taken
    while battle.turns_taken == turn and not battle.is_over():
        if combatant.cpu_steps >= MAX_STEPS_PER_TURN:
            battle.pass_turn(actor)
            break
        combatant.cpu_steps += 1
        for option in Mind(battle, actor).ranked_options():
            if await _carry_out(battle, actor, option):
                combatant.cpu_moves += option.kind in ("move", "fly")
                combatant.cpu_acted |= option.kind in ("attack", "action", "item", "control")
                break
        else:
            battle.pass_turn(actor)
        if on_step is not None:
            await on_step()
    if battle.turns_taken != turn:
        # The turn's over. One where it couldn't get at anyone makes it less fussy next time (see Mind).
        combatant.cpu_idle_turns = 0 if combatant.cpu_acted else combatant.cpu_idle_turns + 1


async def _carry_out(battle: Battle, actor, option: Option) -> bool:
    """Do it through the normal Battle method. Whether it worked: a refusal just means trying the
    next option."""
    if option.kind == "attack":
        return (await battle.attack(actor, option.target, option.form, element=option.element)).success
    if option.kind == "action":
        return (await battle.use_action(actor, option.targets, option.action, element=option.element,
                                        center=option.center)).success
    if option.kind == "item":
        return battle.use_item(actor, option.target, option.item).success
    if option.kind == "guard":
        return battle.guard(actor).success
    if option.kind == "move":
        return battle.move(actor, option.position).success
    if option.kind == "control":
        return (await battle.take_control(actor, option.target)).success
    if option.kind == "sprint":
        return battle.sprint(actor).success
    if option.kind == "fly":
        return battle.change_altitude(actor, option.altitude).success
    if option.kind == "shift":
        return battle.switch_shapeshift(actor, option.shapeshift).success
    if option.kind == "switch":
        return battle.switch_traversal_form(actor, option.traversal).success
    return battle.pass_turn(actor).success


def hit_odds(bonus: int, evasion: float) -> float:
    """The chance a d20 + bonus beats `evasion` on the roulette: a natural 20 always hits, a natural
    1 never does (see BATTLE_RULES.md)."""
    return (1 + sum(1 for face in range(2, 20) if face + bonus > evasion)) / 20


def control_odds(bonus: int, difficulty: float) -> float:
    """The chance a Puppeteer's Charisma roll reaches a difficulty. A natural 20 counts as 50."""
    middle = sum(1 for face in range(2, 20) if face + bonus >= difficulty)
    return (middle + (50 >= difficulty)) / 20


def ailment_odds(chance: int) -> float:
    """The chance an Action's ailment lands once its hit has: its own d100 (1-100) at or under
    `chance` (see Battle._maybe_apply_ailment)."""
    return min(1.0, max(0, chance) / 100)


class Mind:
    """One CPU's look at the battle, for one step of its turn."""

    def __init__(self, battle: Battle, actor) -> None:
        self.battle = battle
        self.me = actor
        self.brain = battle.controller_of(actor) or actor  # whoever's level and side this turn plays at
        self.level = level_for(self.brain.CPU_diff)
        self.knows = self.level.knows
        self.view = KnowledgeView(battle, actor, self.level)
        others = [c.character for c in battle.combatants if c.character.health > 0 and c.character is not actor]
        self.friends = [c for c in others if battle._is_friendly(actor, c)]
        self.foes = [c for c in others if not battle._is_friendly(actor, c)]
        # Knocked-out teammates: worth healing back up (and nothing else). A knocked-out opponent it
        # leaves alone: it can't act, so it's no threat.
        self.downed = [c.character for c in battle.combatants if c.character is not actor
                       and battle.is_knocked_out(c.character) and battle._is_friendly(actor, c.character)]
        self.others = others + self.downed
        self.hit = max(1.0, actor.battle_stat("strength") * _AVERAGE_D100)
        # Patience: every turn in a row it couldn't attack anyone halves how much it minds walking over
        # hazards, so two sides that won't cross Dangerous ground to reach each other can't stall forever.
        self.hazard_weight = _HAZARD_WEIGHT * 0.5 ** battle._combatant_for(actor).cpu_idle_turns
        self.tactics = battle.grid is not None
        self._attack_plans: list | None = None
        self._plans_from: dict = {}   # (shape, altitude, position) -> _best_plan_from
        self._reaches: dict = {}      # the state _reach_value was asked about -> its answer
        self._typical_odds: float | None = None

    # ── Listing what's legal ────────────────────────────────────────────────────────

    def legal_options(self) -> list[Option]:
        battle, me = self.battle, self.me
        options = [Option("pass")]
        for form, target, element in self._attack_choices():
            if battle.attack_refusal(me, target, form, element) is None and not self._pointless_on(target, form.heal_multiplier):
                options.append(Option("attack", target=target, form=form, element=element))
        for action, targets, element, center in self._action_choices():
            if battle.action_refusal(me, targets, action, element, center=center) is None \
                    and not self._pointless_action(action, targets):
                options.append(Option("action", targets=targets, action=action, element=element, center=center))
        for item in me.locker:
            for target in (me, *self.others):
                if battle.item_refusal(me, target) is None and not self._pointless_item(item, target):
                    options.append(Option("item", target=target, item=item))
        if battle.guard_refusal(me) is None:
            options.append(Option("guard"))
        if self.tactics and battle._combatant_for(me).cpu_moves < MAX_MOVES_PER_TURN and not battle._blocks(me, "move"):
            for position, route in battle.reachable_routes(me).items():
                options.append(Option("move", position=position, route=route))
            for altitude in range(0, (MAX_ALTITUDE if MAX_ALTITUDE is not None else 10) + 1):
                if battle.altitude_refusal(me, altitude) is None:
                    options.append(Option("fly", altitude=altitude))
        if battle.sprint_refusal(me) is None:
            options.append(Option("sprint"))
        species = me.species_data
        if species and species.can_puppeteer:
            for target in battle.control_targets(me):
                if battle.control_refusal(me, target) is None:
                    options.append(Option("control", target=target))
        if battle.can_switch_traversal_form(me):
            names = [None, *(form.name for form in me.traversal_forms)]
            options.extend(Option("switch", traversal=name) for name in names if name != me.traversal_form)
        if battle.can_switch_shapeshift(me):
            options.extend(Option("shift", shapeshift=name) for name in (None, *me.shapeshift_forms)
                           if battle.shapeshift_refusal(me, name) is None)
        return options

    def _attack_choices(self):
        for form in self.me.attack_forms:
            # A form with an element of its own (a Dragonborn's) can't be imbued with another.
            elements = (None,) if form.element else (None, *self.me.known_elements)
            for target in self.others:
                for element in elements:
                    yield form, target, element

    def _action_choices(self, *, ignore_range: bool = False):
        """(action, targets, element, center) for everything it could aim its Actions at."""
        for action in self.me.actions:
            for targets, center in self._target_sets(action, ignore_range=ignore_range):
                # Every hit with one element (the first is free; mixing them per hit costs AP and
                # buys the CPU nothing it can see — see BATTLE_RULES.md's "Actions").
                for element in action.available_elements:
                    yield action, targets, element, center

    def _target_sets(self, action, *, ignore_range: bool = False) -> list[tuple[list, tuple | None]]:
        """Who an Action could go at, as (targets, center): any group of opponents or any group of
        teammates up to its target count, the biggest groups first. On the map, an area Action
        catches whoever's in its circle: around itself, or aimed at a tile of anyone's body (the
        spots worth aiming at) — teammates and all."""
        if action.area and self.tactics:
            if action.area in ("user", "path"):  # nothing to aim: around itself, or along its rush
                caught = self.battle.area_targets(self.me, action)
                return [(caught, None)] if caught else []
            sets, seen = [], set()
            for other in self.others:
                for tile in self.battle.tiles_of(other):
                    if self.battle._area_aim_refusal(self.me, action, tile, ignore_range=ignore_range) is not None:
                        continue
                    caught = self.battle.area_targets(self.me, action, tile)
                    key = frozenset(map(id, caught))
                    if caught and key not in seen:
                        seen.add(key)
                        sets.append((caught, tile))
            return sets[:_MAX_TARGET_SETS]
        sets: list[tuple[list, None]] = []
        for group in (self.foes, self.friends + self.downed):
            for size in range(min(action.target_limit, len(group)), 0, -1):
                sets.extend((list(chosen), None) for chosen in combinations(group, size))
        return sets[:_MAX_TARGET_SETS]

    def _pointless_on(self, target, heal_multiplier: float) -> bool:
        """Healing someone with nothing to heal, or with a move that doesn't heal."""
        return self.battle._is_friendly(self.me, target) and (target.health >= target.max_health or heal_multiplier <= 0)

    def _pointless_action(self, action, targets: list) -> bool:
        if action.area and self.tactics:
            return False  # it catches whoever's there: _score_action weighs each of them
        if not self.battle._is_friendly(self.me, targets[0]):
            return False
        cures_something = any(t.has_ailment(name) for t in targets for name in action.cure_ailments)
        return not cures_something and all(self._pointless_on(t, action.heal_multiplier) for t in targets)

    @staticmethod
    def _pointless_item(item, target) -> bool:
        return not (item.inflicts or item.stat_modifiers or any(target.has_ailment(name) for name in item.cures))

    # ── Choosing ─────────────────────────────────────────────────────────────────

    def ranked_options(self) -> list[Option]:
        """The options to try, best first; the last is always to pass."""
        options = self.legal_options()
        if self.level.number == 1:
            return self._at_random(options)
        for option in options:
            option.score = self.score(option)
            if option.score > 0:
                option.score *= 1 + random.uniform(-self.level.noise, self.level.noise)
        worthwhile = [option for option in options if option.score > 0 or option.kind == "pass"]
        # Switching traversal form or shape is free and doesn't end the turn, so one worth doing goes
        # first, before whatever the turn is then spent on.
        free_first = lambda option: option.kind in ("switch", "shift") and option.score > _WORTH_MOVING
        return sorted(worthwhile, key=lambda option: (option.kind != "pass", free_first(option), option.score),
                      reverse=True)

    @staticmethod
    def _at_random(options: list[Option]) -> list[Option]:
        """Level 1: any kind of thing, then any one of that kind, so that the dozens of tiles it
        could walk to don't drown out its one attack. It only passes when there's nothing else."""
        by_kind: dict[str, list[Option]] = {}
        for option in options:
            by_kind.setdefault(option.kind, []).append(option)
        passing = by_kind.pop("pass")
        kinds = list(by_kind.values())
        random.shuffle(kinds)
        for group in kinds:
            random.shuffle(group)
        return [option for group in kinds for option in group] + passing

    def score(self, option: Option) -> float:
        return {
            "pass": lambda o: 0.0,
            "attack": self._score_attack,
            "action": self._score_action,
            "item": self._score_item,
            "guard": self._score_guard,
            "move": self._score_move,
            "control": self._score_control,
            "switch": self._score_switch,
            "shift": self._score_shift,
            "sprint": self._score_sprint,
            "fly": self._score_fly,
        }[option.kind](option)

    # ── Attacks ──────────────────────────────────────────────────────────────────

    def _score_attack(self, option: Option) -> float:
        form, target, element = option.form, option.target, option.element
        if self.battle._is_friendly(self.me, target):
            score = self._heal_value(target, form.heal_multiplier)
        else:
            hits_with = element or form.element  # imbued, or the form's own element
            multiplier = form.damage_multiplier
            if self.battle.is_close(self.me, target):
                multiplier *= form.melee_damage_multiplier
            damage = self.expected_damage(target, multiplier, hits_with)
            score = damage * self._odds_to_hit(target, form.bonus) / self.hit
            if self.knows("stats"):
                score /= form.cost  # expected damage per cost
            if score > 0:
                score = score * self.target_weight(target) + self._kill_bonus(target, damage)
            score += self._element_bonus(target, hits_with)
        return score - self._ap_cost(_IMBUE_COST if element else 0)

    def expected_damage(self, target, multiplier: float, element: str | None) -> float:
        """About how much one hit does to `target`, going by only what this CPU knows. Below level 3
        that's just its own power; a known affinity comes in from there and an estimate of their
        Defense from level 7. It can be negative when the hit would come back at it or heal them."""
        name = element or "BASIC"
        damage = multiplier * self.me.battle_stat("strength") * _AVERAGE_D100 * self.battle._damage_amplify(self.me)
        affinity = self.view.affinity(target, name)
        factor = _AFFINITY_FACTOR.get(affinity, 1.0)
        if self.knows("analysis") and self.battle._check_technical(target, name, 0):
            damage *= 1.5  # it's seen the ailment that makes this technical
        if self.knows("stats") and target.guarding and factor > 0:
            factor = min(factor, _AFFINITY_FACTOR["resist"])
        damage *= factor
        defense = self.view.stat(target, "defense")
        if defense is not None and damage > 0:
            damage = max(0.0, damage - defense)
        return damage

    def _odds_to_hit(self, target, form_bonus: int = 0) -> float:
        """From level 7 it can estimate how hard someone is to hit. Before that, a hit's a hit. It's
        relative to how hard its opponents usually are, so scores stay in "hits" and it's the
        difference between targets that counts."""
        if not self.knows("stats"):
            return 1.0
        if self._typical_odds is None:
            self._typical_odds = sum(self._raw_odds(foe) for foe in self.foes) / max(len(self.foes), 1)
        return self._raw_odds(target, form_bonus) / max(self._typical_odds, 0.05)

    def _raw_odds(self, target, form_bonus: int = 0) -> float:
        """How likely a hit on `target` is to connect, as far as this CPU can tell."""
        evasion = self.view.stat(target, "dexterity")
        bonus = self.me.get_stat_bonus("strength") + form_bonus + d20_bonus_for(self.battle._roller(self.me))
        return hit_odds(bonus, 0 if target.guarding else evasion)

    def _element_bonus(self, target, element: str | None, *, explore: float = _EXPLORE_WEIGHT) -> float:
        """Spending AP to find out what an element does, (Dragonborn) what using it does to its own
        weaknesses, and (level 9) a technical hit paying off a combo, on top of its extra damage:
        it also means double action meter and technique exp."""
        bonus = 0.0
        if self.knows("analysis") and self.battle._check_technical(target, element or "BASIC", 0):
            bonus += _COMBO_WEIGHT
        if element is None:
            return bonus
        if self.knows("affinities") and self.view.affinity(target, element) is None:
            bonus += explore
        species = self.me.species_data
        if self.knows("abilities") and species and species.takes_active_element:
            chart = ELEMENT_CHART.get(element, {})
            incoming = {used for foe in self.foes for used in self.battle.knowledge.elements_used.get(foe, ())}
            for used in incoming:
                affinity = chart.get(used, "normal")
                bonus += -0.3 if affinity == "weak" else 0.15 if affinity != "normal" else 0.0
        return bonus

    def _ap_cost(self, cost: int) -> float:
        if not cost:
            return 0.0
        weight = cost * _AP_WEIGHT
        if self.me.action_points - cost < self.level.ap_reserve:
            weight += 0.5  # dipping under its reserve costs extra (level 10)
        return weight

    def _kill_bonus(self, target, damage: float) -> float:
        """From level 7: how much killing `target` is worth, if it's sure enough of the kill. Level
        7 only knows the estimated max health, so it only sees one-shots; from level 8 it goes by
        estimated current health, and also likes the weak, the overkill-free and the just-healed."""
        health = self.view.health(target)
        estimate_of = "health"
        if health is None:
            health = self.view.stat(target, "max_health")
            estimate_of = "max_health"
        if health is None:
            return 0.0
        bonus = 0.0
        sure_enough = self._kill_certainty(target, estimate_of, health, damage) >= self.level.kill_confidence
        if sure_enough:
            bonus += _KILL_WEIGHT
        if self.knows("health"):
            if sure_enough:
                bonus -= min(1.5, 0.5 * max(0.0, damage - health) / max(health, 1.0))  # overkill
            # The rest is in proportion to the hit: a scratch isn't worth what a real blow is, and
            # flat bonuses would have everyone poking at people instead of keeping teammates alive.
            size = min(1.0, damage / self.hit)
            share = health / max(self.view.stat(target, "max_health"), 1.0)
            bonus += _LOW_HEALTH_WEIGHT * max(0.0, 1 - share) * size
            if self.battle.knowledge.last_heal.get(target, -2) >= self.battle.round - 1:
                bonus += _PUNISH_HEAL_WEIGHT * size
            if self.knows("analysis") and share <= _TEAM_KILL_SHARE and damage + self._team_power() >= health:
                bonus += _TEAM_KILL_WEIGHT * size
        return bonus

    def _kill_certainty(self, target, stat: str, estimate: float, damage: float) -> float:
        """How sure it can be that `damage` is enough, given how wrong it knows the estimate may be."""
        bound = self.view.error_bound(target, stat)
        lowest, highest = estimate / (1 + bound), estimate / (1 - bound)
        return max(0.0, min(1.0, (damage - lowest) / (highest - lowest)))

    def _team_power(self) -> float:
        """About what its teammates could add to a kill this round."""
        return sum(
            max((f.damage_multiplier for f in friend.attack_forms), default=0.0)
            * friend.battle_stat("strength") * _AVERAGE_D100
            for friend in self.friends
        )

    def target_weight(self, target) -> float:
        """How much more a hit on `target` is worth because of who they are (level 4 up)."""
        if not self.knows("abilities"):
            return 1.0
        weight = 1 + 0.5 * (self.threat(target) - 1)
        focus = self.battle.knowledge.focus.get(self.view.side)
        if focus is not None and focus == (self.battle.round, target):
            weight *= (_ANALYST_FOCUS_FACTOR if self.knows("analysis")
                       else _HEALTH_FOCUS_FACTOR if self.knows("health") else _FOCUS_FACTOR)
        if self.knows("oracle"):
            if any(setup.source is target for setup in self.view.setups()):
                weight *= 1.25
            if self.battle.knowledge.last_action.get(target, -2) >= self.battle.round - 1:
                weight *= 1.1  # it just spent its AP: punish
        return weight

    def threat(self, target) -> float:
        """How dangerous `target` is, as far as this CPU can tell: 1 is nothing special."""
        threat = 1.0
        species = self.view.species(target)
        if species is not None:
            threat += 0.5 * species.can_puppeteer + 0.2 * species.takes_active_element + 0.1 * species.collects_shapeshifts
        for action in self.view.actions(target):
            threat += 0.25 * min(max(0.0, self._burst(action) - 1), _MAX_BURST_THREAT)
        if self.view.inflicts(target):
            threat += 0.75
        if self.view.cures(target):
            threat += 0.25
        strength = self.view.stat(target, "strength")
        if strength is not None:
            threat += 2 * strength / max(self.me.max_health, 1)
        if self.knows("health") and target in self.battle.knowledge.healers:
            threat += _HEALER_THREAT  # heal bait: whoever keeps undoing the damage goes first
        if self.knows("analysis"):
            if any(self.view.affinity(target, e) == "weak" for e in self.me.known_elements):
                threat += 0.5
            health, top = self.view.health(target), self.view.stat(target, "max_health")
            if health is not None and top is not None:
                threat += 0.5 * max(0.0, 1 - health / max(top, 1.0))
        if self.knows("oracle") and self._could_set_up_a_combo(target):
            threat += 0.5
        return threat

    @staticmethod
    def _burst(action) -> float:
        return action.hits * action.damage_multiplier * max(action.target_limit, 1)

    def _could_set_up_a_combo(self, target) -> bool:
        """Level 10: `target` has shown an ailment, and someone on its side has shown the element
        that makes that ailment technical. That's a combo waiting to happen."""
        used = {e for foe in self.foes for e in self.battle.knowledge.elements_used.get(foe, ())}
        return any(used & AILMENT_RULES[name].technical_elements
                   for name in self.view.inflicts(target) if name in AILMENT_RULES)

    def _heal_value(self, target, multiplier: float) -> float:
        """Healing a teammate, from level 4. Worth more the more hurt they are."""
        if not self.knows("teamwork"):
            return 0.0
        missing = target.max_health - target.health
        amount = min(multiplier * self.me.battle_stat("support") * _AVERAGE_D100, missing)
        hurt = missing / max(target.max_health, 1)
        # Once it thinks in terms of who's about to drop, saving someone counts for more.
        value = amount / self.hit * (1 + (2 if self.knows("health") else 1) * hurt)
        # A heal has to beat their evasion too, which it knows from level 7 like it knows the rest.
        return value * self._odds_to_hit(target) if self.knows("stats") else value

    # ── Actions ──────────────────────────────────────────────────────────────────

    def _score_action(self, option: Option) -> float:
        action, element = option.action, option.element
        score = -self._ap_cost(action.cost)
        for target in option.targets:
            if self.battle._is_friendly(self.me, target):
                score += self._heal_value(target, action.heal_multiplier)
                score += self._cure_value(target, action.cure_ailments)
                continue
            damage = self.expected_damage(target, action.damage_multiplier, element) * action.hits
            value = damage * self._odds_to_hit(target) / self.hit
            if value > 0:
                value = value * self.target_weight(target) + self._kill_bonus(target, damage)
            score += value + self._element_bonus(target, element, explore=_ACTION_EXPLORE_WEIGHT)
            score += self._ailments_value(target, action)
            score += self._push_value(target, action)
        if action.self_move and self.tactics and self.knows("terrain"):
            score -= _HAZARD_WEIGHT * self._hazards_on(self.me, action.self_move)
        # Using an Action ends the turn, so any attacks left go with it.
        score -= 0.5 * max(0, self.me.attacks_remaining - action.attacks)
        if self.knows("oracle") and self._burst(action) >= 2 and not self._party_has_committed():
            score *= 0.7  # hold the big one until they've shown their hand
        return score

    def _push_value(self, target, action) -> float:
        if not (action.target_move and self.tactics and self.knows("terrain")):
            return 0.0
        return _PUSH_ONTO_HAZARD_WEIGHT * self._hazards_on(target, action.target_move)

    def _hazards_on(self, character, spec: tuple) -> int:
        facing = self.battle._combatant_for(self.me).facing
        path = self.battle.forced_path(character, facing, spec)
        return sum(self.battle.grid.get(*tile) == SquareType.DANGEROUS for tile in path)

    def _ailments_value(self, target, action) -> float:
        """What the ailments an Action puts on `target` are worth, from level 5."""
        total = 0.0
        for ailment, chance, hits in action.inflict_ailments:
            total += self._ailment_value(target, ailment, ailment_odds(chance), action.cost)
        return total

    def _ailment_value(self, target, ailment: str, odds: float, cost: int) -> float:
        if not self.knows("inflicts") or target.has_ailment(ailment):
            return 0.0
        value = _AILMENT_WEIGHT * self._severity(ailment) * odds
        if self.knows("cures"):
            curable = any(ailment in self.view.cures(foe) for foe in self.foes)
            if not curable:
                value *= 1.6  # the one the healer can't cover
            elif self.battle.knowledge.last_cure.get((target, ailment), -2) >= self.battle.round - 1:
                value *= 1.5  # the bait worked: they've spent a turn curing it, so put it back
            elif self._have_uncurable_ailment():
                value *= 0.15  # don't waste it on what they'll just take off
            else:
                value *= 0.5 + 0.5 / max(cost, 1)  # all of them are curable, so bait with a cheap one
        elif self.view.has_shown_a_cure(target):
            value *= 0.4
        if self.knows("analysis") and self._teammate_can_exploit(ailment):
            value *= 1.3
        return value

    def _have_uncurable_ailment(self) -> bool:
        ours = {name for action in self.me.actions for name, _chance, _hits in action.inflict_ailments}
        return any(all(name not in self.view.cures(foe) for foe in self.foes) for name in ours)

    def _teammate_can_exploit(self, ailment: str) -> bool:
        """A combo: someone on this side knows the element that makes this ailment technical."""
        rule = AILMENT_RULES.get(ailment)
        if rule is None or not rule.technical_elements:
            return False
        return any(rule.technical_elements & set(c.known_elements) for c in (self.me, *self.friends))

    @staticmethod
    def _severity(ailment: str) -> float:
        rule = AILMENT_RULES.get(ailment)
        if rule is None:
            return 1.0
        return 1.0 + rule.stuns + 0.25 * len(rule.blocks) + 0.5 * (rule.overtime_kind == "damage")

    def _cure_value(self, target, names) -> float:
        """Taking ailments off a teammate, from level 5. Level 10 holds it until the party has
        committed, unless they're stunned and can't afford the wait."""
        if not self.knows("inflicts"):
            return 0.0
        value = sum(_CURE_WEIGHT * self._severity(name) for name in names if target.has_ailment(name))
        if self.knows("oracle"):
            on_setter = any(setup.victim is target for setup in self.view.setups())
            if value and not on_setter and not self._party_has_committed() and not self.battle._is_stunned(target):
                value *= 0.6
            elif on_setter:
                value *= 1.5
        return value

    def _party_has_committed(self) -> bool:
        """Has anyone on the other side spent AP on an Action in this round or the last?"""
        last_action = self.battle.knowledge.last_action
        return any(last_action.get(foe, -2) >= self.battle.round - 1 for foe in self.foes)

    # ── Items ────────────────────────────────────────────────────────────────────

    def _score_item(self, option: Option) -> float:
        item, target = option.item, option.target
        friendly = target is self.me or self.battle._is_friendly(self.me, target)
        score = 0.0
        if friendly:
            if target is self.me:
                score += sum(0.5 * self._severity(name) for name in item.cures if target.has_ailment(name))
            score += self._cure_value(target, item.cures)
            score -= sum(_AILMENT_WEIGHT for _name, _turns in item.inflicts)
            if self.knows("inflicts"):
                score += self._buff_value(item, target)
        elif self.knows("inflicts"):
            score += sum(self._ailment_value(target, name, 1.0, 1) for name, _turns in item.inflicts)
            score += sum(0.3 for _stat, amount, _turns in item.stat_modifiers if amount < 0)
            score -= sum(0.3 for _stat, amount, _turns in item.stat_modifiers if amount > 0)
        return score

    def _buff_value(self, item, target) -> float:
        """A stat buff, from level 5: the pre-buff, worth more once it knows statuses are coming."""
        active = {stat for stat, _amount, _turns in target.stat_modifiers}
        if not any(amount > 0 and stat not in active for stat, amount, _turns in item.stat_modifiers):
            return 0.0
        status_coming = any(self.view.inflicts(foe) for foe in self.foes)
        return 1.5 if status_coming else 0.6

    # ── Guarding ─────────────────────────────────────────────────────────────────

    def _score_guard(self, option: Option) -> float:
        score = _IDLE_GUARD
        health_share = self.me.health / max(self.me.max_health, 1)
        if health_share <= _LOW_HEALTH_GUARD:
            score = 0.8
        burst = max((self._burst(action) for foe in self.foes for action in self.view.actions(foe)
                     if self._can_reach_me(foe, action)), default=0.0)
        if burst >= 2 and health_share <= _BURST_GUARD_HEALTH:
            score = max(score, 0.9 + 0.2 * min(burst, 5))
        if self.knows("stats") and self._could_be_killed_next():
            score = max(score, 2.0)
        if self.battle.knowledge.last_guard.get(self.me, -2) >= self.battle.round - 1:
            score *= 0.4  # hiding every turn gets nothing done
        if self.knows("oracle"):
            score *= 1.2 if self._party_has_committed() else 0.5
        return score

    def _can_reach_me(self, foe, action) -> bool:
        return not self.tactics or self.battle.distance(foe, self.me) <= action.reach

    def _could_be_killed_next(self) -> bool:
        """From level 7: could anyone it can estimate plausibly finish it off with what it's seen?"""
        for foe in self.foes:
            strength = self.view.stat(foe, "strength") or 0
            biggest = max((a.hits * a.damage_multiplier for a in self.view.actions(foe)), default=1.0)
            if strength * biggest * _AVERAGE_D100 >= self.me.health:
                return True
        return False

    # ── Moving ───────────────────────────────────────────────────────────────────

    def _score_move(self, option: Option) -> float:
        """A move is worth what it lets it do next, plus how much better the tile is to stand on,
        minus any hazards on the way. Level 2 up (level 1 isn't scored)."""
        here = self.battle.position_of(self.me)
        plan = self._best_plan_from(option.position)
        better_tile = self._tile_value(option.position) - self._tile_value(here)
        toll = self.hazard_weight * option.route.hazards + 0.01 * option.route.cost
        if plan - self._best_plan_from(here) + better_tile - toll <= _WORTH_MOVING:
            return 0.0
        return _MOVE_DISCOUNT * plan + better_tile - toll

    def _attack_plans_anywhere(self) -> list[tuple]:
        """Everything it could do if range weren't a problem, best first: (score, range, targets)."""
        if self._attack_plans is None:
            plans = []
            for form, target, element in self._attack_choices():
                if self.battle.attack_refusal(self.me, target, form, element, ignore_range=True) is None \
                        and not self._pointless_on(target, form.heal_multiplier):
                    score = self._score_attack(Option("attack", target=target, form=form, element=element))
                    if score > 0:
                        plans.append((score, form.range, [target]))
            for action, targets, element, center in self._action_choices(ignore_range=True):
                if self.battle.action_refusal(self.me, targets, action, element, ignore_range=True,
                                              center=center) is None and not self._pointless_action(action, targets):
                    score = self._score_action(Option("action", targets=targets, action=action, element=element))
                    if score > 0:
                        # (an area one: roughly, it needs everyone it catches within its reach)
                        plans.append((score, action.reach if action.area else action.range, targets))
            plans.sort(key=lambda plan: plan[0], reverse=True)
            self._attack_plans = plans
        return self._attack_plans

    def _best_plan_from(self, position: tuple) -> float:
        key = (self.me.shapeshift, self.battle.altitude_of(self.me), position)
        if key not in self._plans_from:
            me = self.battle.body_of(self.me, anchor=position)
            self._plans_from[key] = next(
                (score for score, reach, targets in self._attack_plans_anywhere()
                 if all(body_distance(me, self.battle.body_of(t)) <= reach for t in targets)), 0.0)
        return self._plans_from[key]

    def _tile_value(self, position: tuple) -> float:
        """How good a tile is to stand on, knowing what this CPU knows."""
        if not self.foes:
            return 0.0
        reach = max((f.range for f in self.me.attack_forms), default=1)
        nearest = min(self.battle.distance_from(self.me, foe, anchor=position) for foe in self.foes)
        value = -_APPROACH_WEIGHT * max(0, nearest - reach)
        if self._is_chokepoint(position):
            value += _CHOKEPOINT_WEIGHT
        if reach > 1 and nearest <= 1:
            value -= _ADJACENT_WHEN_RANGED_WEIGHT
        for foe in self.foes:
            distance = self.battle.distance_from(self.me, foe, anchor=position)
            for action in self.view.actions(foe):
                dangerous = action.target_limit > 1 or (self.knows("inflicts") and action.inflict_ailments)
                if dangerous and distance <= action.reach:
                    value -= _DANGER_ZONE_WEIGHT
        return value

    def _is_chokepoint(self, position: tuple) -> bool:
        """A tile that's the only way between its neighbours: the open tiles around it fall into
        separate groups, as they do in a corridor or a gap in a wall. Only for a 1x1 body."""
        if self.battle.size_of(self.me)[:2] != (1, 1):
            return False
        grid = self.battle.grid
        around = {
            (position[0] + dr, position[1] + dc) for dr in (-1, 0, 1) for dc in (-1, 0, 1)
            if (dr or dc) and 0 <= position[0] + dr < grid.rows and 0 <= position[1] + dc < grid.cols
            and grid.get(position[0] + dr, position[1] + dc) != SquareType.EMPTY
        }
        groups = 0
        while around:
            groups += 1
            reached = [around.pop()]
            while reached:
                tile = reached.pop()
                joined = {other for other in around if _distance(tile, other) <= 1}
                around -= joined
                reached.extend(joined)
        return groups >= 2

    # ── Species powers ───────────────────────────────────────────────────────────

    def _score_switch(self, option: Option) -> float:
        """An Origin's traversal form, from level 2: worth what it would let it reach that it can't
        now (a Runner's speed, a Flyer over hazards...). From level 4 also how the form's affinities,
        which it takes on as the turn ends, would take the elements opponents have been hitting with."""
        if not self.knows("terrain"):
            return 0.0
        score = 0.0
        if self.tactics and self.me.attacks_remaining > 0:
            now = self._reach_value()
            with self._in_form(option.traversal):
                score += self._reach_value() - now
        species = self.me.species_data
        if self.knows("abilities") and species and species.takes_traversal_affinities:
            score += _FORM_AFFINITY_WEIGHT * (self._incoming(self._traversal_affinities(self.me.traversal_form))
                                              - self._incoming(self._traversal_affinities(option.traversal)))
        return score

    def _score_shift(self, option: Option) -> float:
        """A Skinwalker's shapeshift, from level 2: worth how much better it could do this turn in that
        body (its attacks, speed, way of moving and size together). From level 4 also how the shape's
        affinities, which it takes on as the turn ends, would take what opponents have been hitting with."""
        if not self.knows("terrain"):
            return 0.0
        score = 0.0
        if self.me.attacks_remaining > 0:
            now = self._reach_value()
            with self._in_shape(option.shapeshift):
                score += self._reach_value() - now
        if self.knows("abilities"):
            score += _FORM_AFFINITY_WEIGHT * (self._incoming(self._shape_affinities(self.me.shapeshift))
                                              - self._incoming(self._shape_affinities(option.shapeshift)))
        return score

    def _score_sprint(self, option: Option) -> float:
        """Sprinting, from level 2: worth what double speed would let it reach that it can't now,
        against the AP, counted double since a sprint also rules out guarding and the AP would
        otherwise go on Actions and imbuing."""
        if not (self.knows("terrain") and self.me.attacks_remaining > 0):
            return 0.0
        now = self._reach_value()
        with self._hypothetically(sprinting=True):
            return self._reach_value() - now - _SPRINT_AP_WEIGHT * self._ap_cost(SPRINT_AP_COST)

    def _score_fly(self, option: Option) -> float:
        """Going up or down, from level 2: worth what it could reach from that height with the movement
        left after it. From level 4 also how many opponents' known reach it gets out of (or back into):
        a flyer high enough is safe from melee."""
        if not self.knows("terrain"):
            return 0.0
        now_altitude = self.battle.altitude_of(self.me)
        score = 0.0
        if self.me.attacks_remaining > 0:
            now = self._reach_value()
            with self._hypothetically(altitude=option.altitude, movement=abs(option.altitude - now_altitude)):
                score += self._reach_value() - now
        if self.knows("abilities"):
            score += _AIR_SAFETY_WEIGHT * (self._threats_at(now_altitude) - self._threats_at(option.altitude))
        return score - 0.01 * abs(option.altitude - now_altitude)

    def _threats_at(self, altitude: int) -> int:
        """How many opponents could hit it at all at that height, going by the reach of the forms and
        Actions it has seen them use (level 4)."""
        _x, _y, height = self.battle.size_of(self.me)
        count = 0
        for foe in self.foes:
            reaches = [f.range for f in self.battle.knowledge.forms_seen.get(foe, {}).values()]
            reaches += [a.reach for a in self.view.actions(foe)]
            foe_body = self.battle.body_of(foe)
            if foe_body is None or not reaches:
                continue
            vertical = max(0, altitude - (foe_body.altitude + foe_body.height - 1),
                           foe_body.altitude - (altitude + height - 1))
            count += vertical <= max(reaches)
        return count

    @contextmanager
    def _hypothetically(self, *, altitude: int | None = None, sprinting: bool | None = None, movement: int = 0):
        """Look at the battle as if it were at that altitude, sprinting, and/or having spent that much
        more movement, without doing any of it."""
        combatant = self.battle._combatant_for(self.me)
        was = (combatant.altitude, combatant.sprinting, combatant.movement_used)
        if altitude is not None:
            combatant.altitude = altitude
        if sprinting is not None:
            combatant.sprinting = sprinting
        combatant.movement_used += movement
        try:
            yield
        finally:
            combatant.altitude, combatant.sprinting, combatant.movement_used = was

    def _reach_value(self) -> float:
        """The best it could do from wherever it can get to this turn, standing still included. With
        no map, just the best thing it could do."""
        if not self.tactics:
            plans = self._attack_plans_anywhere()
            return plans[0][0] if plans else 0.0
        combatant = self.battle._combatant_for(self.me)
        key = (self.me.shapeshift, self.me.traversal_form, combatant.position, combatant.altitude,
               combatant.sprinting, combatant.movement_used)
        if key not in self._reaches:
            best = self._best_plan_from(combatant.position)
            for tile, route in self.battle.reachable_routes(self.me).items():
                best = max(best, _MOVE_DISCOUNT * self._best_plan_from(tile) - self.hazard_weight * route.hazards)
            self._reaches[key] = best
        return self._reaches[key]

    @contextmanager
    def _in_form(self, name: str | None):
        """Look at the battle as if it were in that traversal form, without saving or switching."""
        was = self.me.traversal_form
        object.__setattr__(self.me, "traversal_form", name)
        try:
            yield
        finally:
            object.__setattr__(self.me, "traversal_form", was)

    @contextmanager
    def _in_shape(self, name: str | None):
        """Look at the battle as if it had turned into that shapeshift (where it would end up standing,
        and with that body's attacks), without saving or switching."""
        combatant = self.battle._combatant_for(self.me)
        was = (self.me.shapeshift, combatant.position, self._attack_plans)
        spot = self.battle._room_for(self.me, name) if self.tactics else None
        object.__setattr__(self.me, "shapeshift", name)
        combatant.position, self._attack_plans = spot, None
        try:
            yield
        finally:
            object.__setattr__(self.me, "shapeshift", was[0])
            combatant.position, self._attack_plans = was[1], was[2]

    def _traversal_affinities(self, name: str | None) -> dict:
        form = next((f for f in self.me.traversal_forms if f.name == name), None)
        return form.affinities if form is not None else self.me.element_affinities

    def _shape_affinities(self, name: str | None) -> dict:
        return SHAPESHIFT_POOL[name].affinities if name in SHAPESHIFT_POOL else self.me.element_affinities

    def _incoming(self, affinities: dict) -> float:
        """How hard the elements opponents have been seen using would hit it with these affinities
        (1.0 = normal), on average. 1.0 too if none have been seen."""
        used = {e for foe in self.foes for e in self.battle.knowledge.elements_used.get(foe, ())}
        if not used:
            return 1.0
        return sum(_AFFINITY_FACTOR[affinities.get(e, "normal")] for e in used) / len(used)

    def _score_control(self, option: Option) -> float:
        """Taking someone over: worth the threat it removes, times the odds of the Charisma roll,
        against the AP and the attacks it gives up. Below level 4 it barely thinks about it."""
        target = option.target
        odds = control_odds(self.me.get_stat_bonus("charisma") + d20_bonus_for(self.battle._roller(self.me)),
                            target.puppet_difficulty)
        if not self.knows("abilities"):
            return 0.2 * odds
        return 1.5 * self.threat(target) * odds - self._ap_cost(target.control_cost)


def _distance(a: tuple, b: tuple) -> int:
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]))
