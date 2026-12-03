"""Bodies in three dimensions: x by y footprints that turn with the body, height that counts for reach,
altitude (meters off the ground) for flyers, taking off, falling, hovering over others, and sprinting.
Uses made-up shapes and forms, so the placeholder numbers in shapeshifts/ and forms/ can't break it."""
import asyncio
import random
import unittest

from tests.support import choices, foe, make, run, slash, strategy, tactics, use_dice
from core.attack_forms import OriginForm
from core.battle import Battle, BattleType, Body, body_distance
from core.cpu.decide import Mind
from core.grid import FALL_DAMAGE_FRACTION, MAX_ALTITUDE, SPRINT_AP_COST, Grid, SquareType
from core.models import CPUAlly, CPUEnemy, DemonCharacter, DemonEnemy
from core.shapeshifts import SHAPESHIFT_POOL, Shapeshift

DANGEROUS, VOID = SquareType.DANGEROUS, SquareType.EMPTY


def shape(name, *, size=1, speed_bonus=0, movement="walk", reach=1):
    return Shapeshift(name, "d", "animal", [{"name": f"{name} Strike", "description": "d", "range": reach}],
                      size=size, speed_bonus=speed_bonus, movement=movement)


class Shapes(unittest.TestCase):
    def setUp(self):
        for s in (shape("Longcat", size={"x": 2, "y": 3, "z": 1}), shape("Tower", size={"x": 1, "y": 1, "z": 3}),
                  shape("Bird", movement="fly"), shape("Fastbird", movement="fly", speed_bonus=21),
                  shape("Shooter", movement="fly", speed_bonus=21, reach=5), shape("Brick", size={"x": 3, "y": 3, "z": 1})):
            SHAPESHIFT_POOL[s.name] = s
            self.addCleanup(SHAPESHIFT_POOL.pop, s.name, None)

    def walker(self, name="Walker", current=None, cls=DemonCharacter, shapes=None, **kw):
        shapes = shapes or ["Longcat", "Tower", "Bird", "Fastbird", "Shooter", "Brick"]
        return make(cls, name, species="Skinwalker", known_forms=[], shapeshift_forms=shapes, shapeshift=current, **kw)


class Footprints(Shapes):
    def test_y_runs_the_way_it_faces(self):
        cat = self.walker(current="Longcat")
        orc = make(DemonEnemy, "Orc")
        battle = tactics([cat], [orc], {cat: (0, 0), orc: (5, 5)}, facing={cat: "down"})
        self.assertEqual((battle.body_of(cat).rows, battle.body_of(cat).cols), (3, 2))
        self.assertEqual((battle.body_of(cat, facing="right").rows, battle.body_of(cat, facing="right").cols), (2, 3))

    def test_moving_turns_the_body_with_it(self):
        cat = self.walker(current="Longcat", speed=6)
        orc = make(DemonEnemy, "Orc")
        battle = tactics([cat], [orc], {cat: (0, 0), orc: (5, 5)}, first=cat, facing={cat: "down"}, cols=8)
        battle.move(cat, (0, 3))
        self.assertEqual(battle._combatant_for(cat).facing, "right")
        self.assertEqual(sorted(battle.tiles_of(cat)), [(0, 3), (0, 4), (0, 5), (1, 3), (1, 4), (1, 5)])

    def test_a_turn_that_does_not_fit_is_refused(self):
        cat = self.walker(current="Longcat", speed=6)
        orc, rock = make(DemonEnemy, "Orc"), foe("Rock")
        # Facing down at (0, 3) it covers rows 0-2 of columns 3-4; turned right it would cover
        # columns 3-5 of rows 0-1, where the rock is.
        battle = tactics([cat, rock], [orc], {cat: (0, 0), rock: (1, 5), orc: (5, 0)}, first=cat,
                         facing={cat: "down"}, cols=8)
        self.assertTrue(battle.move(cat, (0, 3)).success)
        self.assertEqual(battle._combatant_for(cat).facing, "down")
        self.assertIn("no room to turn", battle.log[-1])

    def test_placing_sideways_uses_the_turned_footprint(self):
        cat = self.walker(current="Longcat")
        orc = make(DemonEnemy, "Orc")
        battle = Battle(BattleType.TACTICS, [cat], [orc], grid=Grid(rows=2, cols=4, default=SquareType.DEFAULT))
        with self.assertRaises(ValueError):
            battle.place(cat, (0, 0), facing="down")   # 3 rows don't fit in 2
        battle.place(cat, (0, 0), facing="right")      # 2 rows by 3 columns do

    def test_a_non_square_shape_needs_room_the_way_it_faces(self):
        sw = self.walker()
        orc = make(DemonEnemy, "Orc")
        battle = tactics([sw], [orc], {sw: (0, 0), orc: (4, 1)}, first=sw, rows=5, cols=2, facing={sw: "right"})
        self.assertEqual(battle.switch_shapeshift(sw, "Longcat").reason, "no_room")  # 3 columns across, only 2
        battle._combatant_for(sw).facing = "down"
        self.assertTrue(battle.switch_shapeshift(sw, "Longcat").success)


class Height(Shapes):
    def test_height_counts_in_distance(self):
        self.assertEqual(body_distance(Body(0, 0, altitude=0, height=1), Body(0, 1, altitude=2)), 2)
        self.assertEqual(body_distance(Body(0, 0, altitude=0, height=3), Body(0, 1, altitude=2)), 1)
        self.assertEqual(body_distance(Body(0, 0), Body(0, 0, altitude=1)), 1)   # right under it
        self.assertEqual(body_distance(Body(0, 0), Body(0, 0, altitude=0)), 0)

    def test_a_tall_body_reaches_a_flyer_a_short_one_cannot(self):
        bird = self.walker("Bird", current="Bird")
        tower, shorty = self.walker("Tower", current="Tower", cls=DemonEnemy), make(DemonEnemy, "Shorty")
        battle = tactics([bird], [tower, shorty], {bird: (2, 2), tower: (2, 3), shorty: (2, 1)}, first=tower)
        battle._combatant_for(bird).altitude = 2
        self.assertIsNone(battle.attack_refusal(tower, bird, tower.attack_forms[0]))
        battle.turn_index = battle.turn_order.index(battle._combatant_for(shorty))
        battle._begin_turn(battle.current)
        self.assertEqual(battle.attack_refusal(shorty, bird, slash()), "out_of_range")


class Altitude(Shapes):
    def scene(self, current, *, speed=4, terrain=None, others=None):
        self.sw = self.walker(current=current, speed=speed)
        self.orc = make(DemonEnemy, "Orc")
        positions = {self.sw: (2, 2), self.orc: (5, 5), **(others or {})}
        allies = [self.sw, *[c for c in (others or {}) if c.ally]]
        enemies = [self.orc, *[c for c in (others or {}) if not c.ally]]
        return tactics(allies, enemies, positions, first=self.sw, terrain=terrain)

    def test_only_flyers_leave_the_ground(self):
        battle = self.scene(None, speed=30)
        self.assertEqual(battle.altitude_refusal(self.sw, 1), "cant_fly")
        battle = self.scene("Tower", speed=30)
        self.assertEqual(battle.altitude_refusal(self.sw, 1), "cant_fly")

    def test_taking_off_needs_25_speed_or_a_sprint(self):
        battle = self.scene("Bird", speed=4)
        self.assertEqual(battle.altitude_refusal(self.sw, 1), "too_slow_to_take_off")
        battle.sprint(self.sw)
        self.assertTrue(battle.change_altitude(self.sw, 1).success)

    def test_the_forms_speed_counts_toward_25(self):
        battle = self.scene("Fastbird", speed=4)   # 4 + 21
        self.assertTrue(battle.change_altitude(self.sw, 2).success)

    def test_an_origin_flyer_the_same(self):
        flyer = OriginForm("Wings", "TRAVERSAL", "d", movement="fly")
        origin = make(DemonCharacter, "O", species="Origin", known_forms=[flyer], traversal_form="Wings", speed=25)
        orc = make(DemonEnemy, "Orc")
        battle = tactics([origin], [orc], {origin: (0, 0), orc: (5, 5)}, first=origin)
        self.assertTrue(battle.change_altitude(origin, 3).success)

    def test_up_and_down_cost_a_meter_of_movement_each(self):
        battle = self.scene("Fastbird", speed=4)
        battle.change_altitude(self.sw, 5)
        self.assertEqual(battle.movement_remaining(self.sw), 20)
        battle.change_altitude(self.sw, 2)
        self.assertEqual(battle.movement_remaining(self.sw), 17)

    def test_too_far_and_too_high(self):
        battle = self.scene("Bird", speed=4)
        battle.sprint(self.sw)              # 8 movement
        self.assertEqual(battle.altitude_refusal(self.sw, 9), "too_far" if MAX_ALTITUDE is None or MAX_ALTITUDE >= 9 else "too_high")
        if MAX_ALTITUDE is not None:
            self.assertEqual(battle.altitude_refusal(self.sw, MAX_ALTITUDE + 1), "too_high")

    def test_once_up_it_needs_no_sprint_to_go_higher(self):
        battle = self.scene("Bird", speed=4)
        battle.sprint(self.sw)
        battle.change_altitude(self.sw, 1)
        battle.pass_turn(self.sw)
        battle.pass_turn(self.orc)
        self.assertTrue(battle.change_altitude(self.sw, 3).success)

    def test_a_flyer_hovers_over_someone_shorter_but_cannot_land_on_them(self):
        hero = foe("Hero")
        battle = self.scene("Fastbird", others={hero: (2, 3)})
        battle.change_altitude(self.sw, 2)
        self.assertTrue(battle.move(self.sw, (2, 3)).success)          # right over the hero
        self.assertEqual(battle.altitude_refusal(self.sw, 0), "occupied")

    def test_too_low_and_it_bumps_into_them(self):
        tall = self.walker("Tall", current="Tower")
        battle = self.scene("Fastbird", others={tall: (2, 3)})
        battle.change_altitude(self.sw, 2)
        self.assertEqual(battle.move(self.sw, (2, 3)).reason, "occupied")  # 3 m tall: 0, 1 and 2

    def test_someone_can_walk_under_a_flyer(self):
        hero = foe("Hero", speed=4)
        battle = self.scene("Fastbird", others={hero: (2, 4)})
        battle.change_altitude(self.sw, 2)
        battle.pass_turn(self.sw)
        battle.turn_index = battle.turn_order.index(battle._combatant_for(hero))
        battle._begin_turn(battle.current)
        self.assertTrue(battle.move(hero, (2, 2)).success)

    def test_a_flyer_can_stop_over_void_but_not_land_there(self):
        battle = self.scene("Fastbird", terrain={(2, 3): VOID})
        battle.change_altitude(self.sw, 1)
        self.assertTrue(battle.move(self.sw, (2, 3)).success)
        self.assertEqual(battle.altitude_refusal(self.sw, 0), "invalid_tile")

    def test_dangerous_ground_does_not_reach_a_flyer(self):
        battle = self.scene("Fastbird", terrain={(2, 3): DANGEROUS})
        battle.change_altitude(self.sw, 1)
        battle.move(self.sw, (2, 3))
        self.assertEqual(self.sw.health, 60)

    def test_strategy_has_no_altitude(self):
        sw = self.walker(current="Fastbird")
        battle = strategy([sw], [make(DemonEnemy, "Orc")], first=sw)
        self.assertEqual(battle.altitude_refusal(sw, 1), "not_a_tactics_battle")


class Falling(Shapes):
    def scene(self, terrain=None):
        self.sw = self.walker(current="Fastbird", speed=4, health=100)
        self.orc = make(DemonEnemy, "Orc")
        battle = tactics([self.sw], [self.orc], {self.sw: (2, 2), self.orc: (5, 5)}, first=self.sw, terrain=terrain)
        battle.change_altitude(self.sw, 4)
        return battle

    def test_losing_flight_drops_it_and_hurts(self):
        battle = self.scene()
        self.assertTrue(battle.switch_shapeshift(self.sw, None).success)
        self.assertEqual(battle.altitude_of(self.sw), 0)
        self.assertEqual(self.sw.health, 100 - int(100 * FALL_DAMAGE_FRACTION * 4))

    def test_over_void_it_lands_on_the_nearest_ground(self):
        battle = self.scene(terrain={(2, 3): VOID})
        battle.move(self.sw, (2, 3))
        battle.switch_shapeshift(self.sw, "Tower")
        self.assertNotEqual(battle.position_of(self.sw), (2, 3))
        self.assertEqual(battle._body_refusal(self.sw, battle.position_of(self.sw)), None)

    def test_landing_on_dangerous_ground_hurts_too(self):
        battle = self.scene(terrain={(2, 2): DANGEROUS})
        battle.switch_shapeshift(self.sw, None)
        self.assertEqual(self.sw.health, 100 - 20 - 10)

    def test_no_ground_to_land_on_means_no_switch(self):
        walls = {(r, c): VOID for r in range(6) for c in range(6) if (r, c) not in ((2, 2), (5, 5))}
        battle = self.scene(terrain=walls)
        battle.grid.set(2, 2, VOID)  # the ground it took off from is gone; the orc has the only other tile
        self.assertEqual(battle.switch_shapeshift(self.sw, None).reason, "no_room")

    def test_an_origin_leaving_its_flying_form_falls_too(self):
        flyer = OriginForm("Wings", "TRAVERSAL", "d", movement="fly")
        origin = make(DemonCharacter, "O", species="Origin", known_forms=[flyer], traversal_form="Wings",
                      speed=25, health=100)
        orc = make(DemonEnemy, "Orc")
        battle = tactics([origin], [orc], {origin: (0, 0), orc: (5, 5)}, first=origin)
        battle.change_altitude(origin, 2)
        battle.switch_traversal_form(origin, None)
        self.assertEqual((battle.altitude_of(origin), origin.health), (0, 90))


class Sprinting(unittest.TestCase):
    def setUp(self):
        use_dice(self)
        self.hero = foe("Hero", speed=4)
        self.orc = make(DemonEnemy, "Orc")

    def test_costs_ap_and_doubles_speed(self):
        battle = tactics([self.hero], [self.orc], {self.hero: (0, 0), self.orc: (5, 5)}, first=self.hero)
        battle.move(self.hero, (0, 1))
        ap = self.hero.action_points
        self.assertTrue(battle.sprint(self.hero).success)
        self.assertEqual(self.hero.action_points, ap - SPRINT_AP_COST)
        self.assertEqual(battle.movement_remaining(self.hero), 7)   # 8, less the 1 already walked

    def test_once_a_turn_and_no_guarding(self):
        battle = tactics([self.hero], [self.orc], {self.hero: (0, 0), self.orc: (5, 5)}, first=self.hero)
        battle.sprint(self.hero)
        self.assertEqual(battle.sprint_refusal(self.hero), "already_sprinting")
        self.assertEqual(battle.guard(self.hero).reason, "sprinting")

    def test_it_wears_off_next_turn(self):
        battle = tactics([self.hero], [self.orc], {self.hero: (0, 0), self.orc: (5, 5)}, first=self.hero)
        battle.sprint(self.hero)
        battle.pass_turn(self.hero)
        battle.pass_turn(self.orc)
        self.assertEqual(battle.movement_remaining(self.hero), 4)

    def test_needs_ap_and_a_map(self):
        poor = foe("Poor", technique=2)
        battle = tactics([poor], [self.orc], {poor: (0, 0), self.orc: (5, 5)}, first=poor)
        self.assertEqual(battle.sprint_refusal(poor), "no_action_points")
        battle = strategy([self.hero], [self.orc], first=self.hero)
        self.assertEqual(battle.sprint_refusal(self.hero), "not_a_tactics_battle")


class CPUFlight(Shapes):
    def test_it_flies_up_to_reach_a_hovering_target(self):
        cpu = self.walker("Cpu", current="Fastbird", cls=CPUEnemy, level=2, speed=4, shapes=["Fastbird"])
        bird = self.walker("Bird", current="Fastbird", speed=4)
        battle = tactics([bird], [cpu], {cpu: (2, 2), bird: (2, 3)}, first=bird)
        battle.change_altitude(bird, 3)
        battle.pass_turn(bird)
        picked = choices(battle, cpu)
        self.assertTrue(all(o.kind == "fly" and o.altitude in (2, 3, 4) for o in picked), [(o.kind, o.altitude) for o in picked])

    def test_level_4_rises_out_of_reach_of_melee_it_has_seen(self):
        # Its attack reaches 5, so it loses nothing by going up, and 2 m up the hero's sword can't reach.
        for level, high in ((4, True), (3, False)):
            cpu = self.walker("Cpu", current="Shooter", cls=CPUEnemy, level=level, speed=4, shapes=["Shooter"])
            hero = foe("Hero")
            battle = tactics([hero], [cpu], {cpu: (2, 2), hero: (2, 3)}, first=cpu)
            battle.knowledge.saw_form(hero, slash())
            random.seed(1)
            mind = Mind(battle, cpu)
            heights = {o.altitude: mind.score(o) for o in mind.legal_options() if o.kind == "fly"}
            self.assertEqual(max(heights, key=heights.get) >= 2, high, (level, heights))

    def test_level_1_flies_and_sprints_at_random_sometimes(self):
        cpu = self.walker("Cpu", current="Fastbird", cls=CPUEnemy, level=1, speed=4)
        hero = foe("Hero")
        battle = tactics([hero], [cpu], {cpu: (0, 0), hero: (5, 5)}, first=cpu)
        kinds = {o.kind for o in choices(battle, cpu, seeds=120)}
        self.assertTrue({"fly", "sprint"} <= kinds, kinds)

    def test_whole_battles_with_flyers_finish(self):
        async def play(a, b, seed):
            random.seed(seed)
            allies = [self.walker(f"A{i}", current=s, cls=CPUAlly, level=a, speed=6) for i, s in
                      enumerate(("Fastbird", "Shooter", "Longcat"))]
            enemies = [self.walker(f"B{i}", current=s, cls=CPUEnemy, level=b, speed=6) for i, s in
                       enumerate(("Bird", "Tower", "Brick"))]
            grid = Grid(rows=9, cols=10, default=SquareType.DEFAULT)
            for r in (3, 4, 5):
                grid.set(r, 5, VOID)
            battle = Battle(BattleType.TACTICS, allies, enemies, grid=grid)
            for i, c in enumerate(allies):
                battle.place(c, (i * 3, 0), facing="down")
            for i, c in enumerate(enemies):
                battle.place(c, (i * 3, 7), facing="down")
            await battle.start()
            for _ in range(1500):
                if battle.is_over():
                    break
                turn = battle.turns_taken
                await battle.take_ai_turn()
                self.assertTrue(battle.turns_taken > turn or battle.is_over())
            return battle

        for a, b in ((1, 1), (2, 6), (5, 5), (10, 3), (8, 10)):
            with self.subTest(a=a, b=b):
                self.assertTrue(asyncio.run(play(a, b, a * 10 + b)).is_over())


if __name__ == "__main__":
    unittest.main()
