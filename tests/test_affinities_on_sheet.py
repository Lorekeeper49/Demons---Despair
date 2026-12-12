"""The sheet's Stats tab lists every element with how its hits affect the character (core.describe)."""
import unittest

from tests.support import make  # noqa: F401  (support first: scratch save)
from core.constants import ALL_ELEMENTS
from core.describe import AFFINITY_COLORS, AFFINITY_EFFECTS, affinity_note, affinity_rows
from core.models import DemonCharacter
import core.store as store


class SheetAffinities(unittest.TestCase):
    def setUp(self):
        store.characters.clear()

    def test_every_element_is_listed_and_unlisted_ones_are_normal(self):
        hero = make(DemonCharacter, "Hero", element_affinities={"FIRE": "weak", "ICE": "absorb"})
        rows = dict(affinity_rows(hero))
        self.assertEqual(list(rows), ALL_ELEMENTS)
        self.assertEqual((rows["FIRE"], rows["ICE"], rows["WATER"]), ("weak", "absorb", "normal"))

    def test_every_affinity_has_a_description_and_colour(self):
        from core.constants import ELEMENT_AFFINITIES
        for affinity in ELEMENT_AFFINITIES:
            self.assertIn(affinity, AFFINITY_EFFECTS)
            self.assertIn(affinity, AFFINITY_COLORS)

    def test_species_whose_affinities_change_in_battle_get_a_note(self):
        self.assertIsNone(affinity_note(make(DemonCharacter, "Human")))
        for species in ("Dragonborn", "Origin", "Skinwalker"):
            with self.subTest(species=species):
                self.assertIn("In battle", affinity_note(make(DemonCharacter, species, species=species)))


if __name__ == "__main__":
    unittest.main()
