"""A hit that heals never misses (the d20 only decides a critical); an ailment an Action inflicts
affects ACTION_AILMENT_TURNS (3) of the afflicted's turns and then wears off, even while they're knocked
out; getting an ailment you already have restarts it rather than stacking; and Defense never cuts a
damaging hit below MIN_DAMAGE_FRACTION (5%) of its damage."""
import unittest

from tests.support import Dice, battle_module, make, run, slash, strategy  # noqa: F401  (support first)
from core.actions import Action
from core.battle import ACTION_AILMENT_TURNS, MIN_DAMAGE_FRACTION, Battle
from core.describe import ailments_text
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
        for _ in range(4):  # each orc turn starts by counting it down
            left.append(self.orc.ailments[:])
            battle.pass_turn(self.orc)
            battle.pass_turn(self.hero)
        self.assertEqual(left, [[("PRONE", 2)], [("PRONE", 1)], [("PRONE", 0)], []])
        self.assertEqual(ACTION_AILMENT_TURNS, 3)

    def test_a_poison_hurts_at_the_end_of_three_turns(self):
        battle = strategy([self.hero], [self.orc], first=self.hero)
        battle._add_ailment(self.orc, "POISON", ACTION_AILMENT_TURNS)
        battle.pass_turn(self.hero)
        ticks = 0
        for _ in range(5):
            before = self.orc.health
            battle.pass_turn(self.orc)
            ticks += self.orc.health < before
            battle.pass_turn(self.hero)
        self.assertEqual(ticks, 3)
        self.assertFalse(self.orc.has_ailment("POISON"))

    def test_poisoning_again_restarts_it_instead_of_stacking(self):
        battle = strategy([self.hero], [self.orc], first=self.hero)
        battle._add_ailment(self.orc, "POISON", 3)
        battle.pass_turn(self.hero)
        battle.pass_turn(self.orc)  # down to 2 as its turn started
        battle._add_ailment(self.orc, "POISON", 3)
        self.assertEqual(self.orc.ailments, [("POISON", 3)])
        before = self.orc.health
        battle.pass_turn(self.hero)
        battle.pass_turn(self.orc)
        self.assertEqual(before - self.orc.health, self.orc.max_health // 10)  # one Poison's worth

    def test_it_never_shortens_a_longer_one_or_ends_an_endless_one(self):
        battle = strategy([self.hero], [self.orc], first=self.hero)
        battle._add_ailment(self.orc, "PRONE", 5)
        battle._add_ailment(self.orc, "PRONE", 3)
        battle._add_ailment(self.orc, "LOCKED", None)
        battle._add_ailment(self.orc, "LOCKED", 3)
        self.assertEqual(self.orc.ailments, [("PRONE", 5), ("LOCKED", None)])

    def test_it_counts_down_while_knocked_out(self):
        mate = make(DemonAlly, "Mate")
        battle = strategy([self.hero, mate], [self.orc], first=self.hero)
        battle._add_ailment(mate, "POISON", 3)
        battle._change_health(mate, -mate.health)
        self.assertTrue(battle.is_knocked_out(mate))
        for _ in range(4 * 3):
            battle.pass_turn(battle.current.character)
        self.assertEqual(mate.ailments, [])

    def test_the_label_shows_the_last_turn(self):
        self.assertEqual(ailments_text([("POISON", 2), ("SLEEP", 0), ("PRONE", None)]),
                         "POISON (2), SLEEP (last turn), PRONE")


class MinimumDamage(unittest.TestCase):
    def test_defense_never_cuts_a_hit_below_five_percent(self):
        self.assertEqual(MIN_DAMAGE_FRACTION, 0.05)
        self.assertEqual(Battle.defended_damage(100, 30), 70)   # Defense cuts as usual
        self.assertEqual(Battle.defended_damage(100, 99), 5)    # but not past 5%
        self.assertEqual(Battle.defended_damage(100, 500), 5)
        self.assertEqual(Battle.defended_damage(10, 50), 1)     # 0.5 rounds up
        self.assertEqual(Battle.defended_damage(0, 50), 0)      # an immunity's 0 stays 0

    def test_a_hit_on_a_heavily_armoured_foe_still_hurts(self):
        store.characters.clear()
        fix_dice(self, 15)
        hero = make(DemonCharacter, "Hero", strength=40)
        wall = make(DemonEnemy, "Wall", defense=1000, health=500)
        battle = strategy([hero], [wall], first=hero)
        result = run(battle.attack(hero, wall, hero.known_forms[0]))
        self.assertTrue(result.hit)
        self.assertEqual(wall.health, 500 - 2)  # 40 raw → 5% = 2


if __name__ == "__main__":
    unittest.main()
