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
from core.constants import ALL_SKILLS
from core.demons import (
    DEFAULT_DEMON_TYPE, DEMON_TYPES, EXP_FIELDS, LIGHT_DEFAULTS, STAT_DEFAULTS, STAT_FIELDS, STRONG_DEFAULTS,
    demon_type_from_dict, find_demon_type, load_demon_types,
)
from core.paths import DATA_DIR
from core.models import CPUAlly, CPUEnemy, DemonAlly, DemonCharacter, DemonEnemy, character_from_dict
from core.shapeshifts import canonical_shapeshift
from core.species import find_species


def demon(cls=CPUEnemy, name="Demon", **kw):
    return make(cls, name, species="Demon", **{"known_forms": [], **kw})


def with_type(test: unittest.TestCase, name: str, **data) -> str:
    """Add a demon type (built like one from demons/) for this test only, so the tests don't lean on
    the placeholder types in the folder."""
    DEMON_TYPES[name] = demon_type_from_dict({"name": name, "light": {}, "strong": {}, **data})
    test.addCleanup(DEMON_TYPES.pop, name, None)
    return name


def saved_copy(character):
    """The character as the next load of the save would have it."""
    return pickle.loads(pickle.dumps(character))


def own_action(name: str, **kw) -> dict:
    return {"name": name, "description": "d", "cost": 2, "available_elements": ["FIRE"], **kw}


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
        self.assertEqual(imp.dimensions, (1, 1, 1))  # no size: an ordinary character's
        self.assertEqual(demon_type_from_dict({"name": "Y", "size": 3, "light": {}, "strong": {}}).dimensions, (3, 3, 3))
        self.assertEqual(demon_type_from_dict({"name": "Z", "size": {"x": 1, "y": 2, "z": 4},
                                               "light": {}, "strong": {}}).dimensions, (1, 2, 4))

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
            "flat.json": json.dumps({"name": "A", "size": {"x": 2, "y": 2, "z": 0}, "light": {}, "strong": {}}),
            "shapeless.json": json.dumps({"name": "A", "size": "big", "light": {}, "strong": {}}),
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


class TypeActions(unittest.TestCase):
    def test_none_listed_is_none(self):
        self.assertEqual(demon_type_from_dict({"name": "X", "light": {}, "strong": {}}).actions, ())

    def test_by_name_by_file_or_written_out(self):
        listed = demon_type_from_dict({"name": "X", "light": {}, "strong": {}, "actions": [
            "Hellfire Lash", "frozen_hell.json", "actions/hellstep.json", "torment",
            own_action("Imp Trick", description="only X has it"),
        ]})
        names = [a.name for a in listed.actions]
        self.assertEqual(names[:3], ["Hellfire Lash", "Frozen Hell", "Hellstep"])
        self.assertEqual(names[3].lower(), "torment")
        self.assertIs(listed.actions[0], ACTION_POOL["Hellfire Lash"])
        trick = listed.actions[4]
        self.assertEqual((trick.name, trick.description, trick.can_equip), ("Imp Trick", "only X has it", ["Demon"]))
        self.assertEqual(listed.own_actions, {"Imp Trick"})
        self.assertNotIn("Imp Trick", ACTION_POOL)  # nobody else gets it

    def test_bad_ones_are_refused(self):
        bad = {
            "No Such Action": "no Action called",
            "no_such_file.json": "no file",
            "../demons/imp.json": "no file",
            "Double Cut": "isn't a Demon Action",  # a Human's
            "double_cut.json": "isn't a Demon Action",
        }
        for entry, message in bad.items():
            with self.subTest(entry), self.assertRaisesRegex(ValueError, message):
                demon_type_from_dict({"name": "X", "light": {}, "strong": {}, "actions": [entry]})
        for actions, message in (
            ("Hellfire Lash", "must be a list"),
            ([3], "an Action's name"),
            (["Hellfire Lash", "hellfire_lash.json"], "twice"),
            ([own_action("Hellfire Lash")], "already an Action called"),
            ([own_action("Trick", can_equip=["Human"])], "has to be a Demon one"),
            ([own_action("Trick", cost=0)], "action 1"),
            ([{"name": "Trick"}], "action 1"),  # missing description/cost
            ([own_action("Trick", teeth=3)], "action 1"),
            # written-out Actions get the same checks as actions/ files (no test watches them)
            ([own_action("Trick", cure_ailments=[["POISON", 90, "ALL"]])], "list of ailment names"),
            ([own_action("Trick", cure_ailments=["ITCHY"])], "isn't an ailment"),
            ([own_action("Trick", inflict_ailments=[["POISON", 150, "ALL"]])], "chance"),
        ):
            with self.subTest(actions), self.assertRaisesRegex(ValueError, message):
                demon_type_from_dict({"name": "X", "light": {}, "strong": {}, "actions": actions})

    def test_two_types_can_share_an_action_but_not_write_out_one_of_the_same_name(self):
        with tempfile.TemporaryDirectory() as folder:
            for letter in "AB":
                (Path(folder) / f"{letter}.json").write_text(json.dumps({
                    "name": letter, "light": {"name": f"{letter} light"}, "strong": {"name": f"{letter} strong"},
                    "actions": ["Hellfire Lash", own_action(f"{letter} Trick")],
                }))
            types = load_demon_types(Path(folder))
            self.assertEqual([a.name for a in types["B"].actions], ["Hellfire Lash", "B Trick"])
            (Path(folder) / "B.json").write_text(json.dumps({
                "name": "B", "light": {"name": "B light"}, "strong": {"name": "B strong"},
                "actions": [own_action("A Trick")],
            }))
            with self.assertRaisesRegex(ValueError, "B.json.*A Trick"):
                load_demon_types(Path(folder))

    def test_every_type_in_the_folder_has_only_demon_actions(self):
        for demon_type in DEMON_TYPES.values():
            for action in demon_type.actions:
                self.assertIn("Demon", action.can_equip, (demon_type.name, action.name))


class TypeStats(unittest.TestCase):
    """Every demon of a type has the type's stats (a character's, minus exp: demons don't level up)."""

    def setUp(self):
        store.characters.clear()

    full = {
        "stats": {"health": 45, "strength": 14, "defense": 2, "speed": 4.5, "technique": 12, "support": 6},
        "ability_scores": {"vigor": 16, "dexterity": 8, "constitution": 15, "intelligence": 5, "wisdom": 7,
                           "charisma": 3},
        "skills": {"Athletics": 2, "Arcana": 1},
        "proficiency_bonus": 3, "initiative_bonus": -1, "attack_limit": 2,
        "known_elements": ["FIRE", "DARK"], "element_affinities": {"FIRE": "absorb", "LIGHT": "weak"},
        "control_cost": None, "puppet_difficulty": 18,
    }

    def test_left_out_is_a_new_characters(self):
        stats = demon_type_from_dict({"name": "X", "light": {}, "strong": {}}).stats
        self.assertEqual(set(stats), set(STAT_FIELDS))
        self.assertEqual((stats["max_health"], stats["strength"], stats["defense"], stats["speed"]), (20, 10, 0, 6.0))
        self.assertEqual(set(stats["proficencies"].values()), {0})
        self.assertEqual((stats["attack_limit"], stats["known_elements"], stats["element_affinities"]), (1, [], {}))
        partial = demon_type_from_dict({"name": "X", "light": {}, "strong": {}, "stats": {"health": 99}}).stats
        self.assertEqual((partial["max_health"], partial["strength"]), (99, 10))

    def test_every_demon_of_the_type_has_them(self):
        name = with_type(self, "Test Ogre", **self.full)
        d = demon(demon_type=name, health=5, strength=99, attack_limit=7, known_elements=["ICE"])  # all replaced
        expected = {
            "max_health": 45, "health": 45, "strength": 14, "defense": 2, "speed": 4.5, "technique": 12, "support": 6,
            "vigor": 16, "dexterity": 8, "constitution": 15, "intelligence": 5, "wisdom": 7, "charisma": 3,
            "proficency_bonus": 3, "initiative_bonus": -1, "attack_limit": 2, "known_elements": ["FIRE", "DARK"],
            "element_affinities": {"FIRE": "absorb", "LIGHT": "weak"}, "control_cost": None, "puppet_difficulty": 18,
        }
        self.assertEqual({k: getattr(d, k) for k in expected}, expected)
        self.assertEqual((d.proficencies["Athletics"], d.proficencies["Ethereal"], d.proficencies["Stealth"]), (2, 1, 0))
        self.assertEqual(d.get_skill_bonus("Athletics"), 3 + 2 * 3)
        self.assertEqual(d.affinity_to("FIRE"), "absorb")
        self.assertTrue(all(getattr(d, f) == 0 for f in EXP_FIELDS))
        d.proficencies["Stealth"] = 5  # even mutated in place, it's its own copy
        self.assertEqual(DEMON_TYPES[name].stats["proficencies"]["Stealth"], 0)

    def test_they_cant_be_changed_on_the_demon(self):
        d = demon(demon_type=with_type(self, "Test Ogre", **self.full))
        for field, value in (("strength", 1), ("max_health", 1), ("attack_limit", 3), ("strength_exp", 4),
                             ("proficencies", {}), ("control_cost", 1), ("known_elements", [])):
            with self.subTest(field), self.assertRaisesRegex(ValueError, "Test Ogre"):
                setattr(d, field, value)
        with self.assertRaisesRegex(ValueError, "demon type"):
            d.set_known_elements(["ICE"])
        self.assertEqual((d.strength, d.attack_limit), (14, 2))
        d.health = 10  # its current health is its own
        d.CPU_diff = 5
        self.assertEqual((d.health, d.CPU_diff), (10, 5))
        human = make(CPUEnemy, "Human")
        human.strength = 1  # only demons are held to their type
        self.assertEqual(human.strength, 1)

    def test_no_levelling_up(self):
        d = demon(demon_type=with_type(self, "Test Ogre", **self.full))
        d.increase_stat("technique", 1000)
        self.assertEqual((d.technique, d.technique_exp), (12, 0))

    def test_a_new_type_is_a_fresh_body(self):
        d = demon(demon_type=with_type(self, "Test Ogre", **self.full))
        d.health = 10
        d.set_demon_type(DEFAULT_DEMON_TYPE)
        standard = DEMON_TYPES[DEFAULT_DEMON_TYPE].stats
        self.assertEqual((d.max_health, d.health, d.strength), (standard["max_health"],) * 2 + (standard["strength"],))
        self.assertEqual(saved_copy(d).strength, standard["strength"])

    def test_editing_the_type_reaches_saved_demons_keeping_their_health(self):
        name = with_type(self, "Test Ogre", **self.full)
        d = demon(demon_type=name)
        d.health = 30
        with_type(self, name, **{**self.full, "stats": {**self.full["stats"], "health": 80, "strength": 3}})
        again = saved_copy(d)
        self.assertEqual((again.max_health, again.health, again.strength), (80, 30, 3))
        with_type(self, name, **{**self.full, "stats": {**self.full["stats"], "health": 12}})
        self.assertEqual(saved_copy(d).health, 12)  # never more than its new max
        copy = battle_copy(d, ally=True)
        self.assertEqual((copy.max_health, copy.strength), (12, 14))

    def test_bad_stats_are_refused(self):
        for extra, message in (
            ({"stats": {"health": 0}}, "health"),
            ({"stats": {"strength": "ten"}}, "strength"),
            ({"stats": {"strength": 1.5}}, "strength"),
            ({"stats": {"defense": -1}}, "defense"),
            ({"stats": {"luck": 3}}, "luck"),
            ({"stats": [1, 2]}, "stats"),
            ({"ability_scores": {"strength": 10}}, "strength"),
            ({"skills": {"Juggling": 1}}, "Juggling"),
            ({"skills": {"Stealth": -2}}, "Stealth"),  # -1 (incompetent) and 0.5 (half) are ranks; -2 isn't
            ({"skills": {"Stealth": 0.25}}, "Stealth"),
            ({"attack_limit": 0}, "attack_limit"),
            ({"proficiency_bonus": True}, "proficiency_bonus"),
            ({"known_elements": ["FIRE", "ICE", "DARK", "WIND"]}, "at most"),
            ({"known_elements": ["LAVA"]}, "LAVA"),
            ({"known_elements": "FIRE"}, "known_elements"),
            ({"element_affinities": {"FIRE": "loves"}}, "loves"),
            ({"control_cost": -1}, "control_cost"),
            ({"puppet_difficulty": "hard"}, "puppet_difficulty"),
            ({"health_exp": 3}, "health_exp"),  # demons have no exp
        ):
            with self.subTest(extra), self.assertRaisesRegex(ValueError, message):
                demon_type_from_dict({"name": "X", "light": {}, "strong": {}, **extra})
        ok = demon_type_from_dict({"name": "X", "light": {}, "strong": {}, "stats": {"speed": 7.5},
                                   "known_elements": ["BASIC", "FIRE"], "initiative_bonus": -2})
        self.assertEqual((ok.stats["speed"], ok.stats["known_elements"], ok.stats["initiative_bonus"]), (7.5, ["FIRE"], -2))

    def test_the_template_has_every_field_and_loads(self):
        path = Path(DATA_DIR) / "demons" / "template" / "template.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertTrue(set(STAT_DEFAULTS) | {"name", "description", "size", "light", "strong", "actions"} <= set(data))
        self.assertEqual(set(data["skills"]), set(ALL_SKILLS))
        template = demon_type_from_dict(data)
        self.assertEqual(len(template.actions), 3)
        self.assertEqual(len(template.own_actions), 1)
        self.assertNotIn(template.name, DEMON_TYPES)  # template/ isn't loaded as a type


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

    def test_a_demon_has_exactly_its_types_actions(self):
        name = with_type(self, "Test Demon", actions=["Hellfire Lash", own_action("Test Trick")])
        d = demon(demon_type=name, actions=[ACTION_POOL["Torment"]])  # anything passed is replaced
        self.assertEqual([a.name for a in d.actions], ["Hellfire Lash", "Test Trick"])
        self.assertIsNot(d.actions[0], ACTION_POOL["Hellfire Lash"])  # its own copy
        self.assertEqual(demon(name="Plain").actions, list(DEMON_TYPES[DEFAULT_DEMON_TYPE].actions))
        d.set_demon_type(DEFAULT_DEMON_TYPE)
        self.assertEqual([a.name for a in d.actions], [a.name for a in DEMON_TYPES[DEFAULT_DEMON_TYPE].actions])
        d.set_demon_type(name)
        self.assertEqual([a.name for a in d.actions], ["Hellfire Lash", "Test Trick"])

    def test_nothing_to_learn_or_forget(self):
        name = with_type(self, "Test Demon", actions=["Hellfire Lash"])
        d = demon(demon_type=name)
        self.assertEqual(d.equippable_actions(), {})
        for change in (d.learn_action, d.forget_action):
            with self.assertRaisesRegex(ValueError, "demon type"):
                change("Hellfire Lash")
        self.assertEqual([a.name for a in d.actions], ["Hellfire Lash"])

    def test_no_one_else_gets_demon_actions(self):
        for species in ("Human", "Origin", "Puppeteer"):
            character = make(CPUEnemy, species, species=species, known_forms=[])
            self.assertFalse(set(character.equippable_actions()) & set(filter_actions(species=["Demon"])), species)
        with self.assertRaises(ValueError):
            make(CPUEnemy, "Human").learn_action("Hellfire Lash")

    def test_editing_the_type_changes_saved_demons(self):
        name = with_type(self, "Test Demon", actions=["Hellfire Lash"])
        d = demon(demon_type=name)
        with_type(self, name, actions=["Torment", own_action("Test Trick")])  # its file edited
        again = pickle.loads(pickle.dumps(d))
        self.assertEqual([a.name for a in again.actions], ["Torment", "Test Trick"])


class Saves(unittest.TestCase):
    def setUp(self):
        store.characters.clear()

    def test_json_pickle_and_battle_copies_keep_the_type(self):
        other = with_type(self, "Test Demon", actions=["Hellfire Lash"])
        d = demon(CPUAlly, demon_type=other)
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
        d = demon(demon_type=with_type(self, "Test Fighter", attack_limit=2, stats={"strength": 10}))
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
            d = demon(demon_type=with_type(self, "Test Fighter", attack_limit=2, stats={"strength": 20}))
            target = make(DemonCharacter, "Target", health=500)
            battle = strategy([target], [d])
            form = d.attack_forms[which]
            result = run(battle.attack(d, target, form))
            damage[form.cost] = -result.health_delta
        self.assertGreater(damage[2], damage[1] * 2)

    def test_light_is_ranged_and_strong_melee(self):
        d = demon(demon_type=with_type(self, "Test Fighter", attack_limit=2))
        target = make(DemonCharacter, "Target")
        battle = tactics([target], [d], {target: (0, 0), d: (0, 4)}, cols=8)
        light, strong = d.attack_forms
        self.assertIsNone(battle.attack_refusal(d, target, light))
        self.assertEqual(battle.attack_refusal(d, target, strong), "out_of_range")

    def test_its_body_is_its_types_size(self):
        big = with_type(self, "Test Giant", size={"x": 2, "y": 3, "z": 4})
        d = demon(demon_type=big)
        self.assertEqual(Battle.size_of(d), DEMON_TYPES[big].dimensions)
        d.set_demon_type(DEFAULT_DEMON_TYPE)
        self.assertEqual(Battle.size_of(d), DEMON_TYPES[DEFAULT_DEMON_TYPE].dimensions)
        self.assertEqual(Battle.size_of(make(CPUEnemy, "Human")), (1, 1, 1))

    def test_a_big_demon_needs_room_and_reaches_from_its_whole_body(self):
        from core.grid import Grid, SquareType
        brute = demon(demon_type=with_type(self, "Test Brute", size=2, attack_limit=2))  # 2x2x2
        target = make(DemonCharacter, "Target", health=200)
        setup = Battle(BattleType.TACTICS, [target], [brute], grid=Grid(rows=6, cols=6, default=SquareType.DEFAULT))
        with self.assertRaises(ValueError):
            setup.place(brute, (0, 5), facing="down")  # half of it would be off the map
        setup.place(target, (0, 3))
        with self.assertRaises(ValueError):
            setup.place(brute, (0, 2), facing="down")  # its body would overlap the target

        battle = tactics([target], [brute], {target: (0, 3), brute: (0, 1)}, first=brute)  # covers (0..1, 1..2)
        self.assertIsNone(battle.attack_refusal(brute, target, brute.attack_forms[1]))  # melee, from its edge
        far = tactics([target], [brute], {target: (0, 5), brute: (0, 1)}, first=brute)
        self.assertEqual(far.attack_refusal(brute, target, brute.attack_forms[1]), "out_of_range")

    def test_one_attack_a_turn_never_reaches_the_strong_one(self):
        d = demon(demon_type=with_type(self, "Test Slow", attack_limit=1))
        target = make(DemonCharacter, "Target")
        battle = strategy([target], [d])
        self.assertEqual(battle.attack_refusal(d, target, d.attack_forms[1]), "not_enough_attacks")


class CpuDemons(unittest.TestCase):
    """CPU demons of every type (plus one whose type lists all the demon Actions) against each other:
    the battles finish and they use both attacks."""

    def test_demon_battles(self):
        with_type(self, "Test Demon", actions=list(filter_actions(species=["Demon"])), attack_limit=2,
                  stats={"health": 60, "technique": 20}, known_elements=["FIRE"])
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
        d = demon(level=10, demon_type=with_type(self, "Test Fighter", attack_limit=2, stats={"strength": 20}))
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
                d = demon(cls, f"{prefix} {name}", demon_type=name, level=10)
                team.append(d)
            teams.append(team)
        allies, enemies = teams
        if tactics_battle:
            from core.grid import Grid, SquareType
            battle = Battle(BattleType.TACTICS, allies, enemies, grid=Grid(rows=12, cols=12, default=SquareType.DEFAULT))
            for team, columns, facing in ((allies, range(12), "right"), (enemies, range(11, -1, -1), "left")):
                for character in team:  # each where its whole body fits, from its own edge of the map
                    spot = next((r, c) for c in columns for r in range(12)
                                if battle._body_refusal(character, (r, c), facing=facing) is None)
                    battle.place(character, spot, facing=facing)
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
