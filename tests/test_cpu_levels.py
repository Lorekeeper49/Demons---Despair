"""One scenario per thing a level is supposed to do, and what the level below must not do."""
import random
import unittest
from collections import Counter

from tests.support import choice, choices, foe, make, run, slash, strategy, tactics, use_dice
from core.cpu.decide import Mind, ailment_odds, control_odds, hit_odds
from core.grid import SquareType
from core.models import Action, CPUEnemy, Item

DANGEROUS, VOID = SquareType.DANGEROUS, SquareType.EMPTY


def tile_distance(a, b):
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]))


def scene_two_foes(level, a=None, b=None, **actor):
    """A CPU next to two identical opponents, in Strategy so nothing is out of range."""
    cpu = make(name="Cpu", level=level, **actor)
    first, second = foe("A", **(a or {})), foe("B", **(b or {}))
    return strategy([first, second], [cpu], first=cpu), cpu, first, second


def seen(battle, character, action):
    """As if `character` had been seen using `action`."""
    battle.knowledge.actions_seen.setdefault(character, {})[action.name] = action


class Odds(unittest.TestCase):
    def test_hit_odds(self):
        self.assertEqual(hit_odds(0, -100), 19 / 20)  # a natural 1 always misses
        self.assertEqual(hit_odds(0, 100), 1 / 20)    # a natural 20 always hits
        self.assertEqual(hit_odds(0, 10), 10 / 20)    # 11-19 and the 20

    def test_control_odds(self):
        self.assertEqual(control_odds(0, 10), 11 / 20)  # 10-19 and the 20
        self.assertEqual(control_odds(0, 60), 0)        # nothing reaches it
        self.assertEqual(control_odds(0, -100), 19 / 20)

    def test_ailment_odds_are_the_chance_on_their_own_d100(self):
        self.assertEqual(ailment_odds(30), 0.3)
        self.assertEqual(ailment_odds(100), 1.0)
        self.assertEqual(ailment_odds(50), 0.5)
        self.assertEqual(ailment_odds(0), 0.0)


class Level1Random(unittest.TestCase):
    def test_no_targeting_logic(self):
        battle, cpu, a, b = scene_two_foes(1, a=dict(health=1))
        targets = Counter(o.target.names["English"] for o in choices(battle, cpu, seeds=300) if o.kind == "attack")
        self.assertGreater(targets["A"], 30)
        self.assertGreater(targets["B"], 30)

    def test_it_picks_attacks_guards_and_such_at_random(self):
        battle, cpu, a, b = scene_two_foes(1)
        kinds = Counter(o.kind for o in choices(battle, cpu, seeds=200))
        self.assertGreater(kinds["attack"], 30)
        self.assertGreater(kinds["guard"], 30)

    def test_it_passes_only_when_there_is_nothing_else(self):
        battle, cpu, a, b = scene_two_foes(1)
        self.assertNotIn("pass", {o.kind for o in choices(battle, cpu, seeds=100)})
        battle, cpu, a, b = scene_two_foes(1, known_forms=[])
        cpu_guard_blocked = battle.guard(cpu)
        self.assertTrue(cpu_guard_blocked.success)

    def test_it_does_not_heal_at_full_health(self):
        mate = make(name="Mate", level=1)
        cpu = make(name="Cpu", level=1)
        battle = strategy([foe("A")], [cpu, mate], first=cpu)
        self.assertNotIn(mate, [o.target for o in Mind(battle, cpu).legal_options() if o.kind == "attack"])

    def test_it_may_heal_someone_hurt(self):
        mate = make(name="Mate", level=1)
        mate.health -= 10
        cpu = make(name="Cpu", level=1)
        battle = strategy([foe("A")], [cpu, mate], first=cpu)
        self.assertIn(mate, [o.target for o in Mind(battle, cpu).legal_options() if o.kind == "attack"])

    def test_it_will_hit_an_immune_target(self):
        battle, cpu, a, b = scene_two_foes(1, a=dict(element_affinities={"BASIC": "immune"}))
        a.discovered_elements = {"BASIC"}
        self.assertIn(a, [o.target for o in choices(battle, cpu, seeds=100) if o.kind == "attack"])

    def test_it_imbues_at_random(self):
        battle, cpu, a, b = scene_two_foes(1, known_elements=["FIRE"])
        self.assertTrue(any(o.element == "FIRE" for o in choices(battle, cpu, seeds=100) if o.kind == "attack"))


class Level2Environment(unittest.TestCase):
    def test_it_walks_around_dangerous_tiles(self):
        cpu = make(name="Cpu", level=2, speed=3)
        hero = foe("Hero")
        hazards = {(r, 2): DANGEROUS for r in range(0, 5)}
        battle = tactics([hero], [cpu], {cpu: (0, 0), hero: (0, 5)}, terrain=hazards)
        for move in choices(battle, cpu):
            self.assertEqual(move.kind, "move")
            self.assertEqual(move.route.hazards, 0)

    def test_level_1_does_not_care(self):
        cpu = make(name="Cpu", level=1, speed=3)
        hero = foe("Hero")
        hazards = {(r, 2): DANGEROUS for r in range(0, 5)}
        battle = tactics([hero], [cpu], {cpu: (0, 0), hero: (0, 5)}, terrain=hazards)
        moves = [o for o in choices(battle, cpu, seeds=200) if o.kind == "move"]
        self.assertTrue(any(o.route.hazards for o in moves))

    def test_it_closes_in_using_the_cheap_route(self):
        cpu = make(name="Cpu", level=2, speed=4)
        hero = foe("Hero")
        battle = tactics([hero], [cpu], {cpu: (0, 0), hero: (0, 4)})
        for move in choices(battle, cpu):
            self.assertEqual(move.kind, "move")
            self.assertEqual(tile_distance(move.position, (0, 4)), 1)  # right next to them

    def test_it_pushes_a_target_onto_a_hazard(self):
        shove = Action("Shove", "d", 1, available_elements=["DARK"], target_move=(1, "forward"))
        cpu = make(name="Cpu", level=2, known_forms=[], actions=[shove])
        over_hazard, over_ground = foe("Over hazard"), foe("Over ground")
        battle = tactics([over_hazard, over_ground], [cpu],
                         {cpu: (1, 1), over_hazard: (1, 2), over_ground: (2, 1)},
                         terrain={(3, 1): DANGEROUS}, facing={cpu: "down"})
        # Facing down, a forward push only sends the one below it onto (3, 1).
        self.assertEqual(choice(battle, cpu).targets, [over_ground])

    def test_it_holds_a_chokepoint_when_nobody_is_in_reach(self):
        # A wall down column 4 with one gap in it, at (2, 4), which is where the CPU is standing.
        walls = {(r, 4): VOID for r in (0, 1, 3, 4)}
        hero = foe("Hero")
        cpu = make(name="Cpu", level=2, speed=1)  # even sprinting (2) won't reach anyone
        battle = tactics([hero], [cpu], {cpu: (2, 4), hero: (2, 9)}, rows=5, cols=10, terrain=walls)
        self.assertEqual(choice(battle, cpu).kind, "guard")

    def test_it_does_leave_a_chokepoint_to_hit_someone(self):
        walls = {(r, 4): VOID for r in (0, 1, 3, 4)}
        hero = foe("Hero")
        cpu = make(name="Cpu", level=2, speed=2)
        battle = tactics([hero], [cpu], {cpu: (2, 4), hero: (2, 7)}, rows=5, cols=10, terrain=walls)
        for move in choices(battle, cpu):
            self.assertEqual(tile_distance(move.position, (2, 7)), 1)

    def test_it_grows_impatient_with_hazards_it_cannot_get_past(self):
        # The only way to the hero is across two Dangerous tiles. Fresh, it won't; after a few turns
        # of getting nowhere, it will.
        cpu = make(name="Cpu", level=2, speed=2)
        hero = foe("Hero")
        hazards = {(r, c): DANGEROUS for r in range(3) for c in (1, 2)}
        battle = tactics([hero], [cpu], {cpu: (1, 0), hero: (1, 3)}, rows=3, cols=4, terrain=hazards)
        self.assertNotEqual(choice(battle, cpu).kind, "move")
        battle._combatant_for(cpu).cpu_idle_turns = 3
        self.assertTrue(all(o.kind == "move" for o in choices(battle, cpu)))

    def test_it_makes_for_a_chokepoint_when_nobody_is_in_reach(self):
        walls = {(r, 4): VOID for r in (0, 1, 3, 4)}
        hero = foe("Hero")
        cpu = make(name="Cpu", level=2, speed=2)
        battle = tactics([hero], [cpu], {cpu: (2, 2), hero: (2, 9)}, rows=5, cols=10, terrain=walls)
        self.assertEqual(choice(battle, cpu).position, (2, 4))

    def test_it_keeps_a_ranged_form_at_range(self):
        cpu = make(name="Cpu", level=2, speed=3, known_forms=[slash(name="Bow", range=3)])
        hero = foe("Hero")
        battle = tactics([hero], [cpu], {cpu: (2, 2), hero: (2, 3)}, rows=6, cols=8)
        for move in choices(battle, cpu):
            self.assertEqual(move.kind, "move")
            self.assertIn(tile_distance(move.position, (2, 3)), (2, 3))  # away, but still in range

    def test_it_uses_its_best_form(self):
        cpu = make(name="Cpu", level=2, known_forms=[slash(name="Weak", damage_multiplier=0.5),
                                                     slash(name="Strong", damage_multiplier=2.0)])
        battle = strategy([foe("A")], [cpu], first=cpu)
        self.assertEqual(choice(battle, cpu).form.name, "Strong")

    def test_it_ignores_what_it_has_seen_of_affinities(self):
        battle, cpu, a, b = scene_two_foes(2, a=dict(element_affinities={"BASIC": "immune"}))
        battle.knowledge.saw_element(a, "BASIC", by=cpu)
        targets = Counter(o.target.names["English"] for o in choices(battle, cpu, seeds=100))
        self.assertGreater(targets["A"], 20)

    def test_it_never_spends_ap_imbuing(self):
        battle, cpu, a, b = scene_two_foes(2, known_elements=["FIRE"])
        self.assertTrue(all(o.element is None for o in choices(battle, cpu, seeds=50)))


class Level3Affinities(unittest.TestCase):
    def test_it_goes_for_a_seen_weakness(self):
        battle, cpu, a, b = scene_two_foes(3, a=dict(element_affinities={"FIRE": "weak"}), known_elements=["FIRE"])
        battle.knowledge.saw_element(a, "FIRE", by=cpu)
        battle.knowledge.saw_element(b, "FIRE", by=cpu)
        option = choice(battle, cpu)
        self.assertEqual((option.target, option.element), (a, "FIRE"))

    def test_it_avoids_a_seen_immunity(self):
        battle, cpu, a, b = scene_two_foes(3, a=dict(element_affinities={"BASIC": "immune"}))
        battle.knowledge.saw_element(a, "BASIC", by=cpu)
        self.assertIs(choice(battle, cpu).target, b)

    def test_it_avoids_a_seen_reflect_and_absorb(self):
        for affinity in ("reflect", "absorb"):
            battle, cpu, a, b = scene_two_foes(3, a=dict(element_affinities={"BASIC": affinity}))
            battle.knowledge.saw_element(a, "BASIC", by=cpu)
            self.assertIs(choice(battle, cpu).target, b, affinity)

    def test_it_switches_element_to_match_the_target(self):
        cpu = make(name="Cpu", level=3, known_elements=["FIRE", "ICE"])
        hero = foe("Hero", element_affinities={"FIRE": "immune", "ICE": "weak"})
        battle = strategy([hero], [cpu], first=cpu)
        for element in ("FIRE", "ICE", "BASIC"):
            battle.knowledge.saw_element(hero, element, by=cpu)
        self.assertEqual(choice(battle, cpu).element, "ICE")

    def test_it_spends_ap_testing_an_unknown_element(self):
        cpu = make(name="Cpu", level=3, known_elements=["FIRE"])
        battle = strategy([foe("Hero")], [cpu], first=cpu)
        self.assertEqual(choice(battle, cpu).element, "FIRE")

    def test_it_stops_testing_once_it_knows(self):
        cpu = make(name="Cpu", level=3, known_elements=["FIRE"])
        hero = foe("Hero")
        battle = strategy([hero], [cpu], first=cpu)
        battle.knowledge.saw_element(hero, "FIRE", by=cpu)
        self.assertIsNone(choice(battle, cpu).element)

    def test_it_does_not_read_what_a_teammate_saw(self):
        mate = make(name="Mate", level=3)
        battle, cpu, a, b = scene_two_foes(3, a=dict(element_affinities={"BASIC": "immune"}))
        battle.knowledge.saw_element(a, "BASIC", by=mate)
        targets = Counter(o.target.names["English"] for o in choices(battle, cpu, seeds=100))
        self.assertGreater(targets["A"], 20)

    def test_it_ignores_seen_burst_actions(self):
        burst = Action("Burst", "d", 1, available_elements=["DARK"], hits=4, damage_multiplier=3.0, targets=3)
        battle, cpu, a, b = scene_two_foes(3)
        seen(battle, a, burst)
        targets = Counter(o.target.names["English"] for o in choices(battle, cpu, seeds=100))
        self.assertGreater(targets["B"], 20)


class Level4Abilities(unittest.TestCase):
    def test_it_goes_for_the_dangerous_species(self):
        battle, cpu, a, b = scene_two_foes(4, a=dict(species="Puppeteer"))
        self.assertIs(choice(battle, cpu).target, a)

    def test_it_goes_for_who_it_has_seen_use_a_burst_action(self):
        battle, cpu, a, b = scene_two_foes(4)
        seen(battle, b, Action("Burst", "d", 1, available_elements=["DARK"], hits=3, damage_multiplier=1.5))
        self.assertIs(choice(battle, cpu).target, b)

    def test_it_guards_ahead_of_known_burst_when_hurt(self):
        battle, cpu, a, b = scene_two_foes(4)
        seen(battle, a, Action("Burst", "d", 1, available_elements=["DARK"], hits=3, damage_multiplier=2.0, targets=2))
        cpu.health = 30
        self.assertEqual(choice(battle, cpu).kind, "guard")

    def test_level_3_does_not(self):
        battle, cpu, a, b = scene_two_foes(3)
        seen(battle, a, Action("Burst", "d", 1, available_elements=["DARK"], hits=3, damage_multiplier=2.0, targets=2))
        cpu.health = 30
        self.assertTrue(all(o.kind == "attack" for o in choices(battle, cpu)))

    def test_it_does_not_guard_two_turns_running(self):
        battle, cpu, a, b = scene_two_foes(4)
        seen(battle, a, Action("Burst", "d", 1, available_elements=["DARK"], hits=3, damage_multiplier=2.0, targets=2))
        cpu.health = 30
        battle.knowledge.saw_guard(cpu, battle.round)
        self.assertTrue(all(o.kind == "attack" for o in choices(battle, cpu)))

    def test_it_stands_out_of_range_of_a_seen_multi_target_action(self):
        cpu = make(name="Cpu", level=4, speed=4, known_forms=[slash(name="Bow", range=5)])
        hero = foe("Hero")
        sweep = Action("Sweep", "d", 1, available_elements=["DARK"], targets=3, range=3)
        battle = tactics([hero], [cpu], {cpu: (2, 2), hero: (2, 4)}, rows=6, cols=10)
        seen(battle, hero, sweep)
        for move in choices(battle, cpu):
            self.assertEqual(move.kind, "move")
            self.assertGreater(tile_distance(move.position, (2, 4)), 3)

    def test_it_focuses_who_a_teammate_just_hit(self):
        mate = make(name="Mate", level=4)
        cpu = make(name="Cpu", level=4)
        a, b = foe("A"), foe("B")
        battle = strategy([a, b], [cpu, mate], first=cpu)
        battle.knowledge.saw_damage(mate, b, False, battle.round)
        self.assertIs(choice(battle, cpu).target, b)

    def test_level_3_does_not_focus(self):
        mate = make(name="Mate", level=3)
        cpu = make(name="Cpu", level=3)
        a, b = foe("A"), foe("B")
        battle = strategy([a, b], [cpu, mate], first=cpu)
        battle.knowledge.saw_damage(mate, b, False, battle.round)
        targets = Counter(o.target.names["English"] for o in choices(battle, cpu, seeds=100))
        self.assertGreater(targets["A"], 20)

    def test_it_heals_a_badly_hurt_teammate(self):
        mate = make(name="Mate", level=4, health=60)
        mate.health = 10
        cpu = make(name="Cpu", level=4, support=30)
        battle = strategy([foe("A")], [cpu, mate], first=cpu)
        self.assertIs(choice(battle, cpu).target, mate)

    def test_level_3_does_not_heal(self):
        mate = make(name="Mate", level=3, health=60)
        mate.health = 10
        cpu = make(name="Cpu", level=3, support=30)
        battle = strategy([foe("A")], [cpu, mate], first=cpu)
        self.assertNotIn(mate, [o.target for o in choices(battle, cpu)])

    def test_puppeteer_weighs_the_odds(self):
        cpu = make(name="Cpu", level=4, species="Puppeteer")
        easy = foe("Easy", species="Puppeteer", puppet_difficulty=0, control_cost=3)
        battle = strategy([easy], [cpu], first=cpu)
        self.assertEqual(choice(battle, cpu).kind, "control")
        easy.puppet_difficulty = 60  # nothing it can roll reaches this
        self.assertEqual(choice(battle, cpu).kind, "attack")

    def test_dragonborn_weighs_what_an_element_does_to_its_own_weaknesses(self):
        from core.species import ELEMENT_CHART
        fire_weak_to = next(e for e, a in ELEMENT_CHART["FIRE"].items() if a == "weak")
        ok_element = next(e for e in ("ICE", "WATER", "ELECTRIC", "WIND", "GROUND", "LIGHT", "DARK", "PSYCHIC")
                          if ELEMENT_CHART.get(e, {}).get(fire_weak_to, "normal") != "weak" and e != "FIRE")
        cpu = make(name="Cpu", level=4, species="Dragonborn", known_elements=["FIRE", ok_element])
        hero = foe("Hero")
        battle = strategy([hero], [cpu], first=cpu)
        battle.knowledge.saw_element(cpu, fire_weak_to, by=hero)
        mind = Mind(battle, cpu)
        self.assertLess(mind._element_bonus(hero, "FIRE"), mind._element_bonus(hero, ok_element))

    def test_it_does_not_waste_time_on_traversal_forms(self):
        from core.attack_forms import OriginForm
        fly = OriginForm("Fly", "TRAVERSAL", "d", 1, 0, 1.0, 1.0)
        cpu = make(name="Cpu", level=4, species="Origin", known_forms=[slash(), fly])
        battle = strategy([foe("A")], [cpu], first=cpu)
        self.assertNotIn("switch", {o.kind for o in choices(battle, cpu)})


class Level5Ailments(unittest.TestCase):
    def test_it_goes_for_the_inflicter_first(self):
        battle, cpu, a, b = scene_two_foes(5)
        seen(battle, b, Action("Ignite", "d", 1, available_elements=["DARK"], inflict_ailments=[("BURN", 100, "ALL")]))
        self.assertIs(choice(battle, cpu).target, b)

    def test_level_4_has_no_such_preference(self):
        battle, cpu, a, b = scene_two_foes(4)
        seen(battle, b, Action("Ignite", "d", 1, available_elements=["DARK"], inflict_ailments=[("BURN", 100, "ALL")]))
        targets = Counter(o.target.names["English"] for o in choices(battle, cpu, seeds=100))
        self.assertGreater(targets["A"], 20)

    def test_it_stands_out_of_an_inflicters_range(self):
        cpu = make(name="Cpu", level=5, speed=4, known_forms=[slash(name="Bow", range=5)])
        hero = foe("Hero")
        ignite = Action("Ignite", "d", 1, available_elements=["DARK"], inflict_ailments=[("BURN", 100, "ALL")], range=3)
        battle = tactics([hero], [cpu], {cpu: (2, 2), hero: (2, 4)}, rows=6, cols=10)
        seen(battle, hero, ignite)
        for move in choices(battle, cpu):
            self.assertGreater(tile_distance(move.position, (2, 4)), 3)

    def test_it_cures_a_teammate(self):
        cleanse = Action("Cleanse", "d", 1, available_elements=["DARK"], cure_ailments=["FROZEN"], heal_multiplier=0.1)
        mate = make(name="Mate", level=5)
        cpu = make(name="Cpu", level=5, known_forms=[], actions=[cleanse])
        battle = strategy([foe("A")], [cpu, mate], first=cpu)
        battle._add_ailment(mate, "FROZEN", 3)
        self.assertEqual(choice(battle, cpu).targets, [mate])

    def test_level_4_does_not(self):
        cleanse = Action("Cleanse", "d", 1, available_elements=["DARK"], cure_ailments=["FROZEN"], heal_multiplier=0.1, damage_multiplier=1.0)
        mate = make(name="Mate", level=4)
        cpu = make(name="Cpu", level=4, known_forms=[], actions=[cleanse])
        hero = foe("A")
        battle = strategy([hero], [cpu, mate], first=cpu)
        battle._add_ailment(mate, "FROZEN", 3)
        self.assertEqual(choice(battle, cpu).targets, [hero])

    def test_it_pre_buffs_once_it_knows_statuses_are_coming(self):
        tonic = Item("Tonic", "d", 1, stat_modifiers=[("defense", 2, 3)])
        battle, cpu, a, b = scene_two_foes(5, locker=[tonic])
        seen(battle, a, Action("Ignite", "d", 1, available_elements=["DARK"], inflict_ailments=[("BURN", 100, "ALL")]))
        option = choice(battle, cpu)
        self.assertEqual((option.kind, option.target), ("item", cpu))

    def test_level_4_does_not_pre_buff(self):
        tonic = Item("Tonic", "d", 1, stat_modifiers=[("defense", 2, 3)])
        battle, cpu, a, b = scene_two_foes(4, locker=[tonic])
        seen(battle, a, Action("Ignite", "d", 1, available_elements=["DARK"], inflict_ailments=[("BURN", 100, "ALL")]))
        self.assertTrue(all(o.kind == "attack" for o in choices(battle, cpu)))

    def test_it_does_not_buff_twice(self):
        tonic = Item("Tonic", "d", 1, stat_modifiers=[("defense", 2, 3)])
        battle, cpu, a, b = scene_two_foes(5, locker=[tonic])
        seen(battle, a, Action("Ignite", "d", 1, available_elements=["DARK"], inflict_ailments=[("BURN", 100, "ALL")]))
        object.__setattr__(cpu, "stat_modifiers", [("defense", 2, 2)])
        self.assertTrue(all(o.kind == "attack" for o in choices(battle, cpu)))

    def test_it_aims_ailments_at_who_has_not_shown_a_cure(self):
        venom = Action("Venom", "d", 1, available_elements=["DARK"], inflict_ailments=[("FROZEN", 100, "ALL")])
        battle, cpu, a, b = scene_two_foes(5, known_forms=[], actions=[venom])
        seen(battle, a, Action("Cleanse", "d", 1, available_elements=["DARK"], cure_ailments=["BURN"]))
        self.assertEqual(choice(battle, cpu).targets[0], b)

    def test_it_does_not_reapply_what_is_already_on(self):
        venom = Action("Venom", "d", 1, available_elements=["DARK"], damage_multiplier=0.1, inflict_ailments=[("FROZEN", 100, "ALL")])
        battle, cpu, a, b = scene_two_foes(5, known_forms=[], actions=[venom])
        battle._add_ailment(a, "FROZEN", None)
        self.assertEqual(choice(battle, cpu).targets, [b])

    def test_it_uses_items_that_inflict_on_opponents_only(self):
        vial = Item("Vial", "d", 1, inflicts=[("FROZEN", 2)])
        battle, cpu, a, b = scene_two_foes(5, locker=[vial], known_forms=[])
        for option in choices(battle, cpu):
            self.assertEqual(option.kind, "item")
            self.assertIn(option.target, (a, b))


class Level6Cures(unittest.TestCase):
    def kit(self):
        return [Action("Burn It", "d", 2, available_elements=["DARK"], damage_multiplier=0.2, inflict_ailments=[("BURN", 100, "ALL")]),
                Action("Freeze It", "d", 2, available_elements=["DARK"], damage_multiplier=0.2, inflict_ailments=[("FROZEN", 100, "ALL")])]

    def test_it_picks_the_ailment_nobody_has_shown_a_cure_for(self):
        battle, cpu, a, b = scene_two_foes(6, known_forms=[], actions=self.kit())
        # FROZEN is the worse ailment, so this only passes by reading the cure.
        seen(battle, a, Action("Thaw", "d", 1, available_elements=["DARK"], cure_ailments=["FROZEN"]))
        self.assertTrue(all(o.action.name == "Burn It" for o in choices(battle, cpu)))

    def test_level_5_cannot_tell_which_ailment_is_covered(self):
        battle, cpu, a, b = scene_two_foes(5, known_forms=[], actions=self.kit())
        seen(battle, a, Action("Thaw", "d", 1, available_elements=["DARK"], cure_ailments=["FROZEN"]))
        self.assertTrue(all(o.action.name == "Freeze It" for o in choices(battle, cpu)))

    def test_when_everything_is_curable_it_baits_with_the_cheap_one(self):
        kit = [Action("Cheap", "d", 1, available_elements=["DARK"], damage_multiplier=0.2, inflict_ailments=[("BURN", 100, "ALL")]),
               Action("Dear", "d", 8, available_elements=["DARK"], damage_multiplier=0.2, inflict_ailments=[("BURN", 100, "ALL")])]
        battle, cpu, a, b = scene_two_foes(6, known_forms=[], actions=kit)
        seen(battle, a, Action("Douse", "d", 1, available_elements=["DARK"], cure_ailments=["BURN"]))
        self.assertTrue(all(o.action.name == "Cheap" for o in choices(battle, cpu)))

    def test_it_reapplies_right_after_the_bait_was_taken(self):
        battle, cpu, a, b = scene_two_foes(6, known_forms=[], actions=self.kit()[:1])
        seen(battle, a, Action("Douse", "d", 1, available_elements=["DARK"], cure_ailments=["BURN"]))
        battle.knowledge.saw_cure(b, "BURN", battle.round)
        self.assertEqual(choice(battle, cpu).targets, [b])


class Level7Stats(unittest.TestCase):
    def test_it_goes_for_who_its_hits_actually_hurt(self):
        battle, cpu, a, b = scene_two_foes(7, a=dict(defense=9))
        self.assertIs(choice(battle, cpu).target, b)

    def test_level_6_cannot_see_defense(self):
        battle, cpu, a, b = scene_two_foes(6, a=dict(defense=9))
        targets = Counter(o.target.names["English"] for o in choices(battle, cpu, seeds=100))
        self.assertGreater(targets["A"], 20)

    def test_it_goes_for_who_is_easier_to_hit(self):
        battle, cpu, a, b = scene_two_foes(7, a=dict(dexterity=18), b=dict(dexterity=4))
        self.assertIs(choice(battle, cpu).target, b)

    def test_it_goes_for_the_biggest_damage_threat(self):
        battle, cpu, a, b = scene_two_foes(7, a=dict(strength=60))
        self.assertIs(choice(battle, cpu).target, a)

    def test_expected_damage_per_cost_picks_the_efficient_form(self):
        cheap, dear = slash(name="Cheap"), slash(name="Dear", damage_multiplier=1.4, cost=2)
        cpu = make(name="Cpu", level=7, known_forms=[cheap, dear], attack_limit=2)
        battle = strategy([foe("A")], [cpu], first=cpu)
        self.assertEqual(choice(battle, cpu).form.name, "Cheap")

    def test_it_commits_to_a_kill_it_is_sure_of(self):
        # Estimated max health is 30-50 and this does about 70, so it's sure of the one-shot.
        big = slash(name="Big", damage_multiplier=7.0)
        battle, cpu, a, b = scene_two_foes(7, a=dict(health=40), b=dict(health=400), known_forms=[big])
        self.assertIs(choice(battle, cpu).target, a)

    def test_its_gambles_sometimes_backfire(self):
        # True max health 60, and this averages under 60, so it isn't really a one-shot. A CPU that
        # has guessed low commits to it anyway; one that hasn't, doesn't.
        big = slash(name="Big", damage_multiplier=5.5)
        battle, cpu, a, b = scene_two_foes(7, a=dict(health=60), b=dict(health=600), known_forms=[big])
        committed = []
        for seed in range(200):
            random.seed(seed)
            battle.knowledge.biases.clear()
            mind = Mind(battle, cpu)
            damage = mind.expected_damage(a, big.damage_multiplier, None)
            self.assertLess(damage, 60)
            estimate = mind.view.stat(a, "max_health")
            committed.append(mind._kill_certainty(a, "max_health", estimate, damage) >= 0.8)
        self.assertTrue(any(committed))
        self.assertFalse(all(committed))

    def test_it_does_not_know_current_health(self):
        battle, cpu, a, b = scene_two_foes(7)
        a.health = 1
        targets = Counter(o.target.names["English"] for o in choices(battle, cpu, seeds=100))
        self.assertGreater(targets["B"], 20)


class Level8Health(unittest.TestCase):
    def test_it_finishes_off_the_low_health_target(self):
        battle, cpu, a, b = scene_two_foes(8)
        a.health = 5
        self.assertIs(choice(battle, cpu).target, a)

    def test_it_prefers_the_weak_even_without_a_kill(self):
        battle, cpu, a, b = scene_two_foes(8, a=dict(health=100), b=dict(health=100))
        a.health = 40
        self.assertIs(choice(battle, cpu).target, a)

    def test_it_avoids_overkill(self):
        small, huge = slash(name="Small"), slash(name="Huge", damage_multiplier=30.0)
        cpu = make(name="Cpu", level=8, known_forms=[small, huge])
        hero = foe("A", health=100)
        hero.health = 3
        battle = strategy([hero], [cpu], first=cpu)
        mind = Mind(battle, cpu)
        random.seed(1)
        small_bonus = mind._kill_bonus(hero, mind.expected_damage(hero, 1.0, None))
        huge_bonus = mind._kill_bonus(hero, mind.expected_damage(hero, 30.0, None))
        self.assertGreater(small_bonus, huge_bonus)

    def test_it_does_not_imbue_when_a_plain_hit_kills(self):
        cpu = make(name="Cpu", level=8, known_elements=["FIRE"])
        hero = foe("A")
        hero.health = 5
        battle = strategy([hero], [cpu], first=cpu)
        battle.knowledge.saw_element(hero, "FIRE", by=cpu)
        self.assertIsNone(choice(battle, cpu).element)

    def test_it_times_burst_to_estimated_health(self):
        burst = Action("Burst", "d", 3, available_elements=["DARK"], hits=3)
        cpu = make(name="Cpu", level=8, actions=[burst])
        hero = foe("A", health=100, dexterity=0)
        hero.health = 22  # one Slash won't do it (about 10); three hits of Burst will (about 31)
        battle = strategy([hero], [cpu], first=cpu)
        self.assertEqual(choice(battle, cpu).kind, "action")

    def test_it_punishes_right_after_a_heal(self):
        battle, cpu, a, b = scene_two_foes(8, a=dict(health=100), b=dict(health=100))
        a.health, b.health = 90, 90
        battle.knowledge.saw_heal(b, b, battle.round)
        self.assertIs(choice(battle, cpu).target, b)

    def test_it_goes_for_who_it_has_seen_healing(self):
        battle, cpu, a, b = scene_two_foes(8)
        battle.knowledge.saw_heal(b, a, -5)  # long enough ago that it isn't a heal to punish on A
        self.assertIs(choice(battle, cpu).target, b)

    def test_level_7_does_not_single_out_the_healer(self):
        battle, cpu, a, b = scene_two_foes(7)
        battle.knowledge.saw_heal(b, a, -5)
        random.seed(1)
        mind = Mind(battle, cpu)
        healer_threat, other_threat = mind.threat(b), mind.threat(a)
        cpu.CPU_diff = 8
        mind = Mind(battle, cpu)
        self.assertGreater(mind.threat(b) - mind.threat(a), healer_threat - other_threat)

    def test_its_misjudgments_can_call_a_healthy_target_killable(self):
        big = slash(name="Big", damage_multiplier=4.5)  # averages just under 48
        battle, cpu, a, b = scene_two_foes(8, a=dict(health=48), known_forms=[big])
        verdicts = set()
        for seed in range(200):
            random.seed(seed)
            battle.knowledge.biases.clear()
            mind = Mind(battle, cpu)
            estimate = mind.view.health(a)
            verdicts.add(mind._kill_certainty(a, "health", estimate, mind.expected_damage(a, 4.5, None)) >= 0.8)
        self.assertEqual(verdicts, {True, False})


class Level9Analyst(unittest.TestCase):
    def test_it_plans_a_team_kill(self):
        mate = make(name="Mate", level=9, strength=40)
        cpu = make(name="Cpu", level=9)
        a, b = foe("A", health=60), foe("B", health=60)
        a.health = 30    # more than it can do alone, but not with Mate's help
        b.health = 60
        battle = strategy([a, b], [cpu, mate], first=cpu)
        self.assertIs(choice(battle, cpu).target, a)

    def test_level_8_does_not_count_on_teammates(self):
        mate = make(name="Mate", level=8, strength=40)
        cpu = make(name="Cpu", level=8)
        hero = foe("A", health=100)
        hero.health = 30  # too much for one hit (about 10), not for the two of them (about 40)
        battle = strategy([hero], [cpu, mate], first=cpu)
        mind = Mind(battle, cpu)
        random.seed(1)
        alone = mind._kill_bonus(hero, mind.expected_damage(hero, 1.0, None))
        cpu_nine = make(name="Nine", level=9)
        battle_nine = strategy([hero], [cpu_nine, mate], first=cpu_nine)
        mind_nine = Mind(battle_nine, cpu_nine)
        self.assertGreater(mind_nine._kill_bonus(hero, mind_nine.expected_damage(hero, 1.0, None)), alone)

    def test_a_combo_exploits_what_a_teammate_set_up(self):
        # BURN is technical against WIND: hitting a burning target with WIND is worth 1.5x.
        cpu = make(name="Cpu", level=9, known_elements=["WIND", "ICE"])
        a, b = foe("A"), foe("B")
        battle = strategy([a, b], [cpu], first=cpu)
        for hero in (a, b):
            for element in ("WIND", "ICE", "BASIC"):
                battle.knowledge.saw_element(hero, element, by=cpu)
        battle._add_ailment(a, "BURN", None)
        option = choice(battle, cpu)
        self.assertEqual((option.target, option.element), (a, "WIND"))

    def test_level_8_does_not_see_the_combo(self):
        cpu = make(name="Cpu", level=8, known_elements=["WIND"])
        hero = foe("A")
        battle = strategy([hero], [cpu], first=cpu)
        battle.knowledge.saw_element(hero, "WIND", by=cpu)
        battle._add_ailment(hero, "BURN", None)
        mind = Mind(battle, cpu)
        self.assertEqual(mind.expected_damage(hero, 1.0, "WIND"), mind.expected_damage(hero, 1.0, None))

    def test_it_favors_the_ailment_a_teammate_can_exploit(self):
        kit = [Action("Burn It", "d", 2, available_elements=["DARK"], damage_multiplier=0.2, inflict_ailments=[("BURN", 100, "ALL")]),
               Action("Poison It", "d", 2, available_elements=["DARK"], damage_multiplier=0.2, inflict_ailments=[("POISON", 100, "ALL")])]
        mate = make(name="Mate", level=9, known_elements=["WIND"])
        cpu = make(name="Cpu", level=9, known_forms=[], actions=kit)
        battle = strategy([foe("A")], [cpu, mate], first=cpu)
        self.assertEqual(choice(battle, cpu).action.name, "Burn It")

    def test_one_threat_score_takes_everything_in(self):
        battle, cpu, a, b = scene_two_foes(9, known_elements=["FIRE"], a=dict(element_affinities={"FIRE": "weak"}))
        battle.knowledge.saw_element(a, "FIRE", by=cpu)
        random.seed(1)
        self.assertGreater(Mind(battle, cpu).threat(a), Mind(battle, cpu).threat(b))


class Level10Oracle(unittest.TestCase):
    def inflict(self, battle, source, victim, ailment="FROZEN"):
        seen(battle, source, Action("Set Up", "d", 1, available_elements=["DARK"], inflict_ailments=[(ailment, 100, "ALL")]))
        battle._add_ailment(victim, ailment, None, source=source)
        battle.knowledge.saw_inflict(source, victim, ailment, battle.round)

    def test_it_goes_after_who_set_something_up(self):
        mate = make(name="Mate", level=10)
        cpu = make(name="Cpu", level=10)
        setter, other = foe("Setter"), foe("Other")
        battle = strategy([setter, other], [cpu, mate], first=cpu)
        self.inflict(battle, setter, mate)
        self.assertIs(choice(battle, cpu).target, setter)

    def test_level_9_does_not_read_it_as_a_setup(self):
        mate = make(name="Mate", level=9)
        cpu = make(name="Cpu", level=9)
        setter, other = foe("Setter"), foe("Other")
        battle = strategy([setter, other], [cpu, mate], first=cpu)
        self.inflict(battle, setter, mate)
        self.assertEqual(Mind(battle, cpu).view.setups(), [])

    def test_it_takes_off_what_was_set_up(self):
        thaw = Action("Thaw", "d", 1, available_elements=["DARK"], cure_ailments=["FROZEN"], heal_multiplier=0.1, damage_multiplier=0.1)
        mate = make(name="Mate", level=10)
        cpu = make(name="Cpu", level=10, known_forms=[], actions=[thaw])
        setter = foe("Setter")
        battle = strategy([setter], [cpu, mate], first=cpu)
        self.inflict(battle, setter, mate)
        self.assertEqual(choice(battle, cpu).targets, [mate])

    def test_it_spots_a_combo_before_it_lands(self):
        one, two, other = foe("One"), foe("Two"), foe("Other")
        cpu = make(name="Cpu", level=10)
        battle = strategy([one, two, other], [cpu], first=cpu)
        seen(battle, one, Action("Ignite", "d", 1, available_elements=["DARK"], inflict_ailments=[("BURN", 100, "ALL")]))
        battle.knowledge.saw_element(cpu, "WIND", by=two)  # BURN is technical against WIND
        random.seed(1)
        self.assertGreater(Mind(battle, cpu).threat(one) - 0.75, Mind(battle, cpu).threat(other))

    def test_it_keeps_ap_in_reserve(self):
        cpu = make(name="Cpu", level=10, known_elements=["FIRE"], technique=7)  # imbuing leaves 4, under 6
        hero = foe("A", health=500)
        battle = strategy([hero], [cpu], first=cpu)
        battle.knowledge.saw_element(hero, "FIRE", by=cpu)
        at_ten = Mind(battle, cpu)._ap_cost(3)
        cpu.CPU_diff = 9
        self.assertGreater(at_ten, Mind(battle, cpu)._ap_cost(3))

    def test_it_holds_the_big_one_until_the_party_commits(self):
        burst = Action("Burst", "d", 1, available_elements=["DARK"], hits=2, damage_multiplier=1.5)
        cpu = make(name="Cpu", level=10, actions=[burst], technique=20)
        hero = foe("A", health=500, dexterity=0)
        battle = strategy([hero], [cpu], first=cpu)
        mind = Mind(battle, cpu)
        random.seed(1)
        from core.cpu.decide import Option
        held = mind._score_action(Option("action", targets=[hero], action=burst))
        battle.knowledge.saw_action(hero, Action("Anything", "d", 1, available_elements=["DARK"]), battle.round)
        released = mind._score_action(Option("action", targets=[hero], action=burst))
        self.assertGreater(released, held)

    def test_it_holds_its_guard_until_the_party_commits(self):
        cpu = make(name="Cpu", level=10)
        hero = foe("A")
        battle = strategy([hero], [cpu], first=cpu)
        from core.cpu.decide import Option
        held = Mind(battle, cpu)._score_guard(Option("guard"))
        battle.knowledge.saw_action(hero, Action("Anything", "d", 1, available_elements=["DARK"]), battle.round)
        self.assertGreater(Mind(battle, cpu)._score_guard(Option("guard")), held)

    def test_it_punishes_who_just_committed(self):
        battle, cpu, a, b = scene_two_foes(10)
        battle.knowledge.saw_action(b, Action("Anything", "d", 1, available_elements=["DARK"]), battle.round)
        self.assertIs(choice(battle, cpu, at_least=0.6).target, b)

    def test_above_ten_plays_the_same(self):
        for level in (10, 11, 500):
            battle, cpu, a, b = scene_two_foes(level)
            battle.knowledge.saw_action(b, Action("Anything", "d", 1, available_elements=["DARK"]), battle.round)
            self.assertIs(choice(battle, cpu, at_least=0.6).target, b)


class ATurnAlwaysEnds(unittest.TestCase):
    def test_nothing_to_do_means_it_passes(self):
        use_dice(self)
        cpu = make(name="Cpu", level=5, known_forms=[])
        hero = foe("Hero")
        battle = strategy([hero], [cpu], first=cpu)
        battle.guard = lambda c: type("O", (), {"success": False})()
        run(battle.take_ai_turn())
        self.assertIs(battle.current.character, hero)

    def test_a_turn_stops_at_the_step_limit(self):
        use_dice(self)
        cpu = make(name="Cpu", level=2, known_forms=[])
        hero = foe("Hero")
        battle = tactics([hero], [cpu], {cpu: (0, 0), hero: (5, 5)})
        from core.cpu import decide
        limit = decide.MAX_STEPS_PER_TURN
        self.addCleanup(setattr, decide, "MAX_STEPS_PER_TURN", limit)
        decide.MAX_STEPS_PER_TURN = 0
        run(battle.take_ai_turn())
        self.assertIs(battle.current.character, hero)

    def test_on_step_runs_after_each_thing_it_does(self):
        use_dice(self)
        steps = []

        async def count():
            steps.append(1)

        cpu = make(name="Cpu", level=2, speed=4)
        hero = foe("Hero")
        battle = tactics([hero], [cpu], {cpu: (0, 0), hero: (0, 4)})
        run(battle.take_ai_turn(count))
        self.assertEqual(len(steps), 2)  # walk, then attack

    def test_stopping_at_a_step_and_coming_back_finishes_the_same_turn(self):
        use_dice(self)

        class Stop(Exception):
            pass

        async def stop():
            raise Stop

        cpu = make(name="Cpu", level=2, speed=4)
        hero = foe("Hero")
        battle = tactics([hero], [cpu], {cpu: (0, 0), hero: (0, 4)})
        with self.assertRaises(Stop):
            run(battle.take_ai_turn(stop))
        self.assertIs(battle.current.character, cpu)  # walked, hasn't attacked
        run(battle.take_ai_turn())
        self.assertIs(battle.current.character, hero)
        self.assertEqual(battle._combatant_for(cpu).cpu_moves, 1)

    def test_it_does_not_walk_forever(self):
        use_dice(self)
        cpu = make(name="Cpu", level=2, speed=2, known_forms=[])
        hero = foe("Hero")
        battle = tactics([hero], [cpu], {cpu: (0, 0), hero: (5, 5)})
        run(battle.take_ai_turn())
        self.assertIs(battle.current.character, hero)

    def test_a_taunted_cpu_only_goes_for_its_taunter(self):
        battle, cpu, a, b = scene_two_foes(8)
        battle._add_ailment(cpu, "TAUNTED", 3, source=b)
        a.health = 1
        self.assertIs(choice(battle, cpu).target, b)


if __name__ == "__main__":
    unittest.main()
