"""Custom skill bonuses (an extra on top of ability + proficiency, e.g. a feat), exporting characters
to JSON files that Import reads back, deleting them from the roster, and the Experience tab's
awarded exp."""
import json
import pickle
import tempfile
import unittest
from pathlib import Path

import tests.support  # noqa: F401  (keeps the real save and party file out of it)
import core.store as store
from core.characters import character_from_dict, export_character, export_roster
from core.constants import ALL_SKILLS
from core.models import CPUEnemy, DemonAlly, DemonCharacter


STATS = dict(health=40, strength=10, defense=0, speed=6, technique=10, support=10)


def hero(**kw):
    kw.setdefault("names", {"English": "Astaris"})
    kw.setdefault("wisdom", 17)
    kw.setdefault("proficiency_bonus", 3)
    return DemonCharacter(species="Human", **{**STATS, **kw})


class SkillBonuses(unittest.TestCase):
    def setUp(self):
        store.characters.clear()

    def test_the_bonus_adds_on_top_of_ability_and_proficiency(self):
        astaris = hero(proficencies={"Perception": 2}, skill_bonuses={"Perception": 5})
        self.assertEqual(astaris.get_skill_bonus("Perception"), 3 + 6 + 5)
        self.assertEqual(astaris.get_skill_bonus("Insight"), 3)            # no bonus elsewhere

    def test_every_skill_is_held_and_defaults_to_zero(self):
        plain = hero()
        self.assertEqual(set(plain.skill_bonuses), set(ALL_SKILLS))
        self.assertTrue(all(v == 0 for v in plain.skill_bonuses.values()))

    def test_arcana_is_an_alias_for_ethereal(self):
        self.assertEqual(hero(skill_bonuses={"Arcana": 2}).skill_bonuses["Ethereal"], 2)

    def test_bad_input_is_refused_on_creation(self):
        for bad in ({"Juggling": 1}, {"Perception": 1.5}, {"Perception": True}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                hero(skill_bonuses=bad)

    def test_negative_bonuses_are_allowed(self):
        self.assertEqual(hero(skill_bonuses={"Stealth": -2}).get_skill_bonus("Stealth"), -2)

    def test_assigning_a_fresh_dict_saves_it(self):
        astaris = hero()
        astaris.skill_bonuses = {**astaris.skill_bonuses, "Perception": 5}
        reloaded = pickle.loads(pickle.dumps(astaris))
        self.assertEqual(reloaded.skill_bonuses["Perception"], 5)

    def test_an_old_save_without_the_field_gets_zeros(self):
        astaris = hero()
        state = dict(astaris.__dict__)
        del state["skill_bonuses"]
        old = DemonCharacter.__new__(DemonCharacter)
        old.__setstate__(state)
        self.assertEqual(old.skill_bonuses, {skill: 0 for skill in ALL_SKILLS})

    def test_json_round_trip_keeps_only_nonzero_bonuses(self):
        data = hero(skill_bonuses={"Perception": 5}).to_dict()
        self.assertEqual(data["skill_bonuses"], {"Perception": 5})
        self.assertEqual(character_from_dict(data).get_skill_bonus("Perception"), 3 + 5)


class HalfProficiency(unittest.TestCase):
    def setUp(self):
        store.characters.clear()

    def test_half_the_bonus_rounded_down(self):
        self.assertEqual(hero(proficencies={"Insight": 0.5}).get_skill_bonus("Insight"), 3 + 1)   # +3 -> 1
        four = hero(proficencies={"Insight": 0.5}, proficiency_bonus=4)
        self.assertEqual(four.get_skill_bonus("Insight"), 3 + 2)

    def test_it_round_trips(self):
        half = hero(proficencies={"Insight": 0.5})
        back = character_from_dict(json.loads(json.dumps(half.to_dict())))
        self.assertEqual(back.proficencies["Insight"], 0.5)
        self.assertEqual(pickle.loads(pickle.dumps(half)).get_skill_bonus("Insight"), 4)

    def test_only_real_ranks_are_accepted(self):
        self.assertEqual(hero(proficencies={"Insight": 1.0}).proficencies["Insight"], 1)
        for bad in (0.25, 1.5, -2, True, "1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                hero(proficencies={"Insight": bad})

    def test_a_demon_type_file_can_use_it(self):
        from core.demons import _stats
        self.assertEqual(_stats({"skills": {"Perception": 0.5, "Stealth": -1}})["proficencies"]["Perception"], 0.5)
        with self.assertRaises(ValueError):
            _stats({"skills": {"Perception": 0.3}})


class Exporting(unittest.TestCase):
    def setUp(self):
        store.characters.clear()
        self.folder = Path(tempfile.mkdtemp(prefix="dnd_export_test_"))

    def test_an_exported_character_imports_back_the_same(self):
        astaris = hero(proficencies={"Perception": 2}, skill_bonuses={"Perception": 5})
        path = export_character(astaris, self.folder / "astaris.json")
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data, astaris.to_dict())
        copy = character_from_dict(data)
        self.assertEqual(copy.to_dict(), astaris.to_dict())
        self.assertEqual(copy.get_skill_bonus("Perception"), 14)

    def test_the_class_survives_the_trip(self):
        for cls in (DemonAlly, CPUEnemy):
            with self.subTest(cls=cls.__name__):
                one = cls(names={"English": cls.__name__}, species="Human", **STATS)
                back = character_from_dict(json.loads(export_character(one, self.folder / "x.json").read_text("utf-8")))
                self.assertIs(type(back), cls)

    def test_the_roster_writes_one_file_each_and_never_overwrites_a_namesake(self):
        a = hero(names={"English": "Twin"})
        b = hero(names={"English": "Twin"}, wisdom=8)
        c = hero(names={"English": "Ölga"})
        written = export_roster([a, b, c], self.folder)
        self.assertEqual(len({p.name.lower() for p in written}), 3)
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), sorted(p.name for p in written))
        back = [character_from_dict(json.loads(p.read_text(encoding="utf-8"))) for p in written]
        self.assertEqual([x.to_dict() for x in back], [x.to_dict() for x in (a, b, c)])


class AwardingExp(unittest.TestCase):
    def setUp(self):
        store.characters.clear()

    def test_it_levels_up_as_many_times_as_it_pays_for(self):
        astaris = hero(strength=10)
        self.assertEqual(astaris.exp_needed("strength"), 11)
        self.assertEqual(astaris.award_exp("strength", 5), 0)
        self.assertEqual((astaris.strength, astaris.strength_exp), (10, 5))
        self.assertEqual(astaris.award_exp("strength", 6 + 12 + 3), 2)  # 11 for 10->11, 12 for 11->12
        self.assertEqual((astaris.strength, astaris.strength_exp), (12, 3))

    def test_health_heals_the_points_it_gains(self):
        astaris = hero()
        astaris.health = 30
        astaris.award_exp("health", 41)
        self.assertEqual((astaris.max_health, astaris.health), (41, 31))

    def test_ability_scores_too(self):
        self.assertEqual(hero(wisdom=17).award_exp("wisdom", 18), 1)

    def test_bad_amounts_and_stats_are_refused(self):
        astaris = hero()
        for stat, amount in (("strength", 0), ("strength", -5), ("strength", 2.5), ("strength", True),
                             ("luck", 5), ("max_health", 5)):
            with self.subTest(stat=stat, amount=amount), self.assertRaises(ValueError):
                astaris.award_exp(stat, amount)
        self.assertEqual(astaris.strength_exp, 0)

    def test_a_demon_refuses(self):
        from core.models import CPUEnemy
        demon = CPUEnemy(names={"English": "D"}, species="Demon", **STATS)
        with self.assertRaises(ValueError):
            demon.award_exp("strength", 5)

    def test_undo_puts_everything_back(self):
        astaris = hero()
        astaris.health = 30
        snapshot = astaris.exp_snapshot("health")
        astaris.award_exp("health", 100)
        astaris.restore_exp(snapshot)
        self.assertEqual((astaris.max_health, astaris.health_exp, astaris.health), (40, 0, 30))

    def test_the_dm_can_lock_the_tab(self):
        from core.constants import CHARACTER_SHEET_TABS
        self.assertIn("experience", CHARACTER_SHEET_TABS)
        astaris = hero()
        astaris.set_tab_locked("experience", True)
        self.assertIn("experience", astaris.locked_tabs)


class Deleting(unittest.TestCase):
    def setUp(self):
        store.characters.clear()

    def test_it_removes_that_exact_character_and_saves(self):
        twin, other_twin = hero(names={"English": "Twin"}), hero(names={"English": "Twin"})
        store.delete_character(twin)
        self.assertEqual(store.characters, [other_twin])
        self.assertIs(store.characters[0], other_twin)
        store.characters.clear()
        store.load_characters()  # what was saved (tests/support's scratch file)
        self.assertEqual([c.to_dict() for c in store.characters], [other_twin.to_dict()])

    def test_one_not_in_the_roster_is_refused(self):
        gone = hero()
        store.delete_character(gone)
        with self.assertRaises(ValueError):
            store.delete_character(gone)


if __name__ == "__main__":
    unittest.main()
