"""The rules the CPU work added to the engine, which apply to people just the same: terrain,
path-based movement, curing on a landed hit, and a CPU Puppeteer playing a taken-over turn."""
import unittest

from tests.support import Dice, foe, make, run, slash, strategy, tactics, use_dice
from core.battle import Battle, BattleType
from core.grid import Grid, SquareType
from core.models import Action, CPUEnemy, DemonCharacter, DemonEnemy, Item

DIFFICULT, DANGEROUS, VOID = SquareType.DIFFICULT, SquareType.DANGEROUS, SquareType.EMPTY


class Movement(unittest.TestCase):
    def setUp(self):
        self.hero = foe("Hero", speed=4)
        self.orc = make(DemonEnemy, "Orc")

    def scene(self, terrain=None, hero_at=(0, 0), orc_at=(5, 5), **kw):
        return tactics([self.hero], [self.orc], {self.hero: hero_at, self.orc: orc_at},
                       first=self.hero, terrain=terrain, **kw)

    def test_plain_tiles_cost_one_each_and_diagonals_count_as_one(self):
        battle = self.scene()
        self.assertTrue(battle.move(self.hero, (2, 2)).success)
        self.assertEqual(battle.movement_remaining(self.hero), 2)

    def test_movement_is_spent_for_good_even_walking_back(self):
        battle = self.scene()
        battle.move(self.hero, (2, 2))
        battle.move(self.hero, (0, 0))
        self.assertEqual(battle.movement_remaining(self.hero), 0)
        self.assertEqual(battle.move(self.hero, (0, 1)).reason, "too_far")

    def test_speed_resets_next_turn(self):
        battle = self.scene()
        battle.move(self.hero, (2, 2))
        battle.pass_turn(self.hero)
        battle.pass_turn(self.orc)
        self.assertEqual(battle.movement_remaining(self.hero), 4)

    def test_difficult_costs_two_to_enter(self):
        battle = self.scene({(0, 1): DIFFICULT, (1, 0): DIFFICULT, (1, 1): DIFFICULT})
        battle.move(self.hero, (0, 1))
        self.assertEqual(battle.movement_remaining(self.hero), 2)

    def test_a_route_of_difficult_tiles_can_be_too_far(self):
        wall = {(r, 1): DIFFICULT for r in range(6)} | {(r, 2): DIFFICULT for r in range(6)}
        wall |= {(r, 3): DIFFICULT for r in range(6)}
        battle = self.scene(wall)
        self.assertEqual(battle.move(self.hero, (0, 3)).reason, "too_far")   # 2+2+2 = 6 > 4
        self.assertTrue(battle.move(self.hero, (0, 2)).success)

    def test_cheapest_route_goes_around_difficult_tiles(self):
        battle = self.scene({(0, 1): DIFFICULT})
        route = battle.routes((0, 0))[(0, 2)]
        self.assertEqual(route.cost, 2)
        self.assertNotIn((0, 1), route.path)

    def test_routes_go_around_void(self):
        wall = {(r, 1): VOID for r in range(5)}
        battle = self.scene(wall, hero_at=(0, 0), orc_at=(0, 5), rows=6)
        self.assertEqual(battle.routes((0, 0))[(0, 2)].cost, 10)  # down to row 5, across, and back up
        self.assertEqual(battle.move(self.hero, (0, 2)).reason, "too_far")

    def test_routes_go_around_occupied_tiles(self):
        ally = foe("Ally")
        battle = tactics([self.hero, ally], [self.orc], {self.hero: (0, 0), ally: (0, 1), self.orc: (1, 1)},
                         first=self.hero, rows=3, cols=3)
        self.assertNotIn((0, 1), battle.routes((0, 0))[(0, 2)].path)
        self.assertEqual(battle.routes((0, 0))[(0, 2)].cost, 4)  # down and around the two in the way

    def test_nothing_in_the_way_of_being_walled_in(self):
        wall = {(r, 1): VOID for r in range(6)}
        battle = self.scene(wall, orc_at=(0, 5))
        self.assertEqual(battle.move(self.hero, (0, 2)).reason, "no_path")

    def test_void_and_occupied_tiles_are_refused(self):
        battle = self.scene({(0, 1): VOID}, orc_at=(1, 1))
        self.assertEqual(battle.move(self.hero, (0, 1)).reason, "invalid_tile")
        self.assertEqual(battle.move(self.hero, (1, 1)).reason, "occupied")

    def test_ties_go_to_the_route_with_fewer_hazards(self):
        # (0,0) to (0,2) through either (0,1) [Dangerous] or (1,1): same cost, one is safe.
        battle = self.scene({(0, 1): DANGEROUS})
        route = battle.routes((0, 0))[(0, 2)]
        self.assertEqual((route.cost, route.hazards), (2, 0))
        battle.move(self.hero, (0, 2))
        self.assertEqual(self.hero.health, 60)

    def test_refusal_helper_matches_the_real_thing(self):
        battle = self.scene({(0, 1): VOID})
        self.assertEqual(battle.move_refusal(self.hero, (0, 1)), "invalid_tile")
        self.assertIsNone(battle.move_refusal(self.hero, (1, 1)))

    def test_locked_still_blocks_moving(self):
        battle = self.scene()
        battle._add_ailment(self.hero, "LOCKED", 2)
        self.assertEqual(battle.move(self.hero, (0, 1)).reason, "locked")


class Hazards(unittest.TestCase):
    def setUp(self):
        self.hero = foe("Hero", speed=6, health=60)
        self.orc = make(DemonEnemy, "Orc")

    def scene(self, terrain, **kw):
        return tactics([self.hero], [self.orc], {self.hero: (0, 0), self.orc: (5, 5)},
                       first=self.hero, terrain=terrain, **kw)

    def test_entering_deals_a_tenth_of_max_health(self):
        battle = self.scene({(0, 1): DANGEROUS})
        battle.move(self.hero, (0, 1))
        self.assertEqual(self.hero.health, 54)

    def test_defense_reduces_it(self):
        self.hero.defense = 2
        battle = self.scene({(0, 1): DANGEROUS})
        battle.move(self.hero, (0, 1))
        self.assertEqual(self.hero.health, 56)

    def test_basic_immunity_stops_it(self):
        self.hero.element_affinities = {"BASIC": "immune"}
        battle = self.scene({(0, 1): DANGEROUS})
        battle.move(self.hero, (0, 1))
        self.assertEqual(self.hero.health, 60)

    def test_every_tile_on_the_way_counts_and_there_is_no_way_around(self):
        hazard_field = {(r, c): DANGEROUS for r in range(6) for c in range(1, 3)}
        battle = self.scene(hazard_field)
        battle.move(self.hero, (0, 3))
        self.assertEqual(self.hero.health, 48)

    def test_standing_on_one_does_nothing_further(self):
        battle = self.scene({(0, 1): DANGEROUS})
        battle.move(self.hero, (0, 1))
        battle.pass_turn(self.hero)
        battle.pass_turn(self.orc)
        self.assertEqual(self.hero.health, 54)

    def test_it_can_kill_and_that_ends_the_turn(self):
        self.hero.health = 3
        battle = self.scene({(0, 1): DANGEROUS, (0, 2): DANGEROUS, (1, 0): DANGEROUS, (1, 1): DANGEROUS,
                             (1, 2): DANGEROUS})
        battle.move(self.hero, (0, 2))
        self.assertEqual(self.hero.health, 0)
        self.assertEqual(battle.position_of(self.hero), (0, 1))  # stopped where it fell
        self.assertTrue(battle.is_over())

    def test_forced_movement_onto_one_triggers_it(self):
        use_dice(self)
        shove = Action("Shove", "d", 1, available_elements=["DARK"], target_move=(1, "forward"))
        pusher = make(DemonEnemy, "Pusher", actions=[shove])
        victim = foe("Victim", health=60)
        battle = tactics([victim], [pusher], {pusher: (0, 0), victim: (1, 0)}, first=pusher,
                         terrain={(2, 0): DANGEROUS}, facing={pusher: "down"})
        run(battle.use_action(pusher, [victim], shove))
        self.assertEqual(battle.position_of(victim), (2, 0))
        self.assertEqual(victim.health, 60 - 14 - 6)

    def test_forced_movement_stops_at_void_without_hurting(self):
        use_dice(self)
        shove = Action("Shove", "d", 1, available_elements=["DARK"], target_move=(2, "forward"))
        pusher = make(DemonEnemy, "Pusher", actions=[shove])
        victim = foe("Victim", health=60)
        battle = tactics([victim], [pusher], {pusher: (0, 0), victim: (1, 0)}, first=pusher,
                         terrain={(2, 0): VOID}, facing={pusher: "down"})
        run(battle.use_action(pusher, [victim], shove))
        self.assertEqual(battle.position_of(victim), (1, 0))
        self.assertEqual(victim.health, 46)

    def test_self_move_onto_one_hurts_the_user(self):
        use_dice(self)
        leap = Action("Leap", "d", 1, available_elements=["DARK"], self_move=(1, "forward"))
        leaper = make(DemonEnemy, "Leaper", actions=[leap])
        victim = foe("Victim")
        battle = tactics([victim], [leaper], {leaper: (0, 0), victim: (0, 1)}, first=leaper,
                         terrain={(1, 0): DANGEROUS}, facing={leaper: "down"})
        run(battle.use_action(leaper, [victim], leap))
        self.assertEqual(leaper.health, 54)


class Curing(unittest.TestCase):
    def scene(self, d20):
        use_dice(self, d20=d20)
        self.cleanse = Action("Cleanse", "d", 1, available_elements=["DARK"], cure_ailments=["BURN", "POISON"], hits=2)
        self.healer = foe("Healer", actions=[self.cleanse])
        self.patient = foe("Patient")
        self.other = make(DemonEnemy, "Other")
        battle = strategy([self.healer, self.patient], [self.other], first=self.healer)
        battle._add_ailment(self.patient, "BURN", 3)
        battle._add_ailment(self.patient, "FROZEN", 3)
        return battle

    def test_a_landed_hit_cures_the_listed_ailments(self):
        battle = self.scene(d20=15)
        run(battle.use_action(self.healer, [self.patient], self.cleanse))
        self.assertFalse(self.patient.has_ailment("BURN"))

    def test_only_the_listed_ailments(self):
        battle = self.scene(d20=15)
        run(battle.use_action(self.healer, [self.patient], self.cleanse))
        self.assertTrue(self.patient.has_ailment("FROZEN"))

    def test_a_miss_cures_nothing(self):
        # A cure on a teammate is a heal, which never misses, so this is a cure aimed at an enemy.
        battle = self.scene(d20=-20)
        battle._add_ailment(self.other, "BURN", 3)
        run(battle.use_action(self.healer, [self.other], self.cleanse))
        self.assertTrue(self.other.has_ailment("BURN"))

    def test_a_cure_on_a_teammate_lands_even_on_a_natural_1(self):
        battle = self.scene(d20=-20)
        run(battle.use_action(self.healer, [self.patient], self.cleanse))
        self.assertFalse(self.patient.has_ailment("BURN"))

    def test_every_stacked_copy_comes_off(self):
        battle = self.scene(d20=15)
        battle._add_ailment(self.patient, "BURN", 2)
        run(battle.use_action(self.healer, [self.patient], self.cleanse))
        self.assertFalse(self.patient.has_ailment("BURN"))

    def test_curing_taunted_clears_who_they_were_taunted_by(self):
        taunt_cure = Action("Calm", "d", 1, available_elements=["DARK"], cure_ailments=["TAUNTED"])
        use_dice(self)
        healer = foe("Healer", actions=[taunt_cure])
        patient = foe("Patient")
        taunter = make(DemonEnemy, "Taunter")
        battle = strategy([healer, patient], [taunter], first=healer)
        battle._add_ailment(patient, "TAUNTED", 3, source=taunter)
        run(battle.use_action(healer, [patient], taunt_cure))
        self.assertIsNone(patient.taunted_by)


class Inflicting(unittest.TestCase):
    """An Action's ailment has its own d100 (1-100, never raised to 50 like the hit's), rolled
    only when a hit lands that one of its ailments can come from."""

    def scene(self, d100s, action):
        rolls = list(d100s)
        self.d100_calls = 0

        async def dice(sides, bonus, *characters, advantage=0, **_):
            if sides == 100:
                self.d100_calls += 1
                return [rolls.pop(0) for _ in characters]
            return [15 for _ in characters]

        import core.battle as battle_module
        original = battle_module.prompt_roll
        battle_module.prompt_roll = dice
        self.addCleanup(setattr, battle_module, "prompt_roll", original)
        self.user = foe("User", actions=[action])
        self.target = make(DemonEnemy, "Target")
        return strategy([self.user], [self.target], first=self.user)

    def test_a_low_chance_can_land(self):
        ignite = Action("Ignite", "d", 1, available_elements=["FIRE"], inflict_ailments=[("BURN", 30, "ALL")])
        battle = self.scene([100, 30], ignite)  # the hit's d100, then the ailment's
        run(battle.use_action(self.user, [self.target], ignite))
        self.assertTrue(self.target.has_ailment("BURN"))
        self.assertEqual(self.d100_calls, 2)

    def test_it_does_not_use_the_hits_d100(self):
        ignite = Action("Ignite", "d", 1, available_elements=["FIRE"], inflict_ailments=[("BURN", 30, "ALL")])
        battle = self.scene([10, 31], ignite)  # a hit d100 of 10 (raised to 60), then 31: no burn
        run(battle.use_action(self.user, [self.target], ignite))
        self.assertFalse(self.target.has_ailment("BURN"))

    def test_no_extra_roll_for_a_hit_it_cannot_come_from(self):
        frost = Action("Frost", "d", 1, available_elements=["ICE"], hits=2, inflict_ailments=[("FROZEN", 100, [1])])
        battle = self.scene([100, 100, 100], frost)  # hit 1, hit 2, then hit 2's ailment roll
        run(battle.use_action(self.user, [self.target], frost))
        self.assertEqual(self.d100_calls, 3)
        self.assertTrue(self.target.has_ailment("FROZEN"))


class CPUPuppeteer(unittest.TestCase):
    def scene(self, puppet_difficulty=0, roll=15):
        use_dice(self, d20=roll)
        self.pup = make(CPUEnemy, "Pup", level=4, species="Puppeteer", known_forms=[])
        self.friend = make(CPUEnemy, "Friend", level=1, known_forms=[], health=30)
        self.hero = foe("Hero", puppet_difficulty=puppet_difficulty, control_cost=3)
        self.other = foe("Other")
        return strategy([self.hero, self.other], [self.pup, self.friend], first=self.pup)

    def test_it_takes_control_on_its_own_turn(self):
        battle = self.scene()
        run(battle.take_ai_turn())
        self.assertIs(self.hero.controlled_by, self.pup)

    def test_the_taken_over_turn_is_played_by_the_cpu(self):
        battle = self.scene()
        run(battle.take_ai_turn())
        battle.turn_order = [battle._combatant_for(c) for c in (self.pup, self.hero, self.friend, self.other)]
        battle.turn_index = 0
        battle.next_turn()
        self.assertIs(battle.current.character, self.hero)
        self.assertTrue(battle.current_is_ai)

    def test_the_puppet_acts_for_the_puppeteers_side_and_is_then_released(self):
        battle = self.scene()
        run(battle.take_ai_turn())
        battle.turn_order = [battle._combatant_for(c) for c in (self.pup, self.hero, self.friend, self.other)]
        battle.turn_index = 0
        battle.next_turn()
        self.other_health = self.other.health
        run(battle.take_ai_turn())
        self.assertLess(self.other.health, 60)              # hit its own former teammate
        self.assertEqual(self.pup.health, 60)
        self.assertIsNone(self.hero.controlled_by)          # released once that turn was over
        self.assertIsNot(battle.current.character, self.hero)

    def test_a_person_taking_over_a_cpu_still_plays_it_by_hand(self):
        use_dice(self)
        person = make(DemonCharacter, "Person", species="Puppeteer")
        wolf = make(CPUEnemy, "Wolf", level=5, species="Wolf", control_cost=3, puppet_difficulty=0)
        battle = strategy([person], [wolf], first=person)
        run(battle.take_control(person, wolf))
        self.assertIs(battle.current.character, wolf)
        self.assertFalse(battle.current_is_ai)

    def test_a_failed_roll_means_nothing_is_taken_over(self):
        battle = self.scene(puppet_difficulty=999)
        self.hero.control_cost = 3
        run(battle.take_control(self.pup, self.hero))
        self.assertIsNone(self.hero.controlled_by)


class SkillRanks(unittest.TestCase):
    def test_each_rank_adds_the_proficiency_bonus_and_incompetence_takes_it_away(self):
        import core.store as store
        store.characters.clear()
        hero = make(DemonCharacter, "Hero", dexterity=14, proficiency_bonus=3,
                    proficencies={"Stealth": -1, "Acrobatics": 2})
        self.assertEqual(hero.get_skill_bonus("Stealth"), 2 - 3)        # incompetent
        self.assertEqual(hero.get_skill_bonus("Sleight of Hand"), 2)    # untrained
        self.assertEqual(hero.get_skill_bonus("Acrobatics"), 2 + 6)     # expertise


class StartingActionPoints(unittest.TestCase):
    """Everyone starts every battle with exactly their Technique in AP: none carried over from a
    previous battle, none from the action meter."""

    def test_technique_is_the_starting_ap(self):
        a, b = foe("A", technique=7), make(DemonEnemy, "B", technique=13)
        strategy([a], [b], first=a)
        self.assertEqual((a.action_points, b.action_points), (7, 13))

    def test_nothing_carries_over_from_the_last_battle(self):
        a, b = foe("A", technique=7), make(DemonEnemy, "B")
        strategy([a], [b], first=a)
        object.__setattr__(a, "action_points", 2)
        object.__setattr__(a, "action_meter", 90.0)
        strategy([a], [b], first=a)
        self.assertEqual((a.action_points, a.action_meter), (7, 0.0))


class GainingActionPoints(unittest.TestCase):
    """Every turn taken ends with half the character's Technique (rounded down) in AP, and a plain
    attack's or counter's meter gain is ×5 (Technique × d100/100 × 5; 100 meter = 1 AP)."""

    def test_a_turn_ends_with_half_technique(self):
        a, b = foe("A", technique=7), make(DemonEnemy, "B", technique=13)
        battle = strategy([a], [b], first=a)
        battle.pass_turn(a)
        self.assertEqual(a.action_points, 7 + 3)
        battle.pass_turn(b)
        self.assertEqual((a.action_points, b.action_points), (10, 13 + 6))

    def test_a_turn_skipped_while_down_gives_nothing(self):
        a, b = foe("A", technique=8), make(DemonEnemy, "B")
        battle = strategy([a], [b], first=b)
        battle._combatant_for(a).standing = "knocked_out"
        battle._gain_turn_end_ap(a)
        self.assertEqual(a.action_points, 8)

    def test_a_hit_fills_five_times_the_meter(self):
        use_dice(self, d20=15, d100=100)
        a, b = foe("A", technique=10, attack_limit=2), make(DemonEnemy, "B", health=500)
        battle = strategy([a], [b], first=a)
        run(battle.attack(a, b, a.known_forms[0]))
        self.assertEqual((a.action_points, a.action_meter), (10, 50.0))
        run(battle.attack(a, b, a.known_forms[0]))   # 100 meter: +1 AP, then the turn ends: +5
        self.assertEqual((a.action_points, a.action_meter), (10 + 1 + 5, 0.0))


class Refusals(unittest.TestCase):
    """The refusal helpers are the methods' own checks, not a second copy of them."""

    def test_attack(self):
        use_dice(self)
        hero, orc = foe("Hero"), make(DemonEnemy, "Orc")
        battle = strategy([hero], [orc], first=orc)
        self.assertEqual(battle.attack_refusal(hero, orc, slash()), "not_your_turn")
        self.assertEqual(run(battle.attack(hero, orc, slash())).reason, "not_your_turn")
        self.assertEqual(battle.attack_refusal(orc, hero, slash(), "FIRE"), "unknown_element")
        self.assertIsNone(battle.attack_refusal(orc, hero, slash()))

    def test_attack_range_can_be_ignored(self):
        hero, orc = foe("Hero"), make(DemonEnemy, "Orc")
        battle = tactics([hero], [orc], {hero: (0, 0), orc: (5, 5)})
        self.assertEqual(battle.attack_refusal(orc, hero, slash()), "out_of_range")
        self.assertIsNone(battle.attack_refusal(orc, hero, slash(), ignore_range=True))

    def test_item_guard_and_action(self):
        hero, orc = foe("Hero"), make(DemonEnemy, "Orc", technique=1, attack_limit=2)
        big = Action("Big", "d", 5, available_elements=["DARK"])
        battle = strategy([hero], [orc], first=orc)
        self.assertEqual(battle.action_refusal(orc, [hero], big), "no_action_points")
        self.assertIsNone(battle.guard_refusal(orc))
        self.assertIsNone(battle.item_refusal(orc, hero))
        battle.use_item(orc, orc, Item("Tonic", "d", 1, stat_modifiers=[("strength", 1, 2)]))
        self.assertEqual(battle.item_refusal(orc, hero), "already_used_item")


class EvadingTrainsSpeed(unittest.TestCase):
    """An attack that misses although its to-hit result was over 10 gives the target 1 speed exp."""

    def scene(self, d20, dexterity=15, **dodger):
        use_dice(self, d20=d20)
        self.dodger = foe("Dodger", dexterity=dexterity, **dodger)
        self.orc = make(DemonEnemy, "Orc")
        return strategy([self.dodger], [self.orc], first=self.orc)

    def test_a_miss_over_10_counts(self):
        battle = self.scene(d20=12)
        run(battle.attack(self.orc, self.dodger, slash()))
        self.assertEqual(self.dodger.speed_exp, 1)

    def test_a_tie_over_10_is_a_miss_and_counts(self):
        battle = self.scene(d20=15)
        run(battle.attack(self.orc, self.dodger, slash()))
        self.assertEqual(self.dodger.speed_exp, 1)

    def test_10_or_under_does_not(self):
        for d20 in (10, 5, -20):  # -20 is a natural 1
            with self.subTest(d20=d20):
                battle = self.scene(d20=d20)
                run(battle.attack(self.orc, self.dodger, slash()))
                self.assertEqual(self.dodger.speed_exp, 0)

    def test_a_hit_does_not(self):
        battle = self.scene(d20=16)
        run(battle.attack(self.orc, self.dodger, slash()))
        self.assertEqual(self.dodger.speed_exp, 0)

    def test_every_hit_of_an_action_counts(self):
        battle = self.scene(d20=12)
        run(battle.use_action(self.orc, [self.dodger], Action("Flurry", "d", 1, available_elements=["DARK"], hits=3)))
        self.assertEqual(self.dodger.speed_exp, 3)

    def test_dodging_a_counter_counts_for_the_attacker(self):
        # Everyone rolls 12: the orc misses the dodger (Dexterity 15), and the dodger's counter misses
        # the orc too if the orc's Dexterity is at least 12.
        battle = self.scene(d20=12)
        self.orc.dexterity = 14
        run(battle.attack(self.orc, self.dodger, slash()))
        self.assertEqual((self.dodger.speed_exp, self.orc.speed_exp), (1, 1))

    def test_a_missed_heal_on_a_teammate_does_not(self):
        use_dice(self, d20=12)
        healer, patient, orc = foe("Healer"), foe("Patient", dexterity=15), make(DemonEnemy, "Orc")
        patient.health -= 10
        battle = strategy([healer, patient], [orc], first=healer)
        run(battle.attack(healer, patient, slash()))
        self.assertEqual(patient.speed_exp, 0)

    def test_it_levels_speed_up(self):
        battle = self.scene(d20=12, speed=1)
        for _ in range(2):  # raising 1 to 2 costs 2 exp
            battle.turn_index = battle.turn_order.index(battle._combatant_for(self.orc))
            battle._begin_turn(battle.current)
            run(battle.attack(self.orc, self.dodger, slash()))
        self.assertEqual((self.dodger.speed, self.dodger.speed_exp), (2, 0))


if __name__ == "__main__":
    unittest.main()
