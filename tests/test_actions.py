"""Actions: the pool in actions/, an element on every hit (never BASIC; the first is free, each other
different one costs 1 AP), the form an Action needs and the one it leaves you in, and learning them."""
import asyncio
import inspect
import json
import pickle
import random
import unittest
from pathlib import Path

from tests.support import make, run, strategy, tactics, use_dice
from tests.test_shapeshifts import VOID, shape, walker, with_shapes
from core.actions import ACTION_POOL, ACTION_ELEMENTS, Action, filter_actions
from core.ailments import AILMENT_RULES
from core.paths import DATA_DIR
from core.attack_forms import ATTACK_FORM_POOL, ORIGIN_FORM_POOL, OriginForm
from core.battle import Battle, BattleType
from core.models import CPUAlly, CPUEnemy, DemonCharacter, DemonEnemy
from core.shapeshifts import SHAPESHIFT_POOL, canonical_shapeshift
from core.species import UNSHAPESHIFTABLE_SPECIES
import core.store as store

SPECIES = ("Human", "Necrowitch", "Origin", "Dragonborn", "Skinwalker", "Puppeteer", "Demon")


def of_species(cls, name, species, **kw):
    """A character of that species (a Necrowitch is always cross-species, so it gets a secondary; a
    Demon is always CPU-controlled, so a person-played class becomes a CPU enemy, and it gets the two
    attacks a turn its strong attack needs)."""
    secondary = {"secondary_species": "Human"} if species == "Necrowitch" else {}
    if species == "Demon":
        cls = cls if cls in (CPUEnemy, CPUAlly) else CPUEnemy
        kw.setdefault("attack_limit", 2)
    return make(cls, name, species=species, known_forms=[], **secondary, **kw)


def pool_of(species: str) -> dict:
    return filter_actions(species=[species])


class Pool(unittest.TestCase):
    def test_at_least_25_per_species(self):
        for species in SPECIES:
            self.assertGreaterEqual(len(pool_of(species)), 25, species)

    def test_each_belongs_to_one_species(self):
        for action in ACTION_POOL.values():
            self.assertEqual(len(action.can_equip), 1, action.name)
            self.assertIn(action.can_equip[0], SPECIES, action.name)

    def test_never_basic_and_never_without_an_element(self):
        for action in ACTION_POOL.values():
            self.assertTrue(action.available_elements, action.name)
            self.assertNotIn("BASIC", action.available_elements, action.name)

    def test_multipliers_go_up_to_five(self):
        multipliers = [a.damage_multiplier for a in ACTION_POOL.values()]
        self.assertEqual(max(multipliers), 5.0)
        # Negative ones turn around (negative damage heals an enemy; see test_areas.py), and a
        # support-only area Action deals 0.
        self.assertTrue(all(-5 <= m <= 5 for m in multipliers))
        self.assertTrue(all(-5 <= a.heal_multiplier <= 5 for a in ACTION_POOL.values()))

    def test_every_form_named_is_one_that_species_can_be_in(self):
        for action in ACTION_POOL.values():
            species = action.can_equip[0]
            for form in filter(None, (action.requires_form, action.end_form)):
                if species == "Origin":
                    self.assertTrue(ORIGIN_FORM_POOL[form].is_traversal, action.name)
                elif species == "Dragonborn":
                    self.assertIsNotNone(ATTACK_FORM_POOL[form].element, action.name)
                elif species == "Skinwalker":
                    self.assertEqual(canonical_shapeshift(form), form, action.name)
                    self.assertIn(form, SHAPESHIFT_POOL, action.name)
                else:
                    self.fail(f"{action.name}: a {species} has no forms to be in")

    def test_the_form_species_use_forms(self):
        for species in ("Origin", "Dragonborn", "Skinwalker"):
            actions = pool_of(species).values()
            self.assertTrue(any(a.requires_form for a in actions), species)
            self.assertTrue(any(a.end_form for a in actions), species)

    def test_ailments_and_moves_are_well_formed(self):
        for action in ACTION_POOL.values():
            for name, chance, hits in action.inflict_ailments:
                self.assertTrue(0 < chance <= 100, action.name)
                self.assertIn(name, AILMENT_RULES, action.name)
                self.assertTrue(hits == "ALL" or all(0 <= h < action.hits for h in hits), action.name)
            for move in filter(None, (action.self_move, action.target_move)):
                self.assertIn(move[1], ("forward", "back", "left", "right"), action.name)
            for name in action.cure_ailments:
                self.assertIn(name, AILMENT_RULES, action.name)

    def test_the_template_has_every_field_and_loads(self):
        path = Path(DATA_DIR) / "actions" / "template" / "template.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        fields = set(inspect.signature(Action.__init__).parameters) - {"self"}
        self.assertEqual(set(data), fields)
        template = Action(**data)
        self.assertEqual(template.target_move, (1, "back"))
        for name, chance, hits in template.inflict_ailments:
            self.assertIn(name, AILMENT_RULES)
            self.assertTrue(hits == "ALL" or all(0 <= h < template.hits for h in hits))
        self.assertNotIn(template.name, ACTION_POOL)  # template/ isn't loaded into the pool

    def test_filter_by_form(self):
        self.assertIn("Dive Bomb", filter_actions(requires_form="FLYING HUMAN"))
        self.assertIn("Dive Bomb", filter_actions(end_form="SPRINTING BOLT"))
        self.assertNotIn("Updraft", filter_actions(requires_form="FLYING HUMAN"))


class Elements(unittest.TestCase):
    def test_an_action_needs_an_element_and_it_cannot_be_basic(self):
        for bad in ([], None, ["BASIC"], ["FIRE", "BASIC"], ["PLASMA"], ["FIRE", "FIRE"]):
            with self.assertRaises(ValueError, msg=bad):
                Action("X", "d", 1, available_elements=bad)
        self.assertEqual(ACTION_ELEMENTS, ["FIRE", "ICE", "WATER", "ELECTRIC", "WIND", "GROUND", "LIGHT", "DARK", "PSYCHIC"])

    def test_old_saves_still_load(self):
        old = Action.__new__(Action)
        old.__setstate__({"name": "Old", "description": "d", "cost": 0, "available_elements": ["BASIC"]})
        self.assertEqual((old.available_elements, old.requires_form, old.end_form, old.cost), ([], None, None, 1))
        fine = Action("New", "d", 2, available_elements=["FIRE"], requires_form="A", end_form="B")
        back = pickle.loads(pickle.dumps(fine))
        self.assertEqual((back.requires_form, back.end_form), ("A", "B"))
        self.assertEqual(vars(Action(**dict(fine))), vars(fine))  # the JSON round trip

    def test_extra_cost_is_one_per_different_element_past_the_first(self):
        self.assertEqual(Action.extra_cost(["FIRE"]), 0)
        self.assertEqual(Action.extra_cost(["FIRE", "FIRE", "FIRE"]), 0)
        self.assertEqual(Action.extra_cost(["FIRE", "ICE", "FIRE"]), 1)
        self.assertEqual(Action.extra_cost(["FIRE", "ICE", "WIND", "DARK"]), 3)


class UsingElements(unittest.TestCase):
    def setUp(self):
        use_dice(self)
        self.flurry = Action("Flurry", "d", 2, hits=3, damage_multiplier=0.5, available_elements=["FIRE", "ICE", "WIND"])
        self.hero = make(DemonCharacter, "Hero", actions=[self.flurry], technique=10)
        self.orc = make(DemonEnemy, "Orc", health=500)
        self.battle = strategy([self.hero], [self.orc], first=self.hero)

    def use(self, **kw):
        return run(self.battle.use_action(self.hero, [self.orc], self.flurry, **kw))

    def test_each_hit_has_its_own_element(self):
        outcome = self.use(elements=["FIRE", "ICE", "FIRE"])
        self.assertTrue(outcome.success)
        self.assertEqual([r.element for r in outcome.results[self.orc]], ["FIRE", "ICE", "FIRE"])
        self.assertEqual(self.orc.discovered_elements, {"FIRE", "ICE"})

    def test_the_first_element_is_free_and_each_other_one_costs_1(self):
        self.use(elements=["FIRE", "ICE", "WIND"])
        self.assertEqual(self.hero.action_points, 10 - 2 - 2 + 5)  # + the turn's end: half of 10 Technique

    def test_one_element_for_every_hit_costs_nothing_extra(self):
        outcome = self.use(element="WIND")
        self.assertEqual([r.element for r in outcome.results[self.orc]], ["WIND"] * 3)
        self.assertEqual(self.hero.action_points, 10 - 2 + 5)  # + the turn's end: half of 10 Technique

    def test_given_none_it_uses_the_first_one_never_basic(self):
        outcome = self.use()
        self.assertEqual([r.element for r in outcome.results[self.orc]], ["FIRE"] * 3)

    def test_the_extra_cost_has_to_be_affordable(self):
        object.__setattr__(self.hero, "action_points", 3)
        self.assertEqual(self.battle.action_refusal(self.hero, [self.orc], self.flurry, elements=["FIRE", "ICE", "WIND"]),
                         "no_action_points")
        self.assertIsNone(self.battle.action_refusal(self.hero, [self.orc], self.flurry, elements=["FIRE", "ICE", "ICE"]))
        self.assertEqual(self.battle.action_cost(self.flurry, elements=["FIRE", "ICE", "WIND"]), 4)

    def test_wrong_elements_are_refused(self):
        refusal = lambda **kw: self.battle.action_refusal(self.hero, [self.orc], self.flurry, **kw)
        self.assertEqual(refusal(element="DARK"), "unavailable_element")
        self.assertEqual(refusal(element="BASIC"), "unavailable_element")
        self.assertEqual(refusal(elements=["FIRE", "ICE"]), "unavailable_element")  # one per hit
        self.assertEqual(refusal(elements=["FIRE", "ICE", "DARK"]), "unavailable_element")

    def test_an_old_action_with_no_element_cannot_be_used(self):
        old = Action.__new__(Action)
        old.__setstate__({"name": "Old", "description": "d", "cost": 1, "available_elements": []})
        self.assertEqual(self.battle.action_refusal(self.hero, [self.orc], old), "no_element")


# ── Forms ────────────────────────────────────────────────────────────────────────

RUNNER = OriginForm("Runner", "TRAVERSAL", "d", speed_bonus=3, affinities={"FIRE": "weak"})
FLYER = OriginForm("Flyer", "TRAVERSAL", "d", movement="fly", affinities={"GROUND": "immune"})
DIGGER = OriginForm("Digger", "TRAVERSAL", "d", movement="burrow", affinities={"WIND": "weak"})


def origin(actions, current=None, **kw):
    return make(DemonCharacter, "Origin", species="Origin", known_forms=[RUNNER, FLYER, DIGGER],
                traversal_form=current, actions=actions, **kw)


def hit(cost=1, **kw):
    return Action("Move", "d", cost, available_elements=kw.pop("elements", ["WIND"]), **kw)


class OriginForms(unittest.TestCase):
    def setUp(self):
        use_dice(self)
        self.orc = make(DemonEnemy, "Orc", health=500)

    def test_it_needs_the_form_it_names(self):
        dive = hit(requires_form="Flyer")
        o = origin([dive], current="Runner")
        battle = strategy([o], [self.orc], first=o)
        self.assertEqual(battle.action_refusal(o, [self.orc], dive), "wrong_form")
        battle.switch_traversal_form(o, "Flyer")
        self.assertIsNone(battle.action_refusal(o, [self.orc], dive))

    def test_it_ends_in_the_form_it_names_and_takes_its_affinities(self):
        dive = hit(end_form="Digger")
        o = origin([dive], current="Runner")
        battle = strategy([o], [self.orc], first=o)
        run(battle.use_action(o, [self.orc], dive))
        self.assertEqual(o.traversal_form, "Digger")
        self.assertIs(battle.current.character, self.orc)
        self.assertEqual((o.affinity_to("WIND"), o.affinity_to("FIRE")), ("weak", "normal"))

    def test_two_changes_in_one_turn_a_switch_then_an_action(self):
        dive = hit(requires_form="Flyer", end_form="Runner")
        o = origin([dive], current="Digger")
        battle = strategy([o], [self.orc], first=o)
        self.assertTrue(battle.switch_traversal_form(o, "Flyer").success)
        self.assertFalse(battle.switch_traversal_form(o, "Runner").success)  # the free switch is used up
        self.assertTrue(run(battle.use_action(o, [self.orc], dive)).success)
        self.assertEqual(o.traversal_form, "Runner")

    def test_no_form_named_no_change(self):
        plain = hit()
        o = origin([plain], current="Flyer")
        battle = strategy([o], [self.orc], first=o)
        run(battle.use_action(o, [self.orc], plain))
        self.assertEqual(o.traversal_form, "Flyer")

    def test_it_cannot_end_in_a_form_it_does_not_have(self):
        odd = hit(end_form="Swimmer")
        o = origin([odd], current="Runner")
        battle = strategy([o], [self.orc], first=o)
        self.assertEqual(battle.action_refusal(o, [self.orc], odd), "unknown_form")

    def test_ending_out_of_flight_while_up_drops_it(self):
        land = hit(end_form="Runner", range=3)
        o = origin([land], current="Flyer", health=100, speed=30)
        battle = tactics([o], [self.orc], {o: (0, 0), self.orc: (0, 1)}, first=o)
        self.assertTrue(battle.change_altitude(o, 2).success)
        run(battle.use_action(o, [self.orc], land))
        self.assertEqual((battle.altitude_of(o), o.traversal_form), (0, "Runner"))
        self.assertLess(o.health, 100)


def dragon(actions, **kw):
    return make(DemonCharacter, "Dragon", species="Dragonborn", known_forms=[], actions=actions, **kw)


class DragonbornForms(unittest.TestCase):
    def setUp(self):
        use_dice(self)
        self.orc = make(DemonEnemy, "Orc", health=500)

    def test_without_a_form_named_it_ends_in_the_last_hits_element(self):
        twin = hit(hits=2, elements=["FIRE", "ICE"])
        d = dragon([twin])
        battle = strategy([d], [self.orc], first=d)
        run(battle.use_action(d, [self.orc], twin, elements=["ICE", "FIRE"]))
        self.assertEqual(d.active_element, "FIRE")

    def test_the_form_named_wins(self):
        roar = hit(elements=["FIRE"], end_form="Dragon Ice")
        d = dragon([roar])
        battle = strategy([d], [self.orc], first=d)
        run(battle.use_action(d, [self.orc], roar))
        self.assertEqual(d.active_element, "ICE")

    def test_it_needs_to_be_in_that_element_form(self):
        shock = hit(elements=["ICE"], requires_form="Dragon Fire")
        d = dragon([shock], attack_limit=2)
        battle = strategy([d], [self.orc], first=d)
        self.assertEqual(battle.action_refusal(d, [self.orc], shock), "wrong_form")
        fire = next(f for f in d.attack_forms if f.element == "FIRE")
        run(battle.attack(d, self.orc, fire))                    # this turn's element: fire
        self.assertIsNone(battle.action_refusal(d, [self.orc], shock))

    def test_the_element_it_took_on_last_turn_counts(self):
        shock = hit(elements=["ICE"], requires_form="Dragon Fire")
        d = dragon([shock])
        battle = strategy([d], [self.orc], first=d)
        object.__setattr__(d, "active_element", "FIRE")
        self.assertIsNone(battle.action_refusal(d, [self.orc], shock))


class SkinwalkerForms(unittest.TestCase):
    def setUp(self):
        use_dice(self)
        with_shapes(self, shape("Wolfish"), shape("Mountain", size=4))
        self.orc = make(DemonEnemy, "Orc", health=500)

    def test_it_ends_as_the_creature_named(self):
        lunge = hit(end_form="Wolfish")
        sw = walker(shapes=["Wolfish"], actions=[lunge])
        battle = strategy([sw], [self.orc], first=sw)
        run(battle.use_action(sw, [self.orc], lunge))
        self.assertEqual(sw.shapeshift, "Wolfish")

    def test_only_a_creature_it_has_collected(self):
        lunge = hit(end_form="Wolfish")
        sw = walker(shapes=[], actions=[lunge])
        battle = strategy([sw], [self.orc], first=sw)
        self.assertEqual(battle.action_refusal(sw, [self.orc], lunge), "unknown_form")

    def test_it_needs_room_for_the_body(self):
        grow = hit(end_form="Mountain")
        sw = walker(shapes=["Mountain"], actions=[grow])
        walls = {(r, c): VOID for r in range(5) for c in range(5) if (r, c) not in ((2, 2), (2, 3))}
        battle = tactics([sw], [self.orc], {sw: (2, 2), self.orc: (2, 3)}, first=sw, rows=5, cols=5, terrain=walls)
        self.assertEqual(battle.action_refusal(sw, [self.orc], grow), "no_room")

    def test_it_needs_to_be_in_the_creature_named(self):
        roll = hit(requires_form="wolfish")  # names go by any spelling, like everywhere else
        sw = walker(shapes=["Wolfish"], actions=[roll])
        battle = strategy([sw], [self.orc], first=sw)
        self.assertEqual(battle.action_refusal(sw, [self.orc], roll), "wrong_form")
        battle.switch_shapeshift(sw, "Wolfish")
        self.assertIsNone(battle.action_refusal(sw, [self.orc], roll))


class NoFormsForOthers(unittest.TestCase):
    def test_a_human_has_no_form_to_need_or_end_in(self):
        use_dice(self)
        orc = make(DemonEnemy, "Orc")
        for kw in ({"requires_form": "FLYING HUMAN"}, {"end_form": "FLYING HUMAN"}):
            action = hit(**kw)
            human = make(DemonCharacter, "Human", actions=[action])
            battle = strategy([human], [orc], first=human)
            self.assertIsNotNone(battle.action_refusal(human, [orc], action), kw)


class Learning(unittest.TestCase):
    def test_a_species_learns_its_own_actions(self):
        human = make(DemonCharacter, "H", actions=[])
        human.learn_action("Power Strike")
        human.learn_action("Power Strike")  # a second time does nothing
        self.assertEqual([a.name for a in human.actions], ["Power Strike"])
        self.assertIsNot(human.actions[0], ACTION_POOL["Power Strike"])  # its own copy
        with self.assertRaises(ValueError):
            human.learn_action("Flame Roar")  # a Dragonborn's
        with self.assertRaises(ValueError):
            human.learn_action("No Such Thing")
        human.forget_action("Power Strike")
        self.assertEqual(human.actions, [])

    def test_what_it_can_equip(self):
        for species in SPECIES:
            character = of_species(DemonCharacter, species, species)
            # a Demon learns none: its Actions are its demon type's (tests/test_demons.py)
            expected = set() if species == "Demon" else set(pool_of(species))
            self.assertEqual(set(character.equippable_actions()), expected, species)


class CpuUsesThePool(unittest.TestCase):
    """CPU-vs-CPU battles with every species carrying all of its own Actions: they finish, nothing
    crashes, and no Action hit is ever BASIC."""

    def test_every_species_plays_its_actions(self):
        from core.demons import DEMON_TYPES, demon_type_from_dict
        DEMON_TYPES["Test Demon"] = demon_type_from_dict(  # a demon's Actions come from its type
            {"name": "Test Demon", "light": {}, "strong": {}, "actions": list(pool_of("Demon"))})
        self.addCleanup(DEMON_TYPES.pop, "Test Demon", None)
        for tactics_battle in (True, False):
            for seed in range(2):
                with self.subTest(tactics=tactics_battle, seed=seed):
                    battle = asyncio.run(self.play(tactics_battle, seed))
                    self.assertTrue(battle.is_over())
                    self.assertGreater(self.actions_used, 0)

    async def play(self, tactics_battle: bool, seed: int):
        random.seed(seed)
        store.characters.clear()
        teams = []
        for cls, prefix in ((CPUAlly, "A"), (CPUEnemy, "B")):
            team = []
            for species in SPECIES:
                character = of_species(cls, f"{prefix} {species}", species, level=10, health=60, technique=20,
                                       known_elements=["FIRE"])
                if species == "Origin":
                    character.learn_form("SPRINTING BOLT")
                    character.learn_form("FLYING HUMAN")
                if species == "Skinwalker":
                    character.shapeshift_forms = ["Wolf", "Eagle"]
                if species == "Demon":
                    character.set_demon_type("Test Demon")
                else:
                    for name in pool_of(species):
                        character.learn_action(name)
                team.append(character)
            teams.append(team)
        allies, enemies = teams
        if tactics_battle:
            from core.grid import Grid, SquareType
            battle = Battle(BattleType.TACTICS, allies, enemies, grid=Grid(rows=8, cols=10, default=SquareType.DEFAULT))
            for row, character in enumerate(allies):
                battle.place(character, (row + 1, 0), facing="right")
            for row, character in enumerate(enemies):
                battle.place(character, (row + 1, 9), facing="left")
        else:
            battle = Battle(BattleType.STRATEGY, allies, enemies)
        self.actions_used = 0
        original = battle.use_action

        async def counting(user, targets, action, **kw):
            outcome = await original(user, targets, action, **kw)
            if outcome.success:
                self.actions_used += 1
                for results in outcome.results.values():
                    self.assertTrue(all(r.element != "BASIC" for r in results), action.name)
            return outcome

        battle.use_action = counting
        await battle.start()
        for _ in range(1500):
            if battle.is_over():
                break
            turn = battle.turns_taken
            await battle.take_ai_turn()
            self.assertTrue(battle.turns_taken > turn or battle.is_over(), "a turn got stuck")
        return battle


if __name__ == "__main__":
    unittest.main()
