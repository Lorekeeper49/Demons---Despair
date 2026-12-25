"""Water tiles and sea creatures' shapeshifts (Shapeshift.needs_water): taken on only with the body on
Water, and out of the water it's beached: it can't move until it changes form."""
import tests.support  # noqa: F401  (keeps the suite away from the real save)

import unittest

from tests.support import make, strategy, tactics, use_dice
from core.actions import Action
from core.battle_setup import TERRAIN_COLORS, TERRAIN_LABELS, refusal_message
from core.describe import shapeshift_summary
from core.grid import TERRAIN_MOVE_COST, SquareType
from core.models import DemonCharacter, DemonEnemy
from core.shapeshifts import SHAPESHIFT_POOL, Shapeshift

WATER = SquareType.WATER


def sea(name="Fishy", size=1, speed_bonus=0):
    return Shapeshift(name, "d", "animal", [{"name": f"{name} Bite", "description": "d", "range": 1}],
                      size=size, speed_bonus=speed_bonus, needs_water=True)


def with_shapes(test, *shapes):
    for s in shapes:
        SHAPESHIFT_POOL[s.name] = s
        test.addCleanup(SHAPESHIFT_POOL.pop, s.name, None)


def walker(shapes=("Fishy",), current=None, **kw):
    kw.setdefault("speed", 5)
    return make(DemonCharacter, "Swimmer", species="Skinwalker", known_forms=[], shapeshift_forms=list(shapes),
                shapeshift=current, **kw)


def pond(*tiles):
    return {tile: WATER for tile in tiles}


class Data(unittest.TestCase):
    def test_the_shark_needs_water_and_says_so(self):
        shark = SHAPESHIFT_POOL["Great White Shark"]
        self.assertTrue(shark.needs_water)
        self.assertIn("needs water", shapeshift_summary(shark))
        self.assertFalse(SHAPESHIFT_POOL["Argentavis"].needs_water)

    def test_needs_water_must_be_true_or_false(self):
        with self.assertRaises(ValueError):
            Shapeshift("X", "d", "animal", [{"name": "B", "description": "d"}], needs_water="yes")

    def test_water_is_terrain_you_can_paint_and_walk_on(self):
        self.assertIn(WATER, TERRAIN_COLORS)
        self.assertIn(WATER, TERRAIN_LABELS)
        self.assertEqual(TERRAIN_MOVE_COST[WATER], 1)
        self.assertIn("water", refusal_message("needs_water")[0])
        self.assertIn("Beached", refusal_message("beached")[0])


class Switching(unittest.TestCase):
    def setUp(self):
        use_dice(self)
        with_shapes(self, sea(), sea("Bigfishy", size=2))

    def test_not_on_land(self):
        sw, orc = walker(), make(DemonEnemy, "Orc")
        battle = tactics([sw], [orc], {sw: (0, 0), orc: (5, 5)}, first=sw)
        self.assertEqual(battle.shapeshift_refusal(sw, "Fishy"), "needs_water")
        self.assertEqual(battle.switch_shapeshift(sw, "Fishy").reason, "needs_water")
        self.assertIsNone(sw.shapeshift)

    def test_in_the_water(self):
        sw, orc = walker(), make(DemonEnemy, "Orc")
        battle = tactics([sw], [orc], {sw: (0, 0), orc: (5, 5)}, first=sw, terrain=pond((0, 0)))
        self.assertTrue(battle.switch_shapeshift(sw, "Fishy").success)
        self.assertFalse(battle.is_beached(sw))

    def test_a_big_body_needs_only_part_of_it_in_the_water(self):
        sw, orc = walker(shapes=["Bigfishy"]), make(DemonEnemy, "Orc")
        # Standing on (2, 2): the 2x2 body could sit with its top-left on (2, 2), (2, 1), (1, 2) or
        # (1, 1); only the last covers the Water at (1, 1).
        battle = tactics([sw], [orc], {sw: (2, 2), orc: (5, 5)}, first=sw, terrain=pond((1, 1)))
        self.assertTrue(battle.switch_shapeshift(sw, "Bigfishy").success)
        self.assertEqual(battle.position_of(sw), (1, 1))

    def test_no_water_in_a_strategy_battle(self):
        sw = walker()
        battle = strategy([sw], [make(DemonEnemy, "Orc")], first=sw)
        self.assertEqual(battle.shapeshift_refusal(sw, "Fishy"), "needs_water")

    def test_an_action_cant_end_in_it_on_land(self):
        sw, orc = walker(), make(DemonEnemy, "Orc")
        battle = tactics([sw], [orc], {sw: (0, 0), orc: (0, 1)}, first=sw)
        dive = Action("Dive", "d", 1, available_elements=["WATER"], end_form="Fishy")
        sw.actions = [dive]
        self.assertEqual(battle._end_form_refusal(sw, "Fishy"), "needs_water")


class Beached(unittest.TestCase):
    def setUp(self):
        use_dice(self)
        with_shapes(self, sea())

    def battle(self, at, terrain, **kw):
        self.sw, self.orc = walker(current="Fishy", **kw), make(DemonEnemy, "Orc")
        return tactics([self.sw], [self.orc], {self.sw: at, self.orc: (5, 5)}, first=self.sw, terrain=terrain)

    def test_it_can_leave_the_water_but_goes_no_further(self):
        battle = self.battle((0, 0), pond((0, 0), (0, 1)))
        routes = battle.routes((0, 0), self.sw)
        self.assertIn((0, 2), routes)          # onto the shore...
        self.assertNotIn((0, 3), routes)       # ...but not past it
        self.assertIn((1, 2), routes)          # (any shore tile next to the water)
        self.assertNotIn((2, 2), routes)

    def test_beached_it_cant_move(self):
        battle = self.battle((0, 2), pond((0, 0), (0, 1)))
        self.assertTrue(battle.is_beached(self.sw))
        self.assertEqual(battle.routes((0, 2), self.sw), {})
        self.assertEqual(battle.move_refusal(self.sw, (0, 1)), "beached")
        self.assertEqual(battle.reposition_refusal(self.sw, (0, 1)), "beached")

    def test_until_it_changes_form(self):
        battle = self.battle((0, 2), pond((0, 0), (0, 1)))
        self.assertTrue(battle.switch_shapeshift(self.sw, None).success)
        self.assertFalse(battle.is_beached(self.sw))
        self.assertTrue(battle.move(self.sw, (0, 3)).success)

    def test_moving_onto_the_shore_beaches_it(self):
        battle = self.battle((0, 0), pond((0, 0), (0, 1)))
        self.assertTrue(battle.move(self.sw, (0, 2)).success)
        self.assertTrue(battle.is_beached(self.sw))
        self.assertEqual(battle.move_refusal(self.sw, (0, 1)), "beached")

    def test_repositioning_onto_land_isnt_beached_until_it_counts(self):
        battle = self.battle((0, 0), pond((0, 0), (0, 1)))
        self.assertTrue(battle.reposition(self.sw, (0, 2)).success)
        self.assertIsNone(battle.reposition_refusal(self.sw, (0, 1)))  # the move started in the water
        self.assertTrue(battle.reposition(self.sw, (0, 1)).success)

    def test_its_self_moving_actions_wait_too(self):
        battle = self.battle((0, 2), pond((0, 0)))
        lunge = Action("Lunge", "d", 1, available_elements=["WATER"], self_move=[1, "forward"])
        self.sw.actions = [lunge]
        self.assertEqual(battle.action_refusal(self.sw, [self.orc], lunge, element="WATER", ignore_range=True),
                         "beached")

    def test_a_land_shape_is_never_beached(self):
        sw, orc = walker(), make(DemonEnemy, "Orc")
        battle = tactics([sw], [orc], {sw: (0, 0), orc: (5, 5)}, first=sw)
        self.assertFalse(battle.is_beached(sw))


if __name__ == "__main__":
    unittest.main()
