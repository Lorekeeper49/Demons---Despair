"""A hit that heals never misses (the d20 only decides a critical), and an ailment an Action inflicts
wears off on its own after ACTION_AILMENT_TURNS (3) of the afflicted's turns."""
import unittest

from tests.support import Dice, battle_module, make, run, slash, strategy  # noqa: F401  (support first)
from core.actions import Action
from core.battle import ACTION_AILMENT_TURNS
from core.models import DemonAlly, DemonCharacter, DemonEnemy
import core.store as store


def fix_dice(test_case, d20, d100=100):
    dice = Dice(d20, d100)
    original = battle_module.prompt_roll
    battle_module.prompt_roll = dice
    test_case.addCleanup(setattr, battle_module, "prompt_roll", original)


class HealsNeverMiss(unittest.TestCase):
    def setUp(self):
        store.characters.clear()
        self.hero = make(DemonCharacter, "Hero", support=20, attack_limit=3)
        self.mate = make(DemonAlly, "Mate", dexterity=18)
        self.orc = make(DemonEnemy, "Orc", dexterity=18, health=500)
        self.battle = strategy([self.hero, self.mate], [self.orc], first=self.hero)
        self.mate.health = 10

    def test_a_heal_lands_even_on_a_natural_1(self):
        fix_dice(self, -20)
        result = run(self.battle.attack(self.hero, self.mate, self.hero.known_forms[0]))
        self.assertTrue(result.hit)
        self.assertIsNone(result.counter)
        self.assertEqual(self.mate.health, 10 + 20)

    def test_a_natural_20_heal_is_still_a_critical(self):
        fix_dice(self, 50)
        result = run(self.battle.attack(self.hero, self.mate, self.hero.known_forms[0]))
        self.assertTrue(result.critical)
        self.assertEqual(self.mate.health, 10 + 40)

    def test_a_cure_lands_whatever_the_d20(self):
        fix_dice(self, 1)
        cure = Action("Cure Poison", "", 1, heal_multiplier=0.0, cure_ailments=["POISON"],
                      available_elements=["WATER"])
        self.hero.actions = [cure]
        self.battle._add_ailment(self.mate, "POISON", ACTION_AILMENT_TURNS)
        self.assertTrue(run(self.battle.use_action(self.hero, [self.mate], cure, element="WATER")).success)
        self.assertEqual(self.mate.ailments, [])

    def test_damage_still_rolls_to_hit(self):
        fix_dice(self, 1)
        self.assertFalse(run(self.battle.attack(self.hero, self.orc, self.hero.known_forms[0])).hit)
        hurt = make(DemonCharacter, "Hurt", known_forms=[slash(heal_multiplier=-1.0)])
        battle = strategy([hurt, self.mate], [self.orc], first=hurt)
        self.assertFalse(run(battle.attack(hurt, self.mate, hurt.known_forms[0])).hit)  # negative support = damage

    def test_a_negative_damage_heal_on_an_enemy_never_misses(self):
        fix_dice(self, 1)
        self.orc.health = 100
        mender = make(DemonCharacter, "Mender", known_forms=[slash(damage_multiplier=-1.0)])
        battle = strategy([mender], [self.orc], first=mender)
        self.assertTrue(run(battle.attack(mender, self.orc, mender.known_forms[0])).hit)
        self.assertGreater(self.orc.health, 100)


class ActionAilmentsWearOff(unittest.TestCase):
    def setUp(self):
        store.characters.clear()
        fix_dice(self, 15)  # hits the orc's 10 evasion; the ailment's d100 of 100 is at its 100% chance
        self.hero = make(DemonCharacter, "Hero")
        self.orc = make(DemonEnemy, "Orc", health=5000)
        self.sting = Action("Sting", "", 1, damage_multiplier=0.0, inflict_ailments=[("PRONE", 100, "ALL")],
                            available_elements=["FIRE"])
        self.hero.actions = [self.sting]

    def test_it_lasts_three_of_the_afflicted_turns(self):
        battle = strategy([self.hero], [self.orc], first=self.hero)
        run(battle.use_action(self.hero, [self.orc], self.sting, element="FIRE"))  # ends the hero's turn
        left = []
        for _ in range(3):  # each orc turn starts by counting it down
            left.append(self.orc.ailments[:])
            battle.pass_turn(self.orc)
            battle.pass_turn(self.hero)
        self.assertEqual(left, [[("PRONE", 2)], [("PRONE", 1)], []])
        self.assertEqual(ACTION_AILMENT_TURNS, 3)


if __name__ == "__main__":
    unittest.main()
