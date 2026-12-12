"""The to-hit roll's bonus is the form's (an attack) or the Action's (each of its hits) alone, never
Strength's, and a counter gets none; damage over time (BURN, POISON) ignores Defense."""
import unittest

from tests.support import Battle, battle_module, make, run, slash, strategy  # noqa: F401  (support first)
from core.actions import Action, action_from_dict, check_action_details
from core.models import DemonCharacter, DemonEnemy
import core.store as store


class Recorder:
    """prompt_roll that writes down every bonus asked for and answers with fixed numbers (a d20 of 15
    misses an evasion of 20, so a missed attack gives the target its counter)."""

    def __init__(self, d20=15):
        self.d20, self.bonuses = d20, []

    async def __call__(self, sides, bonus, *characters, advantage=0, **_):
        if sides == 20:
            self.bonuses.append(bonus)
        return [self.d20 if sides == 20 else 100 for _ in characters]


class ToHit(unittest.TestCase):
    def setUp(self):
        store.characters.clear()
        self.dice = Recorder()
        original = battle_module.prompt_roll
        battle_module.prompt_roll = self.dice
        self.addCleanup(setattr, battle_module, "prompt_roll", original)
        self.hero = make(DemonCharacter, "Hero", strength=200, known_forms=[slash(bonus=2)])  # +95 Strength bonus
        self.orc = make(DemonEnemy, "Orc", strength=200, health=5000)

    def test_an_attack_adds_only_the_forms_bonus(self):
        battle = strategy([self.hero], [self.orc], first=self.hero)
        run(battle.attack(self.hero, self.orc, self.hero.known_forms[0]))
        self.assertEqual(self.dice.bonuses[0], 2)

    def test_a_counter_adds_nothing(self):
        self.orc.dexterity = 20  # the hero's 15 misses, so the orc counters
        battle = strategy([self.hero], [self.orc], first=self.hero)
        run(battle.attack(self.hero, self.orc, self.hero.known_forms[0]))
        self.assertEqual(self.dice.bonuses, [2, 0])

    def test_an_action_adds_only_its_own_bonus(self):
        strike = Action("Strike", "", 1, hits=2, bonus=-3, available_elements=["FIRE"])
        self.hero.actions = [strike]
        battle = strategy([self.hero], [self.orc], first=self.hero)
        run(battle.use_action(self.hero, [self.orc], strike, element="FIRE"))
        self.assertEqual(self.dice.bonuses, [-3, -3])

    def test_the_bonus_field(self):
        self.assertEqual(Action("A", "", 1, available_elements=["FIRE"]).bonus, 0)
        old = Action("B", "", 1, available_elements=["FIRE"])
        del old.__dict__["bonus"]  # an Action saved before it had one
        restored = Action.__new__(Action)
        restored.__setstate__(dict(old.__dict__))
        self.assertEqual(restored.bonus, 0)
        for bad in (1.5, "2", True):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check_action_details(action_from_dict({"name": "C", "description": "", "cost": 1, "bonus": bad,
                                                       "available_elements": ["FIRE"]}))


class OvertimeIgnoresDefense(unittest.TestCase):
    def setUp(self):
        store.characters.clear()

    def tick(self, ailment, **stats):
        orc = make(DemonEnemy, "Orc", health=100, defense=50, **stats)
        hero = make(DemonCharacter, "Hero")
        battle = strategy([hero], [orc], first=orc)
        battle._add_ailment(orc, ailment, 3)
        battle._tick_overtime(orc, ailment, battle_module.AILMENT_RULES[ailment])
        return orc.health

    def test_poison_and_burn_go_straight_through(self):
        self.assertEqual(self.tick("POISON"), 90)  # 10% of 100, Defense 50 ignored
        self.assertEqual(self.tick("BURN"), 90)

    def test_affinities_still_count(self):
        self.assertEqual(self.tick("BURN", element_affinities={"FIRE": "resist"}), 95)
        self.assertEqual(self.tick("BURN", element_affinities={"FIRE": "immune"}), 100)

    def test_a_hit_still_takes_defense_off(self):
        orc = make(DemonEnemy, "Orc", health=100, defense=50)
        hero = make(DemonCharacter, "Hero")
        battle = strategy([hero], [orc], first=hero)
        battle._apply_damage(orc, 1.0, 60, 100, "BASIC")
        self.assertEqual(orc.health, 90)


if __name__ == "__main__":
    unittest.main()
