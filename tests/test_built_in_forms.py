"""Weapons built into a species (and Bare Hands, into everyone but a Demon), and a character's own custom forms."""
import json
import pickle
import tempfile
import unittest
from pathlib import Path

import tests.support  # noqa: F401  (keeps the real save out of it)
import core.store as store
from core.attack_forms import ATTACK_FORM_POOL, available_forms, innate_forms, is_custom_form
from core.characters import add_forms_from_files, battle_copy, character_from_dict
from core.models import CPUEnemy, DemonCharacter
from core.species import SPECIES

STATS = dict(health=60, strength=100, defense=0, speed=6, technique=10, support=10)
HUMAN = {"Bare Hands", "Battleaxe", "Spear", "Sword", "Bow", "Whip", "Maul", "Mace"}
HARPOON = {"name": "Harpoon", "description": "On a wire.", "range": 5, "bonus": 2, "damage_multiplier": 1.25,
           "heal_multiplier": 0.5, "melee_damage_multiplier": 1.35}


def person(species="Human", cls=DemonCharacter, **kw):
    if species == "Necrowitch":
        kw.setdefault("secondary_species", "Human")
    return cls(names={"English": kw.pop("name", species)}, species=species, **{**STATS, **kw})


def names(character):
    return [f.name for f in character.attack_forms]


class Case(unittest.TestCase):
    def setUp(self):
        store.characters.clear()


class BuiltIn(Case):
    def test_everyone_but_a_demon_has_bare_hands(self):
        for species in (*SPECIES, "Wolf"):  # (a plain creature too)
            someone = person(species, CPUEnemy if species == "Demon" else DemonCharacter)
            self.assertEqual(names(someone).count("Bare Hands"), species != "Demon", species)
            again = pickle.loads(pickle.dumps(someone))
            self.assertEqual(names(again), names(someone), species)
            self.assertEqual(names(character_from_dict(someone.to_dict())), names(someone), species)

    def test_every_human_has_the_same_weapons_and_no_one_else_does(self):
        self.assertEqual(set(names(person())), HUMAN)
        for species in SPECIES:
            if species != "Human":
                self.assertFalse((HUMAN - {"Bare Hands"}) & {f.name for f in innate_forms(species)}, species)
                self.assertFalse(HUMAN & set(available_forms("weapons", species)), species)

    def test_a_save_from_before_gets_what_it_lacks_and_keeps_its_own_versions(self):
        davis = person()
        state = dict(davis.__dict__)
        mine = pickle.loads(pickle.dumps(ATTACK_FORM_POOL["Sword"]))
        mine.damage_multiplier = 1.2
        state["known_forms"] = [mine]
        davis.__setstate__(state)
        self.assertEqual(set(names(davis)), HUMAN)
        self.assertEqual(davis.known_forms[0].damage_multiplier, 1.2)
        self.assertTrue(is_custom_form(davis.known_forms[0]))

    def test_they_cannot_be_forgotten(self):
        with self.assertRaises(ValueError):
            person().forget_form("Bare Hands")

    def test_they_dont_count_toward_a_necrowitchs_limit(self):
        witch = person("Necrowitch", strength=25)
        self.assertEqual((witch.form_limit, witch.forms_toward_limit), (1, 0))
        witch.add_custom_form(HARPOON)
        with self.assertRaises(ValueError):
            witch.add_custom_form({**HARPOON, "name": "Another"})
        self.assertEqual(names(character_from_dict(witch.to_dict())), names(witch))  # an export comes back
        self.assertEqual(names(person("Necrowitch", strength=5)), ["Bare Hands"])

    def test_a_demon_has_only_its_types_attacks(self):
        demon = person("Demon", CPUEnemy)
        self.assertEqual(demon.attack_forms, demon.current_demon_type.forms)
        self.assertEqual((demon.known_forms, innate_forms("Demon")), ([], []))


class Custom(Case):
    def test_it_belongs_to_that_character_only(self):
        hero, other = person("Puppeteer", name="A"), person("Puppeteer", name="B")
        hero.add_custom_form(HARPOON)
        self.assertEqual(names(hero), ["Bare Hands", "Harpoon"])
        self.assertEqual(names(other), ["Bare Hands"])
        self.assertNotIn("Harpoon", ATTACK_FORM_POOL)
        self.assertEqual(names(battle_copy(hero, ally=True)), names(hero))
        self.assertEqual(names(character_from_dict(hero.to_dict())), names(hero))
        hero.add_custom_form({"name": "Claw", "heal_multiplier": -1.0})  # hurts a teammate, like Scorator's
        hero.forget_form("Claw")
        hero.forget_form("Harpoon")
        self.assertEqual(names(hero), ["Bare Hands"])

    def test_every_species_can_but_a_demon(self):
        for species in SPECIES:
            if species == "Demon":
                with self.assertRaises(ValueError):
                    person("Demon", CPUEnemy).add_custom_form(HARPOON)
            else:
                someone = person(species)
                someone.add_custom_form(HARPOON)
                self.assertIn("Harpoon", names(someone), species)

    def test_its_own_version_of_a_built_in_one(self):
        davis = person()
        before = names(davis)
        davis.add_custom_form({"name": "Sword", "bonus": 3, "damage_multiplier": 1.2})
        self.assertEqual(names(davis), before)
        sword = next(f for f in davis.known_forms if f.name == "Sword")
        self.assertEqual((sword.damage_multiplier, is_custom_form(sword)), (1.2, True))
        davis.forget_form("Sword")  # back to the ordinary one
        sword = next(f for f in davis.known_forms if f.name == "Sword")
        self.assertEqual((sword.damage_multiplier, is_custom_form(sword)), (1.0, False))

    def test_editing(self):
        hero = person()
        hero.add_custom_form(HARPOON)
        hero.add_custom_form({**HARPOON, "name": "Barb", "range": 6}, replacing="Harpoon")
        self.assertEqual((hero.known_forms[-1].name, hero.known_forms[-1].range), ("Barb", 6))
        self.assertNotIn("Harpoon", names(hero))
        hero.add_custom_form({"name": "Sword", "bonus": 9})
        hero.add_custom_form({"name": "Excalibur", "bonus": 9}, replacing="Sword")
        self.assertEqual(set(names(hero)), HUMAN | {"Barb", "Excalibur"})  # the plain Sword is back
        hero.add_custom_form({"name": "Mace", "bonus": 9}, replacing="Excalibur")
        self.assertEqual(sorted(names(hero)), sorted(HUMAN | {"Barb"}))

    def test_bad_ones_are_refused(self):
        hero = person()
        hero.add_custom_form(HARPOON)
        before = names(hero)
        for bad in (HARPOON, {"name": " "}, {"name": "X", "range": 0}, {"name": "X", "range": 1.5}, {"name": "X", "cost": 0},
                    {"name": "X", "bonus": None}, {"name": "X", "melee_damage_multiplier": -1}, {"name": "X", "element": "LAVA"},
                    {"name": "X", "heal_multiplier": float("nan")}, {"name": "X", "wings": 1},
                    {"name": "X", "type": "BATTLE"}, ["X"]):
            with self.assertRaises(ValueError, msg=str(bad)):
                hero.add_custom_form(bad)
        self.assertEqual(names(hero), before)

    def test_importing_files(self):
        hero = person()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "forms.json"
            path.write_text(json.dumps([HARPOON, {"name": ""}]), encoding="utf-8")
            added, problems = add_forms_from_files(hero, [path])
        self.assertEqual((added, len(problems)), (["Harpoon"], 1))
        self.assertIn("Harpoon", names(hero))


if __name__ == "__main__":
    unittest.main()
