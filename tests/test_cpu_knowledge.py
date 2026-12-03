"""What a CPU is allowed to know, level by level: nothing before it's been seen, and never exactly."""
import random
import unittest

from tests.support import foe, make, run, strategy, use_dice
from core.cpu.knowledge import KnowledgeView
from core.cpu.levels import CPU_LEVELS, MAX_CPU_LEVEL, level_for
from core.models import Action, DemonEnemy, Item

ALL_LEVELS = sorted(CPU_LEVELS)


def view_at(battle, actor, number):
    return KnowledgeView(battle, actor, CPU_LEVELS[number])


class Levels(unittest.TestCase):
    def test_there_are_ten(self):
        self.assertEqual(ALL_LEVELS, list(range(1, 11)))
        self.assertEqual(MAX_CPU_LEVEL, 10)

    def test_above_the_top_plays_as_the_top(self):
        self.assertIs(level_for(11), CPU_LEVELS[10])
        self.assertIs(level_for(9999), CPU_LEVELS[10])

    def test_each_level_keeps_everything_from_the_one_below(self):
        unlocks = ["terrain", "affinities", "abilities", "teamwork", "inflicts", "cures", "stats", "health"]
        for what in unlocks:
            knowing = [n for n in ALL_LEVELS if CPU_LEVELS[n].knows(what)]
            self.assertEqual(knowing, list(range(knowing[0], 11)), what)


class Affinities(unittest.TestCase):
    def setUp(self):
        use_dice(self)
        self.cpu = make(name="Cpu", level=3, known_elements=["FIRE"])
        self.mate = make(name="Mate", level=3, known_elements=["ICE"])
        self.hero = foe("Hero", element_affinities={"FIRE": "weak", "ICE": "immune"})
        self.battle = strategy([self.hero], [self.cpu, self.mate], first=self.cpu)

    def test_below_level_3_it_is_never_known(self):
        run(self.battle.attack(self.cpu, self.hero, self.cpu.known_forms[0], element="FIRE"))
        for number in (1, 2):
            self.assertIsNone(view_at(self.battle, self.cpu, number).affinity(self.hero, "FIRE"))

    def test_nothing_is_known_before_being_seen(self):
        for number in ALL_LEVELS:
            self.assertIsNone(view_at(self.battle, self.cpu, number).affinity(self.hero, "FIRE"))

    def test_seeing_its_own_hit_teaches_it(self):
        run(self.battle.attack(self.cpu, self.hero, self.cpu.known_forms[0], element="FIRE"))
        self.assertEqual(view_at(self.battle, self.cpu, 3).affinity(self.hero, "FIRE"), "weak")

    def test_only_what_was_used(self):
        run(self.battle.attack(self.cpu, self.hero, self.cpu.known_forms[0], element="FIRE"))
        self.assertIsNone(view_at(self.battle, self.cpu, 3).affinity(self.hero, "ICE"))

    def test_level_3_does_not_share_but_level_4_does(self):
        run(self.battle.attack(self.cpu, self.hero, self.cpu.known_forms[0], element="FIRE"))
        self.battle.next_turn()
        self.assertIsNone(view_at(self.battle, self.mate, 3).affinity(self.hero, "FIRE"))
        self.assertEqual(view_at(self.battle, self.mate, 4).affinity(self.hero, "FIRE"), "weak")

    def test_a_tick_shows_it_to_everyone(self):
        self.battle.knowledge.saw_element(self.hero, "FIRE")
        self.assertEqual(view_at(self.battle, self.mate, 3).affinity(self.hero, "FIRE"), "weak")

    def test_basic_is_never_read_as_a_weakness(self):
        self.hero.element_affinities = {"BASIC": "weak"}
        run(self.battle.attack(self.cpu, self.hero, self.cpu.known_forms[0]))
        self.assertEqual(view_at(self.battle, self.cpu, 3).affinity(self.hero, "BASIC"), "normal")

    def test_teammates_are_simply_known(self):
        self.assertEqual(view_at(self.battle, self.cpu, 1).affinity(self.mate, "FIRE"), "normal")


class Abilities(unittest.TestCase):
    def setUp(self):
        use_dice(self)
        self.burn = Action("Ignite", "d", 1, available_elements=["DARK"], inflict_ailments=[("BURN", 100, "ALL")])
        self.cleanse = Action("Cleanse", "d", 1, available_elements=["DARK"], cure_ailments=["POISON"])
        self.hero = foe("Hero", species="Puppeteer", actions=[self.burn, self.cleanse])
        self.cpu = make(name="Cpu", level=4)
        self.battle = strategy([self.hero], [self.cpu], first=self.hero)

    def test_species_powers_are_known_from_the_start_at_level_4(self):
        self.assertIsNone(view_at(self.battle, self.cpu, 3).species(self.hero))
        self.assertTrue(view_at(self.battle, self.cpu, 4).species(self.hero).can_puppeteer)

    def test_actions_are_not_known_until_used(self):
        for number in ALL_LEVELS:
            view = view_at(self.battle, self.cpu, number)
            self.assertEqual(view.actions(self.hero), [])
            self.assertEqual(view.inflicts(self.hero), set())
            self.assertEqual(view.cures(self.hero), set())

    def test_a_used_action_is_known_from_level_4(self):
        run(self.battle.use_action(self.hero, [self.cpu], self.burn))
        self.assertEqual(view_at(self.battle, self.cpu, 3).actions(self.hero), [])
        self.assertEqual(view_at(self.battle, self.cpu, 4).actions(self.hero), [self.burn])

    def test_what_it_inflicts_is_known_from_level_5(self):
        run(self.battle.use_action(self.hero, [self.cpu], self.burn))
        self.assertEqual(view_at(self.battle, self.cpu, 4).inflicts(self.hero), set())
        self.assertEqual(view_at(self.battle, self.cpu, 5).inflicts(self.hero), {"BURN"})

    def test_what_it_cures_is_known_from_level_6(self):
        run(self.battle.use_action(self.hero, [self.cpu], self.cleanse))
        self.assertEqual(view_at(self.battle, self.cpu, 5).cures(self.hero), set())
        self.assertEqual(view_at(self.battle, self.cpu, 6).cures(self.hero), {"POISON"})

    def test_level_5_only_gets_the_coarse_read_on_cures(self):
        self.assertFalse(view_at(self.battle, self.cpu, 5).has_shown_a_cure(self.hero))
        run(self.battle.use_action(self.hero, [self.cpu], self.cleanse))
        self.assertTrue(view_at(self.battle, self.cpu, 5).has_shown_a_cure(self.hero))
        self.assertFalse(view_at(self.battle, self.cpu, 4).has_shown_a_cure(self.hero))

    def test_teammates_kits_are_known_without_seeing_them(self):
        mate = make(name="Mate", level=4, actions=[self.burn])
        battle = strategy([foe("Hero")], [self.cpu, mate], first=self.cpu)
        self.assertEqual(view_at(battle, self.cpu, 1).actions(mate), [self.burn])
        self.assertEqual(view_at(battle, self.cpu, 1).inflicts(mate), {"BURN"})


class Items(unittest.TestCase):
    """Items in the party's hands are never known: they could be gone immediately."""

    def setUp(self):
        self.item = Item("Flask", "d", 1, cures=["POISON"], inflicts=[("BURN", 3)], stat_modifiers=[("strength", 50, 3)])
        self.hero = foe("Hero", locker=[self.item, Item("Flask 2", "d", 1, inflicts=[("POISON", 3)])])
        self.cpu = make(name="Cpu", level=10)
        self.battle = strategy([self.hero], [self.cpu], first=self.hero)

    def test_using_one_records_nothing(self):
        self.hero.health -= 10
        self.battle.use_item(self.hero, self.cpu, self.item)
        view = view_at(self.battle, self.cpu, 10)
        log = self.battle.knowledge
        self.assertEqual(view.inflicts(self.hero), set())
        self.assertEqual(view.cures(self.hero), set())
        self.assertFalse(view.has_shown_a_cure(self.hero))
        self.assertEqual(log.inflictions, [])
        self.assertEqual(log.last_cure, {})
        self.assertEqual(view.setups(), [])

    def test_a_stat_buff_from_an_item_does_not_move_the_estimate(self):
        view = view_at(self.battle, self.cpu, 10)
        before = view.stat(self.hero, "strength")
        self.battle.use_item(self.hero, self.hero, self.item)
        self.assertEqual(self.hero.battle_stat("strength"), 64)
        self.assertEqual(view.stat(self.hero, "strength"), before)


class Estimates(unittest.TestCase):
    def setUp(self):
        use_dice(self)
        self.hero = foe("Hero", strength=20, defense=0, health=80, dexterity=12)
        self.cpu = make(name="Cpu", level=10)
        self.battle = strategy([self.hero], [self.cpu], first=self.cpu)

    def test_stats_are_not_known_below_level_7(self):
        for number in range(1, 7):
            self.assertIsNone(view_at(self.battle, self.cpu, number).stat(self.hero, "strength"))
            self.assertIsNone(view_at(self.battle, self.cpu, number).stat(self.hero, "max_health"))

    def test_current_health_is_not_known_below_level_8(self):
        for number in range(1, 8):
            self.assertIsNone(view_at(self.battle, self.cpu, number).health(self.hero))
        self.assertIsNotNone(view_at(self.battle, self.cpu, 8).health(self.hero))

    def test_never_exact_including_a_true_zero(self):
        for seed in range(300):
            random.seed(seed)
            self.battle.knowledge.biases.clear()
            for number in (7, 8, 9, 10):
                view = view_at(self.battle, self.cpu, number)
                self.battle.knowledge.observed[self.hero, "strength"] = seed
                self.battle.knowledge.observed[self.hero, "defense"] = seed
                self.assertNotEqual(view.stat(self.hero, "strength"), 20)
                self.assertNotEqual(view.stat(self.hero, "defense"), 0)
                self.assertNotEqual(view.stat(self.hero, "max_health"), 80)
                if number >= 8:
                    self.assertNotEqual(view.health(self.hero), 80)

    def test_estimates_stay_within_the_starting_error(self):
        for seed in range(300):
            random.seed(seed)
            self.battle.knowledge.biases.clear()
            estimate = view_at(self.battle, self.cpu, 7).stat(self.hero, "strength")
            self.assertLessEqual(abs(estimate / 20 - 1), 0.25 + 1e-9)

    def test_a_misjudgment_stays_the_same_within_a_fight(self):
        view = view_at(self.battle, self.cpu, 7)
        self.assertEqual(view.stat(self.hero, "strength"), view.stat(self.hero, "strength"))

    def test_each_side_misjudges_on_its_own(self):
        ally_view_bias = self.battle.knowledge.bias(True, self.hero, "strength")
        enemy_view_bias = self.battle.knowledge.bias(False, self.hero, "strength")
        self.assertNotEqual(ally_view_bias, enemy_view_bias)

    def test_levels_7_and_8_do_not_refine_from_watching(self):
        self.battle.knowledge.observed[self.hero, "strength"] = 100
        for number in (7, 8):
            self.assertEqual(view_at(self.battle, self.cpu, number).error_bound(self.hero, "strength"), 0.25)

    def test_level_9_narrows_to_a_tenth_and_level_10_faster_to_a_twentieth(self):
        log = self.battle.knowledge
        nine, ten = view_at(self.battle, self.cpu, 9), view_at(self.battle, self.cpu, 10)
        self.assertEqual(nine.error_bound(self.hero, "strength"), 0.25)
        log.observed[self.hero, "strength"] = 2
        self.assertLess(ten.error_bound(self.hero, "strength"), nine.error_bound(self.hero, "strength"))
        log.observed[self.hero, "strength"] = 100
        self.assertEqual(nine.error_bound(self.hero, "strength"), 0.10)
        self.assertEqual(ten.error_bound(self.hero, "strength"), 0.05)

    def test_watching_a_fight_is_what_narrows_them(self):
        log = self.battle.knowledge
        run(self.battle.attack(self.cpu, self.hero, self.cpu.known_forms[0]))
        self.assertGreater(log.observed[self.hero, "defense"], 0)
        self.assertGreater(log.observed[self.hero, "max_health"], 0)
        self.assertGreater(log.observed[self.cpu, "strength"], 0)

    def test_teammates_are_exact_buffs_included(self):
        mate = make(name="Mate", level=1, strength=20)
        battle = strategy([self.hero], [self.cpu, mate], first=self.cpu)
        object.__setattr__(mate, "stat_modifiers", [("strength", 5, 2)])
        view = view_at(battle, self.cpu, 1)
        self.assertEqual(view.stat(mate, "strength"), 25)
        self.assertEqual(view.health(mate), mate.health)


if __name__ == "__main__":
    unittest.main()
