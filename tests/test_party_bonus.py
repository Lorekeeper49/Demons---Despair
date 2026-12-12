"""The DM's party d20 bonus (core.party): every d20 a party member rolls is d20 + the roll's own bonus +
the party's bonus. Enemies never get it, other dice never get it, and natural 1s and 20s stay what
they are. It's saved, and the CPU counts it in its odds."""
import json
import random
import unittest

from tests.support import make, run, slash, strategy
import core.party as party
import core.store as store
from core.battle import Battle
from core.cpu.decide import Mind
from core.models import CPUAlly, CPUEnemy, DemonAlly, DemonCharacter, DemonEnemy, prompt_roll, set_roll_prompt
import core.battle as battle_module
import core.models as models


class Asked:
    """A roll prompt that records what each person was asked to roll, and answers with the natural
    `natural` (so the result is natural + bonus, or -20/50 for a natural 1/20)."""

    def __init__(self, natural=10):
        self.natural, self.calls = natural, []

    async def __call__(self, sides, bonus, name, title_suffix="", describe=None):
        self.calls.append((sides, bonus, name))
        return models.roulette_values(sides, bonus)[self.natural - 1]


class PartyBonus(unittest.TestCase):
    def setUp(self):
        store.characters.clear()
        self.addCleanup(party._state.__setitem__, "d20_bonus", 0)
        self.asked = Asked()
        set_roll_prompt(self.asked)
        self.addCleanup(set_roll_prompt, None)
        # (tests.support's fixed dice replace battle.prompt_roll; this file wants the real one)
        self.addCleanup(setattr, battle_module, "prompt_roll", battle_module.prompt_roll)
        battle_module.prompt_roll = prompt_roll
        party.set_party_d20_bonus(3)

    def test_every_party_member_adds_it_to_a_d20(self):
        hero, friend = make(DemonCharacter, "Hero"), make(DemonAlly, "Friend")
        self.assertEqual(run(prompt_roll(20, 2, hero, friend)), [15, 15])  # natural 10 + 2 + 3
        self.assertEqual([bonus for _, bonus, _ in self.asked.calls], [5, 5])

    def test_enemies_never_get_it(self):
        orc = make(DemonEnemy, "Orc")
        self.assertEqual(run(prompt_roll(20, 2, orc)), [12])

    def test_only_d20s(self):
        hero = make(DemonCharacter, "Hero")
        self.assertEqual(run(prompt_roll(100, 0, hero)), [10])

    def test_natural_ones_and_twenties_stay_what_they_are(self):
        hero = make(DemonCharacter, "Hero")
        self.asked.natural = 1
        self.assertEqual(run(prompt_roll(20, 2, hero)), [-20])
        self.asked.natural = 20
        self.assertEqual(run(prompt_roll(20, 2, hero)), [50])

    def test_a_cpu_party_member_gets_it_too(self):
        ally = make(CPUAlly, "Ally")
        random.seed(1)
        rolls = run(prompt_roll(20, 0, ally)) + [x for _ in range(200) for x in run(prompt_roll(20, 0, ally))]
        self.assertEqual(set(rolls) - {-20, 50}, set(range(5, 23)))  # 2..19, each + 3

    def test_a_negative_one_is_a_penalty(self):
        party.set_party_d20_bonus(-4)
        self.assertEqual(run(prompt_roll(20, 0, make(DemonCharacter, "Hero"))), [6])

    def test_it_reaches_every_d20_in_battle(self):
        hero = make(DemonCharacter, "Hero", known_forms=[slash(bonus=1)], strength=60)  # Strength adds nothing
        orc = make(DemonEnemy, "Orc", health=500)
        battle = Battle(battle_module.BattleType.STRATEGY, [hero], [orc])
        run(battle.start())  # initiative: both roll a d20
        initiative = {name: bonus for sides, bonus, name in self.asked.calls if sides == 20}
        self.assertEqual(initiative, {"Hero": hero.initiative_bonus + 3, "Orc": orc.initiative_bonus})
        battle.turn_index = next(i for i, c in enumerate(battle.turn_order) if c.character is hero)
        battle._begin_turn(battle.current)
        self.asked.calls.clear()
        run(battle.attack(hero, orc, hero.known_forms[0]))
        self.assertEqual(self.asked.calls[0][:2], (20, 1 + 3))  # the form's bonus + the party's

    def test_it_is_saved_and_checked(self):
        party.set_party_d20_bonus(5)
        self.assertEqual(json.loads(party._PARTY_FILE.read_text(encoding="utf-8")), {"d20_bonus": 5})
        self.assertEqual(party.party_d20_bonus(), 5)
        for bad in (1.5, "2", True, None):
            with self.assertRaises(ValueError):
                party.set_party_d20_bonus(bad)
        self.assertEqual(party.party_d20_bonus(), 5)

    def test_the_cpu_counts_it_in_its_odds(self):
        ally, foe = make(CPUAlly, "Ally", level=8), make(CPUEnemy, "Foe", level=8, dexterity=14)
        battle = strategy([ally], [foe], first=ally)
        with_bonus = Mind(battle, ally)._raw_odds(foe)
        party.set_party_d20_bonus(0)
        self.assertGreater(with_bonus, Mind(battle, ally)._raw_odds(foe))
        party.set_party_d20_bonus(3)
        enemy_odds = Mind(battle, foe)._raw_odds(ally)
        party.set_party_d20_bonus(0)
        self.assertEqual(enemy_odds, Mind(battle, foe)._raw_odds(ally))


if __name__ == "__main__":
    unittest.main()
