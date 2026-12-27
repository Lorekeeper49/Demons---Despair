"""What both battle screens share about the turn being set up (core.battle_setup): picking targets on the
map, how many an Attack or Action takes, what an area Action catches, the affinities shown on a target's
card, and the pop-ups over whoever just got hit."""
import unittest

from tests.support import make, run, strategy, tactics, use_dice
from core.actions import Action
from core.battle_setup import (
    NO_ELEMENT, affinities, area_summary, picked_targets, take_popups, target_limit, toggle_target, turn_pick_for,
)
from core.models import DemonCharacter, DemonEnemy


def blast(**kw) -> Action:
    return Action(**{"name": "Blast", "description": "d", "cost": 2, "available_elements": ["FIRE"], "area": "target",
                     "radius": 1, "range": 4, **kw})


def double(**kw) -> Action:
    return Action(**{"name": "Double", "description": "d", "cost": 2, "available_elements": ["FIRE"], "targets": 2,
                     **kw})


class Scene(unittest.TestCase):
    def setUp(self):
        self.hero = make(DemonCharacter, "Hero", element_affinities={"FIRE": "weak"})
        self.a = make(DemonEnemy, "A", element_affinities={"ICE": "immune", "FIRE": "resist"})
        self.b = make(DemonEnemy, "B")
        self.battle = tactics([self.hero], [self.a, self.b], {self.hero: (0, 0), self.a: (0, 1), self.b: (3, 3)},
                              first=self.hero)
        self.pick = turn_pick_for(None, self.hero)


class ThePick(Scene):
    def test_it_is_kept_for_the_same_person_and_started_afresh_for_anyone_else(self):
        self.assertEqual((self.pick["mode"], self.pick["element"], self.pick["targets"]), (None, NO_ELEMENT, []))
        self.assertIs(turn_pick_for(self.pick, self.hero), self.pick)
        self.assertIsNot(turn_pick_for(self.pick, self.a), self.pick)

    def test_tapping_someone_before_choosing_starts_an_attack_on_them(self):
        self.assertIsNone(toggle_target(self.battle, self.pick, self.a))
        self.assertEqual((self.pick["mode"], self.pick["targets"]), ("attack", [self.a]))
        toggle_target(self.battle, self.pick, self.b)  # an attack takes one: the new one replaces it
        self.assertEqual(self.pick["targets"], [self.b])
        toggle_target(self.battle, self.pick, self.b)  # tapping them again unpicks them
        self.assertEqual(self.pick["targets"], [])

    def test_an_action_takes_as_many_as_it_says_and_no_more(self):
        self.pick.update(mode="action", action=double())
        self.assertEqual(target_limit(self.battle, self.pick), 2)
        toggle_target(self.battle, self.pick, self.a)
        toggle_target(self.battle, self.pick, self.b)
        self.assertEqual(self.pick["targets"], [self.a, self.b])
        self.assertIn("Up to 2", toggle_target(self.battle, self.pick, self.hero))
        self.assertEqual(self.pick["targets"], [self.a, self.b])

    def test_with_the_list_of_actions_showing_or_an_area_one_picked_nobody_is_picked(self):
        self.pick.update(mode="action")
        self.assertIn("Action first", toggle_target(self.battle, self.pick, self.a))
        self.pick.update(action=blast())
        self.assertEqual(target_limit(self.battle, self.pick), 0)
        self.assertIn("Aim", toggle_target(self.battle, self.pick, self.a))
        self.assertEqual(self.pick["targets"], [])

    def test_with_no_map_an_area_action_picks_its_targets_like_any_other(self):
        battle = strategy([self.hero], [self.a, self.b], first=self.hero)
        self.pick.update(mode="action", action=blast(radius=2))
        self.assertEqual(target_limit(battle, self.pick), 2)

    def test_anyone_out_of_the_fight_drops_off_the_picked(self):
        self.pick["targets"] = [self.a, self.b]
        self.battle._combatant_for(self.b).standing = "out"
        self.assertEqual(picked_targets(self.battle, self.pick), [self.a])

    def test_what_an_aimed_area_catches_is_said_in_a_line(self):
        self.assertEqual(area_summary(self.battle, self.hero, blast(), (0, 1)),
                         "1m around row 1, column 2: catches 1. Teammates get its support, enemies its damage.")
        self.assertIn("catches nobody", area_summary(self.battle, self.hero, blast(), (5, 5)))


class Affinities(Scene):
    def test_the_party_sees_its_own_in_full_and_an_opponent_s_only_once_found(self):
        mine = dict(affinities(self.battle, self.hero))
        self.assertEqual(mine["FIRE"], "weak")
        self.assertNotIn("?", mine.values())
        theirs = dict(affinities(self.battle, self.a))
        self.assertEqual(set(theirs.values()), {"?"})
        self.a.discovered_elements.add("ICE")
        self.assertEqual(dict(affinities(self.battle, self.a))["ICE"], "immune")
        self.assertEqual(dict(affinities(self.battle, self.a))["FIRE"], "?")


class PopUps(Scene):
    def test_a_hit_and_its_ailment_float_together_and_a_miss_on_its_own(self):
        self.battle._note_event(self.a, "damage", amount=-12.4, label="FIRE")
        self.battle._note_event(self.a, "ailment", label="BURN")
        self.battle._note_event(self.b, "miss")
        self.battle._note_event(self.hero, "heal", amount=5, label=None)
        items = take_popups(self.battle)
        self.assertEqual([(i["who"], i["text"], i["color"]) for i in items], [
            (self.a, "-12 FIRE · BURN", "#ff5555"), (self.b, "MISS", "#bbbbbb"), (self.hero, "+5", "#66dd66")])
        self.assertEqual(self.battle.events, [], "they're shown once")

    def test_a_real_hit_leaves_one(self):
        use_dice(self, d20=15, d100=100)
        run(self.battle.attack(self.hero, self.a, self.hero.attack_forms[0]))
        items = take_popups(self.battle)
        self.assertTrue(items and items[0]["who"] is self.a and items[0]["kind"] == "damage", items)


if __name__ == "__main__":
    unittest.main()
