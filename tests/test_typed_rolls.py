"""A number typed into the roll dialog is the natural face of a real die (BATTLE_RULES.md's "Manually"):
it counts as that face's roulette entry, bonus included, with a d20's natural 1/20 as -20/50."""
import unittest

import tests.support  # noqa: F401  (puts src/ on the path)
import asyncio

import core.battle as battle_module
from core import party
from core.battle import Battle, BattleType
from core.models import DemonCharacter, DemonEnemy, prompt_roll, roll_breakdown, roulette_values, set_roll_prompt, \
    typed_roll_result
from core.attack_forms import AttackForm
from core import store
from tests.support import make


class TypedRolls(unittest.TestCase):
    def test_the_bonus_is_added(self):
        self.assertEqual(typed_roll_result(20, 3, 15), 18)
        self.assertEqual(typed_roll_result(6, 3, 2), 5)
        self.assertEqual(typed_roll_result(100, 0, 37), 37)

    def test_a_d20s_natural_1_and_20_are_the_extremes(self):
        self.assertEqual(typed_roll_result(20, 5, 1), -20)
        self.assertEqual(typed_roll_result(20, 5, 20), 50)

    def test_it_matches_the_roulette(self):
        for sides, bonus in ((20, -2), (100, 0), (6, 4)):
            self.assertEqual([typed_roll_result(sides, bonus, n) for n in range(1, sides + 1)],
                             roulette_values(sides, bonus))

    def test_text_and_whole_floats_are_accepted(self):
        self.assertEqual(typed_roll_result(20, 0, "12"), 12)
        self.assertEqual(typed_roll_result(20, 0, 12.0), 12)  # what a NiceGUI number field gives

    def test_nothing_typed_or_not_a_face_is_refused(self):
        for typed in (None, "", "  ", "abc", 0, 21, -3, 4.5):
            with self.subTest(typed=typed), self.assertRaises(ValueError):
                typed_roll_result(20, 0, typed)


class RollBreakdown(unittest.TestCase):
    """Once a roll's in, the prompt shows where its number came from and what it means."""

    def test_each_bonus_is_named(self):
        self.assertEqual(roll_breakdown(20, [("Sword", 2), ("party", 1)], 15), "Natural 12 + 2 (Sword) + 1 (party) = 15")
        self.assertEqual(roll_breakdown(20, [("Maul", -1), ("party", 0)], 9), "Natural 10 - 1 (Maul) = 9")
        self.assertEqual(roll_breakdown(100, [("bonus", 0)], 37), "Natural 37")

    def test_natural_1_and_20(self):
        self.assertIn("counts as 50", roll_breakdown(20, [("Sword", 2)], 50))
        self.assertIn("counts as -20", roll_breakdown(20, [("Sword", 2)], -20))


class Shown(unittest.TestCase):
    """What a battle's rolls hand the prompt to show."""

    def setUp(self):
        store.characters.clear()
        self.shown = []
        self.faces = iter([])

        async def prompt(sides, bonus, name, title_suffix="", *, describe=None):
            value = roulette_values(sides, bonus)[next(self.faces) - 1]
            self.shown.append(describe(value) if describe else None)
            return value

        set_roll_prompt(prompt)
        self.addCleanup(set_roll_prompt, None)
        self.addCleanup(setattr, battle_module, "prompt_roll", battle_module.prompt_roll)
        battle_module.prompt_roll = prompt_roll  # (tests.support fixes the dice; this wants the real thing)
        self.addCleanup(party._state.__setitem__, "d20_bonus", 0)
        party.set_party_d20_bonus(1)

    def test_an_attack_shows_its_bonus_and_its_damage_percentage(self):
        hero = make(DemonCharacter, "Hero", strength=100, attack_limit=3)
        orc = make(DemonEnemy, "Orc", dexterity=0)
        sword = AttackForm("Sword", "", 1, bonus=2, damage_multiplier=1.5)
        battle = Battle(BattleType.STRATEGY, [hero], [orc])
        self.faces = iter([20, 1])  # initiative: Hero 50, Orc -20 (the Orc is a person-run enemy too)
        asyncio.run(battle.start())
        self.shown.clear()
        self.faces = iter([12, 30])
        asyncio.run(battle.attack(hero, orc, sword))
        self.assertEqual(self.shown[0], "Natural 12 + 2 (Sword) + 1 (party) = 15")
        self.assertEqual(self.shown[1], "Natural 30\nCounts as 80% (under 50 gets +50); × 1.5 = 120% of Strength "
                                        "as damage, if it lands")

    def test_a_critical_doubles_it(self):
        hero = make(DemonCharacter, "Hero", strength=100, attack_limit=3)
        orc = make(DemonEnemy, "Orc", dexterity=0)
        battle = Battle(BattleType.STRATEGY, [hero], [orc])
        self.faces = iter([20, 1])
        asyncio.run(battle.start())
        self.shown.clear()
        self.faces = iter([20, 70])
        asyncio.run(battle.attack(hero, orc, AttackForm("Fist", "", 1)))
        self.assertIn("Natural 20", self.shown[0])
        self.assertIn("Counts as 70%, doubled by the critical to 140% of Strength as damage", self.shown[1])


if __name__ == "__main__":
    unittest.main()
