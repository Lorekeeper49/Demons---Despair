"""A character's own Actions: made in the Action creator or imported from a JSON file, the dictionary
copied onto that one character (like an Action written out in a demon type's file)."""
import copy
import json
import pickle
import tempfile
import unittest
from pathlib import Path

import tests.support  # noqa: F401  (keeps the real save and party file out of it)
from tests.support import run, strategy, use_dice
import core.store as store
from core.actions import ACTION_POOL, action_from_dict, action_to_dict, check_action_details
from core.characters import add_actions_from_files, character_from_dict
from core.models import CPUEnemy, DemonCharacter, DemonEnemy

STATS = dict(health=40, strength=10, defense=0, speed=6, technique=10, support=10)


def person(species="Human", cls=DemonCharacter, **kw):
    return cls(names={"English": kw.pop("name", species)}, species=species, **{**STATS, **kw})


def blast(**changes):
    return {"name": "Astral Lance", "description": "A spear of starlight.", "cost": 2,
            "available_elements": ["LIGHT"], **changes}


class Making(unittest.TestCase):
    def setUp(self):
        store.characters.clear()

    def test_the_dictionary_is_copied_in(self):
        data = blast(inflict_ailments=[["BURN", 30, "ALL"]])
        hero = person()
        action = hero.add_custom_action(data)
        data["inflict_ailments"][0][1] = 99
        data["name"] = "Changed"
        self.assertEqual(action.name, "Astral Lance")
        self.assertEqual(action.inflict_ailments, [("BURN", 30, "ALL")])
        self.assertIn(action, hero.actions)

    def test_it_belongs_to_that_character_only(self):
        hero, other = person(name="A"), person(name="B")
        hero.add_custom_action(blast())
        self.assertEqual([a.name for a in other.actions], [])
        self.assertNotIn("Astral Lance", ACTION_POOL)
        self.assertTrue(hero.is_custom_action(hero.actions[0]))

    def test_can_equip_defaults_to_its_own_species(self):
        self.assertEqual(person("Origin").add_custom_action(blast()).can_equip, ["Origin"])

    def test_another_species_action_is_refused(self):
        with self.assertRaises(ValueError):
            person().add_custom_action(blast(can_equip=["Dragonborn"]))

    def test_a_ready_made_name_or_a_name_it_has_is_refused(self):
        hero = person()
        with self.assertRaises(ValueError):
            hero.add_custom_action(blast(name=next(iter(ACTION_POOL))))
        hero.add_custom_action(blast())
        with self.assertRaises(ValueError):
            hero.add_custom_action(blast(cost=3))

    def test_bad_fields_are_refused_and_nothing_is_added(self):
        hero = person()
        for bad in (blast(cost=0), blast(available_elements=["BASIC"]), blast(available_elements=[]),
                    blast(inflict_ailments=[["HICCUPS", 30, "ALL"]]), blast(inflict_ailments=[["BURN", 0, "ALL"]]),
                    blast(inflict_ailments=[["BURN", 30, [1]]]), blast(cure_ailments=["HICCUPS"]),
                    blast(target_move=[1, "sideways"]), blast(self_move=["forward", 1]), blast(hits=0),
                    blast(area="target"), blast(area="path", radius=2), blast(name="  "),
                    blast(colour="red"), {"name": "No cost", "description": "", "available_elements": ["FIRE"]},
                    ["not", "an", "object"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                hero.add_custom_action(bad)
        self.assertEqual(hero.actions, [])

    def test_forms_must_be_ones_the_species_can_be_in(self):
        # Names read from forms/ rather than written here, since the form files get renamed.
        origin, dragonborn = person("Origin"), person("Dragonborn")
        traversal, element = origin.possible_form_names()[0], dragonborn.possible_form_names()[0]
        self.assertEqual(origin.add_custom_action(blast(requires_form=traversal)).requires_form, traversal)
        self.assertEqual(dragonborn.add_custom_action(blast(end_form=element)).end_form, element)
        with self.assertRaises(ValueError):
            person("Origin", name="O2").add_custom_action(blast(requires_form=element))
        with self.assertRaises(ValueError):
            person().add_custom_action(blast(requires_form=traversal))  # a Human has no forms

    def test_a_demon_refuses(self):
        demon = person("Demon", cls=CPUEnemy)
        with self.assertRaises(ValueError):
            demon.add_custom_action(blast())

    def test_editing_replaces_it_in_place(self):
        hero = person()
        hero.learn_action(next(iter(hero.equippable_actions())))
        hero.add_custom_action(blast())
        hero.add_custom_action(blast(name="Astral Spear", cost=4), replacing="Astral Lance")
        self.assertEqual([a.name for a in hero.actions][1], "Astral Spear")
        self.assertEqual(hero.actions[1].cost, 4)
        with self.assertRaises(ValueError):  # a ready-made one isn't edited this way
            hero.add_custom_action(blast(name="Other"), replacing=hero.actions[0].name)

    def test_it_saves_and_survives_the_json_round_trip(self):
        hero = person()
        hero.add_custom_action(blast(inflict_ailments=[["BURN", 30, [0]]], target_move=[1, "back"]))
        again = pickle.loads(pickle.dumps(hero))
        self.assertEqual(dict(again.actions[0]), dict(hero.actions[0]))
        back = character_from_dict(json.loads(json.dumps(hero.to_dict())))
        self.assertEqual(back.actions[0].name, "Astral Lance")
        self.assertTrue(back.is_custom_action(back.actions[0]))


class DmLock(unittest.TestCase):
    """The DM's lock on changing a character's Actions from its sheet: a saved setting the sheets read
    (desktop/actions_editor.py, mobile/screens/sheet.py), which only the DM Operator changes."""

    def setUp(self):
        store.characters.clear()

    def test_unlocked_by_default_and_the_dm_toggles_it(self):
        hero = person()
        self.assertFalse(hero.actions_locked)
        hero.set_actions_locked(True)
        self.assertTrue(hero.actions_locked)
        self.assertTrue(pickle.loads(pickle.dumps(hero)).actions_locked)
        hero.set_actions_locked(False)
        self.assertFalse(hero.actions_locked)

    def test_an_old_save_comes_back_unlocked(self):
        state = dict(person().__dict__)
        del state["actions_locked"]
        old = DemonCharacter.__new__(DemonCharacter)
        old.__setstate__(state)
        self.assertFalse(old.actions_locked)

    def test_it_is_not_exported(self):  # like locked_tabs: a DM setting, not part of the character
        hero = person()
        hero.set_actions_locked(True)
        self.assertNotIn("actions_locked", hero.to_dict())
        self.assertFalse(character_from_dict(hero.to_dict()).actions_locked)


class Importing(unittest.TestCase):
    def setUp(self):
        store.characters.clear()
        self.folder = Path(tempfile.mkdtemp(prefix="dnd_action_import_"))

    def write(self, name, data) -> Path:
        path = self.folder / name
        path.write_text(json.dumps(data) if not isinstance(data, str) else data, encoding="utf-8")
        return path

    def test_a_file_of_one_and_a_file_of_several(self):
        hero = person()
        added, problems = add_actions_from_files(hero, [
            self.write("one.json", blast()),
            self.write("two.json", [blast(name="Moonfall"), blast(name="Comet")]),
        ])
        self.assertEqual((added, problems), (["Astral Lance", "Moonfall", "Comet"], []))

    def test_a_bad_entry_is_skipped_and_named(self):
        hero = person()
        added, problems = add_actions_from_files(hero, [
            self.write("mixed.json", [blast(), blast(name="Bad", cost=0)]),
            self.write("broken.json", "{ not json"),
        ])
        self.assertEqual(added, ["Astral Lance"])
        self.assertEqual(len(problems), 2)
        self.assertTrue(problems[0].startswith("mixed.json"))
        self.assertTrue(problems[1].startswith("broken.json"))

    def test_the_template_imports(self):
        from core.paths import DATA_DIR
        template = json.loads((Path(DATA_DIR) / "actions" / "template" / "template.json").read_text("utf-8"))
        species = template["can_equip"][0] if template.get("can_equip") else "Human"
        hero = person(species)
        template = {**template, "requires_form": None, "end_form": None}
        added, problems = add_actions_from_files(hero, [self.write("template.json", template)])
        self.assertEqual(problems, [])

    def test_a_ready_made_file_exported_as_a_dict_comes_back_the_same(self):
        for action in ACTION_POOL.values():
            self.assertEqual(dict(action_from_dict(action_to_dict(action))), dict(action), action.name)


class Pool(unittest.TestCase):
    def test_every_ready_made_action_passes_the_same_checks(self):
        for action in ACTION_POOL.values():
            check_action_details(copy.deepcopy(action))


class InBattle(unittest.TestCase):
    def test_a_custom_action_is_used_like_any_other(self):
        store.characters.clear()
        hero = person(strength=20)
        hero.add_custom_action(blast(damage_multiplier=2.0, range=10))
        foe = person(cls=DemonEnemy, name="Foe")
        battle = strategy([hero], [foe], first=hero)
        use_dice(self, d20=15, d100=50)
        action = next(a for a in hero.actions if a.name == "Astral Lance")
        result = run(battle.use_action(hero, [foe], action, element="LIGHT"))
        self.assertTrue(result.success, result)
        self.assertLess(foe.health, foe.max_health)


if __name__ == "__main__":
    unittest.main()
