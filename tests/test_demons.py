"""Demons: a CPU-only species whose only attacks are its demon type's light one (one attack) and strong one
(two attacks), loaded from demons/, and which uses Actions no other species can learn."""
import asyncio
import json
import pickle
import random
import tempfile
import unittest
from pathlib import Path

from tests.support import choice, make, run, strategy, tactics, use_dice
import core.store as store
from core.actions import ACTION_POOL, filter_actions
from core.attack_forms import ATTACK_FORM_POOL
from core.battle import Battle, BattleType
from core.characters import battle_copy
from core.demons import (
    DEFAULT_DEMON_TYPE, DEMON_TYPES, LIGHT_DEFAULTS, STRONG_DEFAULTS, demon_type_from_dict, find_demon_type,
    load_demon_types,
)
from core.models import CPUAlly, CPUEnemy, DemonAlly, DemonCharacter, DemonEnemy, character_from_dict
from core.shapeshifts import canonical_shapeshift
from core.species import find_species


def demon(cls=CPUEnemy, name="Demon", **kw):
    return make(cls, name, species="Demon", **{"known_forms": [], "attack_limit": 2, **kw})


class Types(unittest.TestCase):
    def test_the_pool_loads_with_the_default_type(self):
        self.assertIn(DEFAULT_DEMON_TYPE, DEMON_TYPES)
        self.assertGreaterEqual(len(DEMON_TYPES), 2)

    def test_the_default_numbers(self):
        """Light: one attack, x1 damage and support, ranged. Strong: two attacks, x2.5 damage, x0.5
        support, melee."""
        standard = DEMON_TYPES[DEFAULT_DEMON_TYPE]
        self.assertEqual((standard.light.cost, standard.light.damage_multiplier, standard.light.heal_multiplier),
                         (1, 1.0, 1.0))
        self.assertGreater(standard.light.range, 1)
        self.assertEqual((standard.strong.cost, standard.strong.damage_multiplier, standard.strong.heal_multiplier),
                         (2, 2.5, 0.5))
        self.assertEqual(standard.strong.range, 1)
        self.assertEqual((LIGHT_DEFAULTS["cost"], STRONG_DEFAULTS["cost"]), (1, 2))

    def test_every_type_has_its_own_light_and_strong_attacks(self):
        names = set()
        for demon_type in DEMON_TYPES.values():
            self.assertEqual(demon_type.forms, [demon_type.light, demon_type.strong])
            for form in demon_type.forms:
                self.assertEqual(form.can_equip, ["Demon"])
                self.assertNotIn(form.name, names)
                self.assertNotIn(form.name, ATTACK_FORM_POOL)  # nobody learns them
                names.add(form.name)

    def test_a_type_can_change_any_number(self):
        imp = demon_type_from_dict({"name": "X", "light": {"range": 3}, "strong": {"damage_multiplier": 4, "cost": 3}})
        self.assertEqual((imp.light.range, imp.light.cost, imp.light.damage_multiplier), (3, 1, 1.0))
        self.assertEqual((imp.strong.damage_multiplier, imp.strong.cost, imp.strong.range), (4, 3, 1))
        self.assertEqual((imp.light.name, imp.strong.name), ("X Light Attack", "X Strong Attack"))

    def test_find_is_any_case(self):
        self.assertIs(find_demon_type(DEFAULT_DEMON_TYPE.upper()), DEMON_TYPES[DEFAULT_DEMON_TYPE])
        self.assertIsNone(find_demon_type("No Such Demon"))
        self.assertIsNone(find_demon_type(None))

    def test_a_bad_file_is_named(self):
        bad = {
            "broken.json": "{",
            "no_strong.json": json.dumps({"name": "A", "light": {}}),
            "unknown.json": json.dumps({"name": "A", "light": {}, "strong": {}, "wings": 2}),
            "free.json": json.dumps({"name": "A", "light": {"cost": 0}, "strong": {}}),
            "unknown_form_field.json": json.dumps({"name": "A", "light": {"teeth": 3}, "strong": {}}),
            "nameless.json": json.dumps({"light": {}, "strong": {}}),
        }
        for file_name, text in bad.items():
            with self.subTest(file_name), tempfile.TemporaryDirectory() as folder:
                (Path(folder) / file_name).write_text(text, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, file_name):
                    load_demon_types(Path(folder))

    def test_a_name_used_twice_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "a.json").write_text(json.dumps({"name": "A", "light": {"name": "Bite"}, "strong": {}}))
            (Path(folder) / "b.json").write_text(json.dumps({"name": "a", "light": {}, "strong": {}}))
            with self.assertRaisesRegex(ValueError, "b.json"):
                load_demon_types(Path(folder))
            (Path(folder) / "b.json").write_text(json.dumps({"name": "B", "light": {"name": "Bite"}, "strong": {}}))
            with self.assertRaisesRegex(ValueError, "b.json.*Bite"):
                load_demon_types(Path(folder))


class Species(unittest.TestCase):
    def setUp(self):
        store.characters.clear()

    def test_registered_cpu_only_and_unshapeshiftable(self):
        species = find_species("demons")
        self.assertEqual(species.name, "Demon")
        self.assertTrue(species.cpu_only and species.exclusive_actions and species.uses_demon_types)
        self.assertIsNone(species.form_pool)
        self.assertIsNone(canonical_shapeshift("Demon"))

    def test_only_a_cpu_can_be_one(self):
        for cls in (DemonCharacter, DemonAlly, DemonEnemy):
            with self.subTest(cls=cls.__name__), self.assertRaisesRegex(ValueError, "CPU"):
                demon(cls)
        for cls in (CPUEnemy, CPUAlly):
            self.assertEqual(demon(cls).species, "Demon")
        self.assertEqual(len(store.characters), 2)  # the refused ones were never registered

    def test_it_gets_the_default_type_and_only_its_two_attacks(self):
        d = demon()
        self.assertEqual(d.demon_type, DEFAULT_DEMON_TYPE)
        self.assertEqual(d.known_forms, [])
        self.assertEqual(d.attack_forms, DEMON_TYPES[DEFAULT_DEMON_TYPE].forms)

    def test_choosing_a_type(self):
        other = next(name for name in DEMON_TYPES if name != DEFAULT_DEMON_TYPE)
        d = demon(demon_type=other.lower())
        self.assertEqual(d.demon_type, other)
        self.assertEqual(d.attack_forms, DEMON_TYPES[other].forms)
        d.set_demon_type(DEFAULT_DEMON_TYPE)
        self.assertEqual(d.attack_forms, DEMON_TYPES[DEFAULT_DEMON_TYPE].forms)
        with self.assertRaises(ValueError):
            d.set_demon_type("No Such Demon")
        with self.assertRaises(ValueError):
            demon(demon_type="No Such Demon")

    def test_no_other_forms(self):
        with self.assertRaisesRegex(ValueError, "Bare Hands"):
            demon(known_forms=[ATTACK_FORM_POOL["Bare Hands"]])
        d = demon()
        with self.assertRaises(ValueError):
            d.learn_form("Bare Hands")

    def test_only_a_demon_has_a_demon_type(self):
        with self.assertRaisesRegex(ValueError, "only a Demon"):
            make(DemonCharacter, "Human", demon_type=DEFAULT_DEMON_TYPE)
        human = make(CPUEnemy, "Human")
        with self.assertRaises(ValueError):
            human.set_demon_type(DEFAULT_DEMON_TYPE)
        self.assertIsNone(human.demon_type)
        self.assertIsNone(human.current_demon_type)


class Actions(unittest.TestCase):
    def setUp(self):
        store.characters.clear()

    def test_there_are_demon_only_actions(self):
        mine = filter_actions(species=["Demon"])
        self.assertGreaterEqual(len(mine), 25)
        self.assertTrue(all(a.can_equip == ["Demon"] for a in mine.values()))
        self.assertEqual(max(a.damage_multiplier for a in mine.values()), 5.0)

    def test_demons_and_everyone_else_never_share_one(self):
        d = demon()
        self.assertEqual(set(d.equippable_actions()), set(filter_actions(species=["Demon"])))
        for species in ("Human", "Origin", "Puppeteer"):
            character = make(CPUEnemy, species, species=species, known_forms=[])
            self.assertFalse(set(character.equippable_actions()) & set(d.equippable_actions()), species)
        d.learn_action("Hellfire Lash")
        with self.assertRaises(ValueError):
            d.learn_action("Double Cut")  # a Human's
        with self.assertRaises(ValueError):
            make(CPUEnemy, "Human").learn_action("Hellfire Lash")

    def test_not_even_an_action_for_everyone(self):
        """An Action with an empty can_equip is for every species, but not for a Demon."""
        from core.actions import Action
        anyone = Action("For Anyone", "d", 2, available_elements=["FIRE"])
        ACTION_POOL["For Anyone"] = anyone
        self.addCleanup(ACTION_POOL.pop, "For Anyone")
        self.assertIn("For Anyone", make(CPUEnemy, "Human").equippable_actions())
        self.assertNotIn("For Anyone", demon().equippable_actions())
        with self.assertRaisesRegex(ValueError, "For Anyone"):
            demon(actions=[anyone])


class Saves(unittest.TestCase):
    def setUp(self):
        store.characters.clear()

    def test_json_pickle_and_battle_copies_keep_the_type(self):
        other = next(name for name in DEMON_TYPES if name != DEFAULT_DEMON_TYPE)
        d = demon(CPUAlly, demon_type=other)
        d.learn_action("Hellfire Lash")
        again = character_from_dict(d.to_dict())
        self.assertEqual((type(again), again.demon_type, [a.name for a in again.actions]),
                         (CPUAlly, other, ["Hellfire Lash"]))
        self.assertEqual(pickle.loads(pickle.dumps(d)).demon_type, other)
        copy = battle_copy(d, ally=False)
        self.assertEqual((type(copy), copy.demon_type), (CPUEnemy, other))

    def test_an_old_save_gets_no_type(self):
        human = make(CPUEnemy, "Old")
        state = dict(human.__dict__)
        del state["demon_type"]
        old = CPUEnemy.__new__(CPUEnemy)
        old.__setstate__(state)
        self.assertIsNone(old.demon_type)
        self.assertEqual([f.name for f in old.attack_forms], ["Slash"])

    def test_a_type_gone_from_the_folder_is_kept_but_gives_no_attacks(self):
        d = demon()
        state = dict(d.__dict__, demon_type="Forgotten Demon")
        old = CPUEnemy.__new__(CPUEnemy)
        old.__setstate__(state)  # never rejected on load
        self.assertEqual(old.demon_type, "Forgotten Demon")
        self.assertEqual(old.attack_forms, [])


class InBattle(unittest.TestCase):
    def setUp(self):
        store.characters.clear()
        use_dice(self, d20=15, d100=100)

    def test_the_strong_attack_uses_two_attacks(self):
        d = demon(attack_limit=2, strength=10)
        target = make(DemonCharacter, "Target", health=200, defense=0)
        battle = tactics([target], [d], {target: (0, 0), d: (0, 1)})
        light, strong = d.attack_forms
        run(battle.attack(d, target, light))
        self.assertEqual(d.attacks_remaining, 1)
        self.assertEqual(battle.attack_refusal(d, target, strong), "not_enough_attacks")
        battle.next_turn()
        battle.next_turn()
        before = target.health
        result = run(battle.attack(d, target, strong))
        self.assertTrue(result.success and result.hit)
        self.assertEqual(d.attacks_remaining, 0)
        self.assertLess(target.health, before)

    def test_strong_hits_harder_than_light(self):
        damage = {}
        for which in (0, 1):
            store.characters.clear()
            d = demon(attack_limit=2, strength=20)
            target = make(DemonCharacter, "Target", health=500)
            battle = strategy([target], [d])
            form = d.attack_forms[which]
            result = run(battle.attack(d, target, form))
            damage[form.cost] = -result.health_delta
        self.assertGreater(damage[2], damage[1] * 2)

    def test_light_is_ranged_and_strong_melee(self):
        d = demon()
        target = make(DemonCharacter, "Target")
        battle = tactics([target], [d], {target: (0, 0), d: (0, 4)}, cols=8)
        light, strong = d.attack_forms
        self.assertIsNone(battle.attack_refusal(d, target, light))
        self.assertEqual(battle.attack_refusal(d, target, strong), "out_of_range")

    def test_one_attack_a_turn_never_reaches_the_strong_one(self):
        d = demon(attack_limit=1)
        target = make(DemonCharacter, "Target")
        battle = strategy([target], [d])
        self.assertEqual(battle.attack_refusal(d, target, d.attack_forms[1]), "not_enough_attacks")


class CpuDemons(unittest.TestCase):
    """CPU demons of every type, carrying all the demon Actions, against each other: the battles finish
    and they use both attacks."""

    def test_demon_battles(self):
        used = set()
        for tactics_battle in (True, False):
            for seed in range(2):
                with self.subTest(tactics=tactics_battle, seed=seed):
                    battle, used_here = asyncio.run(self.play(tactics_battle, seed))
                    self.assertTrue(battle.is_over())
                    used |= used_here
        self.assertEqual(used, {1, 2}, "the demons never used one of their attacks")

    def test_a_cpu_demon_picks_its_strong_attack_when_it_can(self):
        store.characters.clear()
        d = demon(level=10, strength=20)
        target = make(DemonCharacter, "Target", health=500)
        battle = strategy([target], [d])
        option = choice(battle, d)
        self.assertEqual((option.kind, option.form), ("attack", d.attack_forms[1]))

    async def play(self, tactics_battle: bool, seed: int):
        random.seed(seed)
        store.characters.clear()
        teams = []
        for cls, prefix in ((CPUAlly, "A"), (CPUEnemy, "B")):
            team = []
            for name in DEMON_TYPES:
                d = demon(cls, f"{prefix} {name}", demon_type=name, level=10, health=60, technique=20,
                          known_elements=["FIRE"])
                for action in filter_actions(species=["Demon"]):
                    d.learn_action(action)
                team.append(d)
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
        used = set()
        original = battle.attack

        async def counting(user, target, form, **kw):
            result = await original(user, target, form, **kw)
            if result.success:
                used.add(form.cost)
            return result

        battle.attack = counting
        await battle.start()
        for _ in range(1500):
            if battle.is_over():
                break
            turn = battle.turns_taken
            await battle.take_ai_turn()
            self.assertTrue(battle.turns_taken > turn or battle.is_over(), "a turn got stuck")
        return battle, used


if __name__ == "__main__":
    unittest.main()
