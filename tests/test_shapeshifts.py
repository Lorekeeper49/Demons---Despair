"""Skinwalker shapeshifts: the pool in shapeshifts/, collecting them, switching in battle, and bodies
bigger than one tile. Battle tests add their own made-up creatures to the pool rather than relying on
the placeholder numbers in shapeshifts/, so changing those can't break them."""
import asyncio
import json
import random
import tempfile
import unittest
from pathlib import Path

from tests.support import choices, foe, make, run, slash, strategy, tactics, use_dice
import core.shapeshifts as S
from core.battle import Battle, BattleType, Body, body_distance
from core.grid import Grid, SquareType
from core.models import Action, CPUAlly, CPUEnemy, DemonCharacter, DemonEnemy
from core.shapeshifts import SHAPESHIFT_POOL, Shapeshift, canonical_shapeshift, filter_shapeshifts
from core.species import UNSHAPESHIFTABLE_SPECIES

DANGEROUS, VOID = SquareType.DANGEROUS, SquareType.EMPTY


def shape(name, *, size=1, speed_bonus=0, movement="walk", affinities=None, reach=1, element=None, multiplier=1.0):
    attack = {"name": f"{name} Strike", "description": "d", "range": reach, "damage_multiplier": multiplier}
    if element:
        attack["element"] = element
    return Shapeshift(name, "d", "animal", [attack], size=size, speed_bonus=speed_bonus, movement=movement,
                      affinities=affinities)


def with_shapes(test, *shapes):
    """Put made-up creatures in the pool until the test ends."""
    for s in shapes:
        SHAPESHIFT_POOL[s.name] = s
        test.addCleanup(SHAPESHIFT_POOL.pop, s.name, None)


def walker(cls=DemonCharacter, name="Walker", shapes=(), current=None, **kw):
    return make(cls, name, species="Skinwalker", known_forms=[], shapeshift_forms=list(shapes), shapeshift=current, **kw)


class Pool(unittest.TestCase):
    def test_hundreds_of_real_and_mythical_creatures(self):
        self.assertGreaterEqual(len(filter_shapeshifts(kind="animal")), 150)
        self.assertGreaterEqual(len(filter_shapeshifts(kind="mythical")), 50)

    def test_no_dragons_dinosaurs_or_other_extinct_animals(self):
        # An insect, a real lizard, and one made for Justo (as Argentavis was, which no word here bans).
        allowed = {"dragonfly", "komodo dragon", "dire wolf", "direwolf"}
        banned = ("dragon", "wyvern", "drake", "wyrm", "dinosaur", "saur", "rex", "raptor", "mammoth", "sabre",
                  "saber", "dodo", "dire wolf", "megalodon", "pterodactyl", "triceratops", "mastodon")
        for s in SHAPESHIFT_POOL.values():
            for name in (s.name, *s.aliases):
                if name.lower() not in allowed:
                    for word in banned:
                        self.assertNotIn(word, name.lower(), name)

    def test_every_shape_is_sound(self):
        for s in SHAPESHIFT_POOL.values():
            self.assertTrue(all(n >= 1 for n in s.dimensions), s.name)
            self.assertTrue(s.attacks, s.name)
            self.assertTrue(all(a.cost >= 1 and not a.is_traversal for a in s.attacks), s.name)

    def test_there_are_big_ones_flyers_and_burrowers(self):
        self.assertTrue(any(s.dimensions[0] >= 3 for s in SHAPESHIFT_POOL.values()))
        self.assertTrue(filter_shapeshifts(size=(1, 1, 1)))
        self.assertTrue(filter_shapeshifts(movement="fly"))
        self.assertTrue(filter_shapeshifts(movement="burrow"))

    def test_names_and_aliases_any_case(self):
        self.assertEqual(canonical_shapeshift("wolf"), "Wolf")
        for old in ("Bear", "Stag", "Serpent", "Boar", "Eagle"):  # the old placeholder list
            self.assertIsNotNone(canonical_shapeshift(old), old)
        self.assertIsNone(canonical_shapeshift("Teapot"))

    def test_the_games_own_species_never_give_a_shape(self):
        for species in UNSHAPESHIFTABLE_SPECIES:
            self.assertIsNone(canonical_shapeshift(species))
        for species in ("Human", "Dragonborn", "Necrowitch", "Origin", "Puppeteer", "Skinwalker"):
            self.assertIn(species, UNSHAPESHIFTABLE_SPECIES)

    def test_the_list_blocks_a_creature_that_would_otherwise_count(self):
        original = S.UNSHAPESHIFTABLE_SPECIES
        self.addCleanup(setattr, S, "UNSHAPESHIFTABLE_SPECIES", original)
        S.UNSHAPESHIFTABLE_SPECIES = (*original, "Wolf")
        self.assertIsNone(canonical_shapeshift("Wolf"))

    def test_loader_names_a_bad_file(self):
        good = {"name": "A", "description": "d", "kind": "animal", "attacks": [{"name": "Bite", "description": "d"}]}
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "a.json").write_text(json.dumps(good), encoding="utf-8")
            self.assertEqual(list(S.load_shapeshift_pool(Path(tmp))), ["A"])
            for bad in ({**good, "name": "B", "size": 0}, {**good, "name": "B", "movement": "teleport"},
                        {**good, "name": "B", "size": {"x": 1, "y": 0, "z": 1}},
                        {**good, "name": "B", "size": {"x": 1, "y": 2}},
                        {**good, "name": "B", "attacks": []}, {**good, "name": "B", "kind": "robot"},
                        {**good, "name": "B", "aliases": ["a"]}, {**good, "name": "B", "affinities": {"FIRE": "likes"}},
                        {**good, "name": "B", "attacks": [{"name": "X", "description": "d", "cost": 0}]},
                        {**good, "name": "B", "attacks": [{"name": "X", "description": "d", "type": "TRAVERSAL"}]}):
                (Path(tmp) / "b.json").write_text(json.dumps(bad), encoding="utf-8")
                with self.assertRaises(ValueError) as caught:
                    S.load_shapeshift_pool(Path(tmp))
                self.assertTrue(str(caught.exception).startswith("b.json:"), caught.exception)


class Collecting(unittest.TestCase):
    def test_a_skinwalkers_own_body_has_only_the_forms_it_knows(self):
        self.assertEqual([f.name for f in walker().attack_forms], [])

    def test_in_a_shape_it_attacks_with_the_shape(self):
        sw = walker(shapes=["Wolf"], current="Wolf")
        self.assertEqual(sw.attack_forms, SHAPESHIFT_POOL["Wolf"].attacks)
        sw.set_shapeshift(None)
        self.assertEqual(sw.attack_forms, sw.known_forms)

    def test_only_shapes_it_has(self):
        sw = walker(shapes=["Wolf"])
        with self.assertRaises(ValueError):
            sw.set_shapeshift("Brown Bear")
        with self.assertRaises(ValueError):
            walker(shapes=[], current="Wolf")

    def test_forgetting_the_current_shape_puts_it_back_in_its_own_body(self):
        sw = walker(shapes=["Wolf"], current="Wolf")
        sw.forget_shapeshift("wolf")
        self.assertEqual((sw.shapeshift_forms, sw.shapeshift), ([], None))

    def test_people_cannot_be_collected(self):
        sw = walker()
        self.assertFalse(sw.learn_shapeshift("Human"))
        self.assertTrue(sw.learn_shapeshift("grizzly"))
        self.assertEqual(sw.shapeshift_forms, ["Brown Bear"])

    def test_an_old_save_gets_the_new_names_and_keeps_unknown_ones(self):
        sw = walker()
        state = dict(sw.__dict__)
        state.update(shapeshift_forms=["Bear", "Brown Bear", "Teapot"], shapeshift="Bear")
        old = DemonCharacter.__new__(DemonCharacter)
        old.__setstate__(state)
        self.assertEqual((old.shapeshift_forms, old.shapeshift), (["Brown Bear", "Teapot"], "Brown Bear"))
        del state["shapeshift"]
        older = DemonCharacter.__new__(DemonCharacter)
        older.__setstate__(state)
        self.assertIsNone(older.shapeshift)

    def test_json_round_trip(self):
        from core.models import character_from_dict
        sw = walker(shapes=["Wolf"], current="Wolf")
        again = character_from_dict(sw.to_dict())
        self.assertEqual((again.shapeshift, again.shapeshift_forms), ("Wolf", ["Wolf"]))

    def test_a_kill_gives_the_shape(self):
        use_dice(self)
        sw = walker(strength=500)
        sw.known_forms = [slash()]
        wolf, human = make(DemonEnemy, "W", species="Wolf"), make(DemonEnemy, "H", species="Human")
        battle = strategy([sw], [wolf, human], first=sw)
        run(battle.attack(sw, wolf, sw.attack_forms[0]))
        self.assertEqual(sw.shapeshift_forms, ["Wolf"])
        battle.turn_index = battle.turn_order.index(battle._combatant_for(sw))
        battle._begin_turn(battle.current)
        run(battle.attack(sw, human, sw.attack_forms[0]))
        self.assertEqual(sw.shapeshift_forms, ["Wolf"])


class Switching(unittest.TestCase):
    def setUp(self):
        use_dice(self)
        with_shapes(self, shape("Zoomer", speed_bonus=3, affinities={"FIRE": "weak"}),
                    shape("Glider", movement="fly", affinities={"GROUND": "immune"}),
                    shape("Lump", size=2), shape("Mountain", size=3))

    def test_once_per_turn_free_and_the_turn_goes_on(self):
        sw = walker(shapes=["Zoomer", "Glider"])
        orc = make(DemonEnemy, "Orc")
        battle = strategy([sw], [orc], first=sw)
        ap = sw.action_points
        self.assertTrue(battle.switch_shapeshift(sw, "Zoomer").success)
        self.assertEqual((sw.action_points, sw.attacks_remaining, battle.current.character), (ap, 1, sw))
        self.assertEqual(battle.switch_shapeshift(sw, "Glider").reason, "already_switched")

    def test_attacks_and_speed_change_at_once_affinities_at_turn_end(self):
        sw = walker(shapes=["Zoomer"], speed=4)
        orc = make(DemonEnemy, "Orc")
        battle = tactics([sw], [orc], {sw: (0, 0), orc: (5, 5)}, first=sw)
        battle.switch_shapeshift(sw, "Zoomer")
        self.assertEqual(sw.attack_forms[0].name, "Zoomer Strike")
        self.assertEqual(battle.movement_remaining(sw), 7)
        self.assertEqual(sw.affinity_to("FIRE"), "normal")
        battle.pass_turn(sw)
        self.assertEqual(sw.affinity_to("FIRE"), "weak")

    def test_it_starts_a_battle_with_its_shapes_affinities(self):
        sw = walker(shapes=["Zoomer"], current="Zoomer")
        strategy([sw], [make(DemonEnemy, "Orc")])
        self.assertEqual(sw.affinity_to("FIRE"), "weak")

    def test_a_flying_shape_flies(self):
        sw = walker(shapes=["Glider"], current="Glider")
        orc = make(DemonEnemy, "Orc")
        battle = tactics([sw], [orc], {sw: (0, 0), orc: (5, 5)}, first=sw, terrain={(r, 1): VOID for r in range(6)})
        self.assertTrue(battle.move(sw, (0, 2)).success)

    def test_a_bigger_body_needs_room_and_finds_it_nearby(self):
        sw = walker(shapes=["Lump"])
        orc = make(DemonEnemy, "Orc")
        battle = tactics([sw], [orc], {sw: (5, 5), orc: (0, 0)}, first=sw)  # bottom-right corner
        self.assertTrue(battle.switch_shapeshift(sw, "Lump").success)
        self.assertEqual(battle.position_of(sw), (4, 4))          # grown up and to the left
        self.assertEqual(sorted(battle.tiles_of(sw)), [(4, 4), (4, 5), (5, 4), (5, 5)])

    def test_no_room_no_switch(self):
        sw = walker(shapes=["Mountain"])
        orc = make(DemonEnemy, "Orc")
        walls = {(r, c): VOID for r in range(5) for c in range(5) if (r, c) not in ((2, 2), (2, 3))}
        battle = tactics([sw], [orc], {sw: (2, 2), orc: (2, 3)}, first=sw, rows=5, cols=5, terrain=walls)
        self.assertEqual(battle.switch_shapeshift(sw, "Mountain").reason, "no_room")
        self.assertIsNone(sw.shapeshift)

    def test_room_does_not_matter_in_strategy(self):
        sw = walker(shapes=["Mountain"])
        battle = strategy([sw], [make(DemonEnemy, "Orc")], first=sw)
        self.assertTrue(battle.switch_shapeshift(sw, "Mountain").success)

    def test_not_a_skinwalker(self):
        hero, orc = foe("Hero"), make(DemonEnemy, "Orc")
        battle = strategy([hero], [orc], first=hero)
        self.assertEqual(battle.shapeshift_refusal(hero, "Lump"), "not_a_skinwalker")


class BigBodies(unittest.TestCase):
    def setUp(self):
        use_dice(self)
        with_shapes(self, shape("Lump", size=2), shape("Mountain", size=3))

    def test_footprint_and_distance(self):
        self.assertEqual(Body(1, 1, 2, 2).tiles, [(1, 1), (1, 2), (2, 1), (2, 2)])
        self.assertEqual(body_distance(Body(0, 0, 2, 2), Body(0, 2)), 1)   # touching the side
        self.assertEqual(body_distance(Body(0, 0, 2, 2), Body(2, 2)), 1)   # touching the corner
        self.assertEqual(body_distance(Body(0, 0, 2, 2), Body(0, 3)), 2)
        self.assertEqual(body_distance(Body(0, 0, 3, 3), Body(1, 1)), 0)   # overlapping

    def test_melee_reaches_from_any_side_of_a_big_body(self):
        sw = walker(shapes=["Mountain"], current="Mountain")
        orc = make(DemonEnemy, "Orc")
        battle = tactics([sw], [orc], {sw: (0, 0), orc: (3, 3)}, first=sw)
        self.assertIsNone(battle.attack_refusal(sw, orc, sw.attack_forms[0]))
        self.assertEqual(battle.distance(orc, sw), 1)

    def test_a_big_body_cannot_squeeze_through_a_gap(self):
        sw = walker(shapes=["Lump"], current="Lump", speed=20)
        orc = make(DemonEnemy, "Orc")
        wall = {(r, 3): VOID for r in range(6) if r != 2}  # a one-tile gap at (2, 3)
        battle = tactics([sw], [orc], {sw: (0, 0), orc: (5, 0)}, first=sw, terrain=wall, cols=7)
        self.assertEqual(battle.move(sw, (0, 4)).reason, "no_path")
        small = walker(speed=20, name="Small")
        battle2 = tactics([small], [orc], {small: (0, 0), orc: (5, 0)}, first=small, terrain=wall, cols=7)
        self.assertTrue(battle2.move(small, (0, 4)).success)

    def test_nobody_can_stand_inside_a_big_body(self):
        sw = walker(shapes=["Lump"], current="Lump")
        hero, orc = foe("Hero", speed=6), make(DemonEnemy, "Orc")
        battle = tactics([sw, hero], [orc], {sw: (0, 0), hero: (3, 3), orc: (5, 5)}, first=hero)
        self.assertEqual(battle.move(hero, (1, 1)).reason, "occupied")  # inside the 2x2
        self.assertTrue(battle.move(hero, (2, 2)).success)              # right next to it is fine

    def test_placing_checks_the_whole_body(self):
        sw = walker(shapes=["Lump"], current="Lump")
        orc = make(DemonEnemy, "Orc")
        battle = Battle(BattleType.TACTICS, [sw], [orc], grid=Grid(rows=4, cols=4, default=SquareType.DEFAULT))
        with self.assertRaises(ValueError):
            battle.place(sw, (3, 3))  # would hang off the edge
        battle.place(orc, (1, 1))
        with self.assertRaises(ValueError):
            battle.place(sw, (0, 0))  # would cover the orc

    def test_a_push_stops_when_the_body_would_hit_something(self):
        shove = Action("Shove", "d", 1, available_elements=["DARK"], target_move=(3, "forward"), damage_multiplier=0.01)
        pusher = make(DemonEnemy, "Pusher", actions=[shove])
        sw = walker(shapes=["Lump"], current="Lump")
        rock = foe("Rock")
        battle = tactics([sw, rock], [pusher], {pusher: (0, 0), sw: (1, 0), rock: (4, 1)}, first=pusher,
                         facing={pusher: "down"})
        run(battle.use_action(pusher, [sw], shove))
        self.assertEqual(battle.position_of(sw), (2, 0))  # (3, 0) would put its body on the rock

    def test_dangerous_ground_hurts_a_big_body_once_a_step(self):
        sw = walker(shapes=["Lump"], current="Lump", speed=4, health=100)
        orc = make(DemonEnemy, "Orc")
        hazards = {(r, 2): DANGEROUS for r in range(6)}
        battle = tactics([sw], [orc], {sw: (0, 0), orc: (5, 5)}, first=sw, terrain=hazards)
        battle.move(sw, (0, 1))  # its right column lands on two Dangerous tiles: one hit
        self.assertEqual(sw.health, 90)


class CPUShapeshifting(unittest.TestCase):
    def setUp(self):
        with_shapes(self, shape("Longarm", reach=8), shape("Weakling", multiplier=0.1),
                    shape("Shell", affinities={"FIRE": "resist"}), shape("Paper", affinities={"FIRE": "weak"}),
                    shape("Lump", size=2))

    def test_level_2_takes_the_shape_that_reaches(self):
        cpu = walker(CPUEnemy, "Cpu", shapes=["Longarm", "Weakling"], level=2, speed=1)
        hero = foe("Hero")
        battle = tactics([hero], [cpu], {cpu: (0, 0), hero: (0, 6)}, cols=8)
        picked = choices(battle, cpu)
        self.assertTrue(all(o.kind == "shift" and o.shapeshift == "Longarm" for o in picked))

    def test_in_strategy_it_takes_the_better_attacker(self):
        with_shapes(self, shape("Brute", multiplier=3.0))
        cpu = walker(CPUEnemy, "Cpu", shapes=["Brute", "Weakling"], level=2)
        battle = strategy([foe("Hero")], [cpu], first=cpu)
        self.assertTrue(all(o.kind == "shift" and o.shapeshift == "Brute" for o in choices(battle, cpu)))

    def test_level_1_shifts_at_random_sometimes(self):
        cpu = walker(CPUEnemy, "Cpu", shapes=["Longarm", "Weakling"], level=1)
        battle = strategy([foe("Hero")], [cpu], first=cpu)
        kinds = {o.kind for o in choices(battle, cpu, seeds=80)}
        self.assertIn("shift", kinds)
        self.assertGreater(len(kinds), 1)

    def test_level_4_picks_the_shape_that_takes_what_it_has_been_hit_with(self):
        for level, expect in ((4, True), (3, False)):
            cpu = walker(CPUEnemy, "Cpu", shapes=["Shell", "Paper"], current="Paper", level=level)
            hero = foe("Hero")
            battle = strategy([hero], [cpu], first=cpu)
            battle.knowledge.saw_element(cpu, "FIRE", by=hero)
            shifted = [o for o in choices(battle, cpu) if o.kind == "shift"]
            self.assertEqual(bool(shifted) and all(o.shapeshift == "Shell" for o in shifted), expect, level)

    def test_a_cpu_in_a_big_body_plans_by_its_whole_body(self):
        cpu = walker(CPUEnemy, "Cpu", shapes=["Lump"], current="Lump", level=2, speed=2)
        hero = foe("Hero")
        battle = tactics([hero], [cpu], {cpu: (0, 0), hero: (0, 4)})
        moves = [o for o in choices(battle, cpu) if o.kind == "move"]
        self.assertTrue(moves)
        for move in moves:
            self.assertEqual(body_distance(battle.body_of(cpu, anchor=move.position), Body(0, 4)), 1)  # touching

    def test_whole_battles_with_skinwalkers_finish(self):
        names = list(SHAPESHIFT_POOL)

        async def play(a, b, seed, kind):
            random.seed(seed)
            sides = []
            for cls, level, prefix in ((CPUAlly, a, "A"), (CPUEnemy, b, "B")):
                sides.append([walker(cls, f"{prefix} Walker {i}", shapes=random.sample(names, 8), level=level, speed=4)
                              for i in range(2)] + [make(cls, f"{prefix} Fighter", level=level)])
            if kind is BattleType.STRATEGY:
                battle = Battle(kind, *sides)
            else:
                grid = Grid(rows=8, cols=10, default=SquareType.DEFAULT)
                for r in (2, 3, 4):
                    grid.set(r, 5, VOID)
                battle = Battle(kind, *sides, grid=grid)
                for row, character in enumerate(sides[0]):
                    battle.place(character, (row * 3, 0), facing="right")
                for row, character in enumerate(sides[1]):
                    battle.place(character, (row * 3, 9), facing="left")
            await battle.start()
            for _ in range(1500):
                if battle.is_over():
                    break
                turn = battle.turns_taken
                await battle.take_ai_turn()
                self.assertTrue(battle.turns_taken > turn or battle.is_over())
            return battle

        for kind in (BattleType.TACTICS, BattleType.STRATEGY):
            for a, b in ((1, 1), (2, 6), (5, 5), (9, 10), (10, 2)):
                with self.subTest(kind=kind, a=a, b=b):
                    self.assertTrue(asyncio.run(play(a, b, a * 10 + b, kind)).is_over())


class StartingSpots(unittest.TestCase):
    def test_big_bodies_are_placed_where_they_fit(self):
        from desktop.pages.battle import _starting_spots
        with_shapes(self, shape("Mountain", size=3))
        hero, sw = foe("Hero"), walker(DemonEnemy, shapes=["Mountain"], current="Mountain")
        battle = Battle(BattleType.TACTICS, [hero], [sw], grid=Grid(rows=6, cols=6, default=SquareType.DEFAULT))
        battle.place(hero, next(_starting_spots(battle, hero, range(6))))
        battle.place(sw, next(_starting_spots(battle, sw, range(5, -1, -1))))
        self.assertEqual(battle.position_of(sw), (0, 3))  # as far right as a 3x3 can go


if __name__ == "__main__":
    unittest.main()
