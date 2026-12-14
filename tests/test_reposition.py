"""Free repositioning (the desktop's movement ring): a person can move anywhere their movement reaches
from where the turn's move started, as often as they like, and nothing's spent (and the ground does
nothing) until the move counts — when they attack, use an Action or the turn ends. Plus the hit-event
feed the battle screen shows over the map (Battle.events)."""
import unittest

from tests.support import make, run, slash, tactics, use_dice
from core.grid import SquareType
from core.models import DemonCharacter, DemonEnemy

DANGEROUS = SquareType.DANGEROUS


class Reposition(unittest.TestCase):
    def setUp(self):
        use_dice(self, d20=15, d100=100)
        self.hero = make(DemonCharacter, "Hero", speed=3, attack_limit=3, known_forms=[slash(range=1)])
        self.orc = make(DemonEnemy, "Orc", dexterity=0)

    def battle(self, terrain=None, orc_at=(5, 5)):
        return tactics([self.hero], [self.orc], {self.hero: (0, 0), self.orc: orc_at}, first=self.hero,
                       terrain=terrain, cols=8, rows=8)

    def test_moving_around_spends_nothing(self):
        battle = self.battle()
        self.assertTrue(battle.reposition(self.hero, (0, 3)).success)
        self.assertTrue(battle.reposition(self.hero, (3, 0)).success)  # measured from the start, not (0, 3)
        self.assertEqual(battle._combatant_for(self.hero).movement_used, 0)
        self.assertEqual(battle.move_start(self.hero), (0, 0))
        self.assertEqual(battle._combatant_for(self.hero).position, (3, 0))

    def test_the_ring_is_measured_from_the_start(self):
        battle = self.battle()
        battle.reposition(self.hero, (0, 3))
        self.assertEqual(battle.reposition_refusal(self.hero, (0, 6)), "too_far")
        self.assertIn((3, 3), battle.reposition_routes(self.hero))

    def test_going_back_to_the_start_is_no_move(self):
        battle = self.battle()
        battle.reposition(self.hero, (0, 2))
        battle.reposition(self.hero, (0, 0))
        self.assertIsNone(battle.move_start(self.hero))
        self.assertEqual(battle._combatant_for(self.hero).position, (0, 0))

    def test_attacking_makes_it_count_and_the_next_ring_starts_there(self):
        battle = self.battle(orc_at=(0, 4))
        battle.reposition(self.hero, (0, 3))
        result = run(battle.attack(self.hero, self.orc, self.hero.attack_forms[0]))
        self.assertTrue(result.success)
        combatant = battle._combatant_for(self.hero)
        self.assertEqual(combatant.movement_used, 3)
        self.assertIsNone(battle.move_start(self.hero))
        self.assertEqual(battle.movement_remaining(self.hero), 0)
        self.assertIn("Hero moves to (0, 3).", battle.log)

    def test_range_is_from_where_they_stand_now(self):
        battle = self.battle(orc_at=(0, 4))
        self.assertEqual(battle.attack_refusal(self.hero, self.orc, self.hero.attack_forms[0]), "out_of_range")
        battle.reposition(self.hero, (0, 3))
        self.assertIsNone(battle.attack_refusal(self.hero, self.orc, self.hero.attack_forms[0]))

    def test_a_refused_attack_does_not_commit(self):
        battle = self.battle()
        battle.reposition(self.hero, (0, 2))
        result = run(battle.attack(self.hero, self.orc, self.hero.attack_forms[0]))  # the orc's far away
        self.assertFalse(result.success)
        self.assertEqual(battle.move_start(self.hero), (0, 0))
        self.assertEqual(battle._combatant_for(self.hero).movement_used, 0)

    def test_dangerous_ground_only_hurts_once_it_counts(self):
        battle = self.battle(terrain={(0, 1): DANGEROUS})
        health = self.hero.health
        battle.reposition(self.hero, (0, 1))
        battle.reposition(self.hero, (0, 2))
        battle.reposition(self.hero, (0, 1))
        self.assertEqual(self.hero.health, health)
        battle.pass_turn(self.hero)
        self.assertLess(self.hero.health, health)
        self.assertEqual(self.hero.health, health - self.hero.max_health * 0.1)

    def test_ending_the_turn_keeps_where_they_stand(self):
        battle = self.battle()
        battle.reposition(self.hero, (2, 2))
        battle.pass_turn(self.hero)
        self.assertEqual(battle._combatant_for(self.hero).position, (2, 2))
        self.assertIsNone(battle._combatant_for(self.hero).move_anchor)

    def test_not_on_someone_elses_turn_or_someone_else(self):
        battle = self.battle()
        self.assertEqual(battle.reposition_refusal(self.orc, (5, 4)), "not_your_turn")


class Events(unittest.TestCase):
    def test_a_hit_and_a_miss_are_noted(self):
        use_dice(self, d20=15, d100=100)
        hero = make(DemonCharacter, "Hero", attack_limit=3, known_forms=[slash(range=1)])
        orc = make(DemonEnemy, "Orc", dexterity=0)
        battle = tactics([hero], [orc], {hero: (0, 0), orc: (0, 1)}, first=hero)
        battle.events.clear()
        run(battle.attack(hero, orc, hero.attack_forms[0], element=None))
        [event] = [e for e in battle.events if e["who"] is orc]
        self.assertEqual((event["kind"], event["label"]), ("damage", "BASIC"))
        self.assertLess(event["amount"], 0)

        use_dice(self, d20=-20, d100=100)  # a natural 1: a sure miss
        battle.events.clear()
        run(battle.attack(hero, orc, hero.attack_forms[0]))
        self.assertIn("miss", [e["kind"] for e in battle.events if e["who"] is orc])


if __name__ == "__main__":
    unittest.main()
