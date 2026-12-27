"""Importing characters from an Export's JSON (core.characters.characters_from_json): what both apps'
Import read — one character or a list of them, with each bad one reported and the rest still coming in."""
import json
import unittest

from tests.support import make
import core.store as store
from core.characters import characters_from_json
from core.models import CPUEnemy, DemonAlly, DemonCharacter


class Importing(unittest.TestCase):
    def setUp(self):
        store.characters.clear()
        self.addCleanup(store.characters.clear)
        self.hero = make(DemonCharacter, "Justo")
        self.imp = make(CPUEnemy, "Imp")
        self.exports = [self.hero.to_dict(), self.imp.to_dict()]
        store.characters.clear()

    def test_one_characters_export_comes_back_as_it_was(self):
        added, problems = characters_from_json(json.dumps(self.exports[0]))
        self.assertEqual(problems, [])
        self.assertEqual(len(added), 1)
        self.assertIsInstance(added[0], DemonCharacter)
        back = added[0].to_dict()
        # (everything but the built-in weapons, which tests.support.make strips and every load puts back)
        for key in self.exports[0]:
            if key != "known_forms":
                self.assertEqual(back[key], self.exports[0][key], key)
        self.assertIn(added[0], store.characters)  # in the roster, saved like any new character

    def test_a_list_of_them(self):
        added, problems = characters_from_json(json.dumps(self.exports))
        self.assertEqual(problems, [])
        self.assertEqual([type(c) for c in added], [DemonCharacter, CPUEnemy])
        self.assertEqual(len(store.characters), 2)

    def test_a_bad_one_is_reported_and_the_rest_still_come_in(self):
        no_species = {**self.exports[0], "species": ""}
        added, problems = characters_from_json(json.dumps([no_species, self.exports[1], 7]))
        self.assertEqual([type(c) for c in added], [CPUEnemy])
        self.assertEqual(len(problems), 2)
        self.assertTrue(problems[0].startswith("character 1: ") and "species" in problems[0])
        self.assertTrue(problems[1].startswith("character 3: "))

    def test_what_isnt_json_or_a_character(self):
        for text, said in (("{not json", "isn't JSON"), ("[]", "no character"), ('"Justo"', "isn't a character"),
                           ('{"species": "Human", "nonsense": 1}', '"nonsense", which no character has'),
                           ('{"species": "Human", "names": {"English": "A"}}', "it's missing")):
            with self.subTest(text=text):
                added, problems = characters_from_json(text)
                self.assertEqual(added, [])
                self.assertEqual(len(problems), 1)
                self.assertIn(said, problems[0])
        self.assertEqual(store.characters, [])

    def test_a_file_saved_with_a_byte_order_mark(self):
        added, problems = characters_from_json("\ufeff" + json.dumps(self.exports[0]))
        self.assertEqual((len(added), problems), (1, []))

    def test_the_files_name_is_its_id_only_when_it_has_none(self):
        without = {k: v for k, v in self.exports[0].items() if k != "file_id"}
        self.assertEqual(characters_from_json(json.dumps(without), file_id="justo_v2")[0][0].file_id, "justo_v2")
        own = characters_from_json(json.dumps(self.exports[0]), file_id="something_else")[0][0]
        self.assertEqual(own.file_id, self.exports[0]["file_id"])
        listed = characters_from_json(json.dumps([without]), file_id="x")[0][0]
        self.assertEqual(listed.file_id, "x")  # a list of one is still one character

    def test_an_ally_keeps_its_side(self):
        ally = make(DemonAlly, "Leya").to_dict()
        store.characters.clear()
        added, _ = characters_from_json(json.dumps(ally))
        self.assertIsInstance(added[0], DemonAlly)
        self.assertTrue(added[0].ally)


if __name__ == "__main__":
    unittest.main()
