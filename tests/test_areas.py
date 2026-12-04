"""Area Actions — a circle around the user or around a tile it aims at, catching everyone in it but the
user (teammates get the support, enemies the damage); like multi-target in Strategy, one target per
meter of radius — and negative multipliers, which turn a heal into damage and damage into a heal."""
import asyncio
import pickle
import random
import unittest

from tests.support import choices, make, run, strategy, tactics, use_dice
import core.store as store
from core.actions import Action, area_target_count, filter_actions
from core.battle import Battle, BattleType
from core.grid import Grid, SquareType
from core.models import CPUAlly, CPUEnemy, DemonAlly, DemonCharacter, DemonEnemy


def blast(area="target", radius=1, **kw) -> Action:
    return Action(**{"name": "Blast", "description": "d", "cost": 2, "available_elements": ["FIRE"], "area": area,
                     "radius": radius, "range": 4, "damage_multiplier": 1.0, "heal_multiplier": 1.0, **kw})


class TheAction(unittest.TestCase):
    def test_an_area_needs_a_radius_and_a_radius_an_area(self):
        for kw, message in (
            ({"area": "target"}, "radius"),
            ({"area": "user", "radius": 0}, "radius"),
            ({"area": "user", "radius": "big"}, "radius"),
            ({"area": "cone", "radius": 2}, "area"),
            ({"radius": 2}, "area"),
        ):
            with self.subTest(kw), self.assertRaisesRegex(ValueError, message):
                Action("A", "d", 1, available_elements=["FIRE"], **kw)
        self.assertEqual((blast(radius=2.5).area, blast(radius=2.5).radius), ("target", 2.5))

    def test_how_many_it_picks_with_no_map_and_how_far_it_reaches(self):
        self.assertEqual([area_target_count(r) for r in (0.5, 1, 2.9, 3, 6)], [1, 1, 2, 3, 6])
        self.assertEqual(blast(radius=3).target_limit, 3)
        self.assertEqual(Action("A", "d", 1, available_elements=["FIRE"], targets=2).target_limit, 2)
        self.assertEqual((blast(radius=2).reach, blast("user", radius=2).reach), (6, 2))

    def test_json_and_old_saves(self):
        again = Action(**dict(blast("user", radius=3)))
        self.assertEqual((again.area, again.radius), ("user", 3))
        old = Action.__new__(Action)
        old.__setstate__({"name": "Old", "description": "d", "cost": 1, "available_elements": ["FIRE"]})
        self.assertEqual((old.area, old.radius, old.target_limit), (None, None, 1))
        self.assertEqual(pickle.loads(pickle.dumps(blast())).area, "target")

    def test_filtering(self):
        pool = filter_actions(area=True)
        self.assertTrue(pool and all(a.area for a in pool.values()))
        self.assertTrue(all(a.area == "user" for a in filter_actions(area="user").values()))
        self.assertFalse(any(a.area for a in filter_actions(area=False).values()))


class OnTheMap(unittest.TestCase):
    def setUp(self):
        store.characters.clear()
        use_dice(self, d20=15, d100=100)
        self.hero = make(DemonCharacter, "Hero", strength=10, support=10)
        self.friend = make(DemonAlly, "Friend", health=60)
        self.orc = make(DemonEnemy, "Orc", health=200)
        self.troll = make(DemonEnemy, "Troll", health=200)

    def battle(self, positions, **kw):
        return tactics([self.hero, self.friend], [self.orc, self.troll], positions, rows=9, cols=9,
                       first=self.hero, **kw)

    def test_the_circle(self):
        battle = self.battle({self.hero: (0, 0), self.friend: (8, 8), self.orc: (8, 0), self.troll: (0, 8)})
        tiles = lambda radius, center=(4, 4): battle.area_tiles(self.hero, blast(radius=radius), center)
        self.assertEqual(tiles(1), {(4, 4), (3, 4), (5, 4), (4, 3), (4, 5)})  # a diagonal is 1.41 away
        self.assertEqual(len(tiles(1.5)), 9)
        self.assertEqual(len(tiles(2)), 13)
        self.assertEqual(tiles(1, (0, 0)), {(0, 0), (1, 0), (0, 1)})  # clipped to the map

    def test_around_a_spot_it_catches_everyone_in_the_circle_but_the_user(self):
        battle = self.battle({self.hero: (4, 3), self.friend: (3, 4), self.orc: (4, 5), self.troll: (8, 8)})
        action = blast(radius=1)
        self.assertEqual(battle.area_targets(self.hero, action, (4, 4)), [self.friend, self.orc])  # not the hero

    def test_around_the_user(self):
        battle = self.battle({self.hero: (4, 4), self.friend: (4, 6), self.orc: (5, 5), self.troll: (2, 2)})
        self.assertEqual(battle.area_targets(self.hero, blast("user", radius=1.5)), [self.orc])
        self.assertEqual(set(battle.area_targets(self.hero, blast("user", radius=2))), {self.friend, self.orc})
        self.assertEqual(set(battle.area_targets(self.hero, blast("user", radius=3))),
                         {self.friend, self.orc, self.troll})

    def test_a_big_body_is_caught_by_any_of_its_tiles_and_a_flyer_however_high(self):
        battle = self.battle({self.hero: (0, 0), self.friend: (8, 8), self.orc: (4, 6), self.troll: (6, 0)})
        battle._combatant_for(self.orc).altitude = 5
        self.assertEqual(battle.area_targets(self.hero, blast(radius=1), (4, 5)), [self.orc])
        self.assertEqual(battle.area_targets(self.hero, blast(radius=1), (5, 2)), [])
        object.__setattr__(battle, "size_of", lambda c: (3, 3, 3) if c is self.troll else (1, 1, 1))
        # now it covers (6..8, 0..2): (6, 2) is in a 1m circle around (5, 2), though its top-left tile isn't
        self.assertEqual(battle.area_targets(self.hero, blast(radius=1), (5, 2)), [self.troll])

    def test_aiming(self):
        battle = self.battle({self.hero: (0, 0), self.friend: (8, 8), self.orc: (4, 4), self.troll: (8, 0)})
        action = blast(radius=1, range=4)
        self.hero.actions = [action]
        refusal = lambda center: battle.action_refusal(self.hero, [], action, center=center)
        self.assertEqual(refusal(None), "no_center")
        self.assertEqual(refusal((9, 0)), "out_of_bounds")
        self.assertEqual(refusal((4, 5)), "out_of_range")  # 5 away
        self.assertEqual(refusal((2, 2)), "nobody_caught")
        self.assertIsNone(refusal((4, 4)))
        self.assertIsNone(battle.action_refusal(self.hero, [], action, center=(4, 5), ignore_range=True))

    def test_teammates_get_its_support_and_enemies_its_damage(self):
        battle = self.battle({self.hero: (0, 0), self.friend: (4, 3), self.orc: (4, 4), self.troll: (4, 5)})
        object.__setattr__(self.friend, "health", 30)
        action = blast(radius=1, range=5, damage_multiplier=2.0, heal_multiplier=1.5)
        outcome = run(battle.use_action(self.hero, [], action, center=(4, 4)))
        self.assertTrue(outcome.success)
        self.assertEqual(set(outcome.results), {self.friend, self.orc, self.troll})
        self.assertEqual((self.orc.health, self.troll.health), (180, 180))  # 2 x 10 strength
        self.assertEqual(self.friend.health, 45)  # healed 1.5 x 10 support
        self.assertTrue(any("Blast around row 5, column 5" in line for line in battle.log))
        self.assertIsNot(battle.current.character, self.hero)  # an Action ends the turn

    def test_the_user_in_its_own_blast_is_never_hit(self):
        battle = self.battle({self.hero: (4, 4), self.friend: (8, 8), self.orc: (4, 5), self.troll: (8, 0)})
        before = self.hero.health
        outcome = run(battle.use_action(self.hero, [], blast(radius=2), center=(4, 4)))
        self.assertEqual(list(outcome.results), [self.orc])
        self.assertEqual(self.hero.health, before)

    def test_taunted_it_has_to_catch_the_taunter(self):
        battle = self.battle({self.hero: (0, 0), self.friend: (8, 8), self.orc: (2, 2), self.troll: (2, 4)})
        object.__setattr__(self.hero, "taunted_by", self.orc)
        action = blast(radius=1)
        self.assertEqual(battle.action_refusal(self.hero, [], action, center=(2, 4)), "taunted")
        self.assertIsNone(battle.action_refusal(self.hero, [], action, center=(2, 2)))
        self.assertIsNone(battle.action_refusal(self.hero, [], blast(radius=2.5), center=(2, 3)))  # both: fine


class TauntsSpareTeammates(unittest.TestCase):
    def test_an_area_taunt_never_lands_on_the_users_own_side(self):
        store.characters.clear()
        use_dice(self, d20=15, d100=1)  # every ailment roll succeeds
        roar = blast(area="user", radius=1, inflict_ailments=[("TAUNTED", 100, "ALL")])
        user = make(DemonCharacter, "User", actions=[roar])
        friend, foe = make(DemonAlly, "Friend"), make(DemonEnemy, "Foe", health=500)
        battle = tactics([user, friend], [foe], {user: (2, 2), friend: (2, 3), foe: (3, 2)}, first=user)
        run(battle.use_action(user, [], roar))
        self.assertEqual((friend.taunted_by, foe.taunted_by), (None, user))
        self.assertFalse(friend.has_ailment("TAUNTED"))


class WithNoMap(unittest.TestCase):
    def setUp(self):
        store.characters.clear()
        use_dice(self)
        self.hero = make(DemonCharacter, "Hero")
        self.friend = make(DemonAlly, "Friend")
        self.foes = [make(DemonEnemy, f"Orc {n}", health=200) for n in range(4)]
        self.battle = strategy([self.hero, self.friend], self.foes, first=self.hero)

    def test_it_picks_one_target_per_meter_of_radius_from_anyone_but_the_user(self):
        action = blast(radius=3)
        refusal = lambda targets: self.battle.action_refusal(self.hero, targets, action)
        self.assertIsNone(refusal(self.foes[:3]))
        self.assertIsNone(refusal([self.friend, *self.foes[:2]]))  # a teammate too (it gets the support)
        self.assertEqual(refusal(self.foes), "invalid_target_count")
        self.assertEqual(refusal([self.hero]), "invalid_target_count")
        self.assertEqual(refusal([]), "invalid_target_count")
        outcome = run(self.battle.use_action(self.hero, self.foes[:3], action))
        self.assertEqual(set(outcome.results), set(self.foes[:3]))


class NegativeMultipliers(unittest.TestCase):
    def setUp(self):
        store.characters.clear()
        use_dice(self, d20=15, d100=100)

    def test_negative_support_hurts_a_teammate_through_defense_and_affinities(self):
        hero = make(DemonCharacter, "Hero", support=20)
        friend = make(DemonAlly, "Friend", health=100, defense=3, element_affinities={"FIRE": "weak"})
        orc = make(DemonEnemy, "Orc")
        battle = strategy([hero, friend], [orc], first=hero)
        curse = Action("Curse", "d", 1, available_elements=["ICE", "FIRE"], heal_multiplier=-1.0)
        outcome = run(battle.use_action(hero, [friend], curse, element="ICE"))
        self.assertEqual(friend.health, 100 - (20 - 3))
        self.assertEqual(outcome.results[friend][0].health_delta, -17)
        battle.next_turn()
        battle.next_turn()
        run(battle.use_action(hero, [friend], curse, element="FIRE"))
        self.assertEqual(friend.health, 83 - (40 - 3))  # weak: double

    def test_negative_damage_heals_an_enemy_with_no_defense(self):
        hero = make(DemonCharacter, "Hero", strength=10)
        orc = make(DemonEnemy, "Orc", health=100, defense=5, element_affinities={"FIRE": "immune"})
        object.__setattr__(orc, "health", 50)
        battle = strategy([hero], [orc], first=hero)
        gift = Action("Gift", "d", 1, available_elements=["FIRE"], damage_multiplier=-2.0)
        outcome = run(battle.use_action(hero, [orc], gift))
        self.assertEqual(orc.health, 70)
        self.assertEqual(outcome.results[orc][0].health_delta, 20)
        self.assertFalse(outcome.results[orc][0].technical)

    def test_attack_forms_too(self):
        from tests.support import slash
        hero = make(DemonCharacter, "Hero", strength=10, known_forms=[slash(damage_multiplier=-1.0)])
        orc = make(DemonEnemy, "Orc", health=100)
        object.__setattr__(orc, "health", 50)
        battle = strategy([hero], [orc], first=hero)
        run(battle.attack(hero, orc, hero.attack_forms[0]))
        self.assertEqual(orc.health, 60)

    def test_zero_still_does_nothing(self):
        hero = make(DemonCharacter, "Hero")
        friend = make(DemonAlly, "Friend", health=100)
        object.__setattr__(friend, "health", 50)
        orc = make(DemonEnemy, "Orc", health=100)
        battle = strategy([hero, friend], [orc], first=hero)
        run(battle.use_action(hero, [friend, orc], Action("Nothing", "d", 1, available_elements=["FIRE"], targets=2,
                                                       damage_multiplier=0, heal_multiplier=0)))
        self.assertEqual((friend.health, orc.health), (50, 100))


class Cpu(unittest.TestCase):
    def setUp(self):
        store.characters.clear()
        use_dice(self)

    def test_it_aims_where_the_blast_catches_the_most_enemies(self):
        boom = blast(radius=1.5, range=6, damage_multiplier=1.5)
        for level in (3, 10):
            with self.subTest(level=level):
                store.characters.clear()
                cpu = make(CPUEnemy, "Cpu", level=level, actions=[boom], known_forms=[], strength=20)
                foes = [make(DemonCharacter, f"Foe {n}", health=100) for n in range(4)]
                positions = {cpu: (0, 0), foes[0]: (4, 4), foes[1]: (4, 5), foes[2]: (5, 4), foes[3]: (0, 7)}
                battle = tactics(foes, [cpu], positions, rows=8, cols=8, first=cpu)
                run(battle.take_ai_turn())  # (it may step closer first)
                self.assertEqual([f.health < 100 for f in foes], [True, True, True, False])

    def test_it_wont_catch_its_own_side_with_harmful_support(self):
        boom = blast("user", radius=1.5, damage_multiplier=1.0, heal_multiplier=-3.0)
        cpu = make(CPUEnemy, "Cpu", level=10, actions=[boom], known_forms=[], support=30)
        friend = make(CPUEnemy, "Friend")
        foe = make(DemonCharacter, "Foe", health=500)
        battle = tactics([foe], [cpu, friend], {cpu: (2, 2), friend: (2, 3), foe: (3, 2)}, first=cpu)
        self.assertFalse(any(o.kind == "action" for o in choices(battle, cpu)))


def rush(distance=3, radius=1, **kw) -> Action:
    return blast("path", radius=radius, name="Rush", self_move=(distance, "forward"), **kw)


class Rush(unittest.TestCase):
    """A "path" area: the user rushes its self_move first, then everyone within the radius of its body
    anywhere along the way (where it started included) takes the hits."""

    def setUp(self):
        store.characters.clear()
        use_dice(self, d20=15, d100=100)
        self.hero = make(DemonCharacter, "Hero", strength=10)
        self.friend = make(DemonAlly, "Friend", health=60)
        self.orc = make(DemonEnemy, "Orc", health=200)
        self.troll = make(DemonEnemy, "Troll", health=200)

    def battle(self, positions, **kw):
        return tactics([self.hero, self.friend], [self.orc, self.troll], positions, rows=9, cols=9,
                       first=self.hero, facing={self.hero: "right"}, **kw)

    def test_it_needs_a_self_move(self):
        with self.assertRaisesRegex(ValueError, "self_move"):
            blast("path", radius=1)
        self.assertEqual(rush(distance=3, radius=1).reach, 4)

    def test_it_hits_whoever_it_passes_and_ends_where_it_stops(self):
        battle = self.battle({self.hero: (4, 0), self.orc: (3, 2), self.troll: (4, 5), self.friend: (6, 1)})
        action = rush()
        self.assertEqual(battle.path_tiles(self.hero, action), {(4, 0), (4, 1), (4, 2), (4, 3)})
        self.assertEqual(battle.area_targets(self.hero, action), [self.orc])  # the troll and friend are 2 away
        outcome = run(battle.use_action(self.hero, [], action))
        self.assertTrue(outcome.success, outcome.reason)
        self.assertEqual(battle.position_of(self.hero), (4, 3))
        self.assertLess(self.orc.health, 200)
        self.assertEqual(self.troll.health, 200)

    def test_it_stops_at_a_body_and_hits_it(self):
        battle = self.battle({self.hero: (4, 0), self.troll: (4, 3), self.orc: (0, 8), self.friend: (8, 8)})
        run(battle.use_action(self.hero, [], rush()))
        self.assertEqual(battle.position_of(self.hero), (4, 2))
        self.assertLess(self.troll.health, 200)

    def test_it_moves_once_not_again_after_the_hits(self):
        battle = self.battle({self.hero: (4, 0), self.orc: (4, 8), self.troll: (0, 8), self.friend: (8, 8)})
        run(battle.use_action(self.hero, [], rush(distance=7)))
        self.assertEqual(battle.position_of(self.hero), (4, 7))

    def test_nobody_on_the_way_is_refused(self):
        battle = self.battle({self.hero: (4, 0), self.orc: (0, 8), self.troll: (8, 8), self.friend: (8, 0)})
        self.assertEqual(battle.action_refusal(self.hero, [], rush()), "nobody_caught")

    def test_locked_cannot_rush(self):
        battle = self.battle({self.hero: (4, 0), self.orc: (4, 2), self.troll: (8, 8), self.friend: (8, 0)})
        battle._add_ailment(self.hero, "LOCKED", 2)
        self.assertEqual(battle.action_refusal(self.hero, [], rush()), "locked")

    def test_a_rush_that_kills_the_user_hits_nobody(self):
        battle = self.battle({self.hero: (4, 0), self.orc: (3, 2), self.troll: (8, 8), self.friend: (8, 0)},
                             terrain={(4, 1): SquareType.DANGEROUS})
        self.hero.health = 1
        run(battle.use_action(self.hero, [], rush()))
        self.assertEqual((self.hero.health, self.orc.health), (0, 200))

    def test_with_no_map_it_picks_targets_like_any_area(self):
        battle = strategy([self.hero, self.friend], [self.orc, self.troll], first=self.hero)
        self.assertEqual(battle.action_refusal(self.hero, [self.orc, self.troll], rush(radius=1)),
                         "invalid_target_count")
        self.assertTrue(run(battle.use_action(self.hero, [self.orc], rush(radius=1))).success)
        self.assertLess(self.orc.health, 200)

    def test_the_cpu_rushes_through_a_line_of_foes(self):
        store.characters.clear()
        charge = rush(distance=4, radius=1, damage_multiplier=2.0, heal_multiplier=0.0)
        cpu = make(CPUEnemy, "Cpu", level=10, actions=[charge], known_forms=[], strength=20)
        foes = [make(DemonCharacter, f"Foe {n}", health=100) for n in range(3)]
        positions = {cpu: (4, 0), foes[0]: (3, 1), foes[1]: (5, 2), foes[2]: (3, 3)}
        battle = tactics(foes, [cpu], positions, rows=9, cols=9, first=cpu, facing={cpu: "right"})
        option = choices(battle, cpu)[0]
        self.assertEqual((option.kind, option.action), ("action", charge))
        self.assertEqual(set(option.targets), set(foes))


class CpuBattles(unittest.TestCase):
    def test_cpu_battles_with_area_actions_finish(self):
        for kind in (BattleType.TACTICS, BattleType.STRATEGY):
            for seed in range(2):
                with self.subTest(kind=kind.name, seed=seed):
                    random.seed(seed)
                    store.characters.clear()
                    teams = []
                    for cls, prefix in ((CPUAlly, "A"), (CPUEnemy, "B")):
                        team = [make(cls, f"{prefix}{n}", level=10, health=60,
                                     actions=[blast(radius=1.5, range=5), blast("user", radius=2, cost=3,
                                                                                 name="Nova", heal_multiplier=0.5)])
                                for n in range(3)]
                        teams.append(team)
                    allies, enemies = teams
                    if kind is BattleType.TACTICS:
                        battle = Battle(kind, allies, enemies, grid=Grid(rows=8, cols=8, default=SquareType.DEFAULT))
                        for row, c in enumerate(allies):
                            battle.place(c, (row * 2, 0), facing="right")
                        for row, c in enumerate(enemies):
                            battle.place(c, (row * 2, 7), facing="left")
                    else:
                        battle = Battle(kind, allies, enemies)
                    used = []
                    original = battle.use_action

                    async def counting(*args, **kw):
                        outcome = await original(*args, **kw)
                        used.append(outcome.success)
                        return outcome

                    battle.use_action = counting

                    async def play():
                        await battle.start()
                        for _ in range(400):
                            if battle.is_over():
                                break
                            await battle.take_ai_turn()

                    asyncio.run(play())
                    self.assertTrue(battle.is_over())
                    self.assertTrue(any(used))


if __name__ == "__main__":
    unittest.main()
