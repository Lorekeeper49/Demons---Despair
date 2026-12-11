"""Where everyone starts a Tactics battle (core.battle_setup.new_battle, Battle.place/placement_refusal):
the DM places enemies anywhere and DM-run party members inside the party's start zone, players place
their own characters inside it before the battle starts, and anyone not placed is placed automatically.
Plus map files (core.maps)."""
import json
import tempfile
import unittest
from pathlib import Path

from tests.support import make, run  # noqa: F401  (support first: it redirects the save)
from core.battle import BattleType
from core.battle_setup import new_battle, painted_grid, places_themselves
from core.grid import Grid, SquareType
from core.maps import load_map, map_from_data, save_map
from core.models import CPUAlly, CPUEnemy, DemonAlly, DemonCharacter, DemonEnemy
import core.store as store

ZONE = frozenset((r, c) for r in range(6) for c in range(2))  # the two left columns of a 6x6 map


def grid(rows=6, cols=6):
    return painted_grid(rows, cols, {})


class Placing(unittest.TestCase):
    def setUp(self):
        store.characters.clear()
        self.hero = make(DemonCharacter, "Hero")
        self.ally = make(DemonAlly, "Ally")
        self.orc = make(DemonEnemy, "Orc")

    def battle(self, **kw):
        return new_battle(BattleType.TACTICS, [self.hero, self.ally], [self.orc], grid=grid(), **kw)

    def test_the_dm_places_an_enemy_anywhere_with_a_facing(self):
        battle = self.battle(placements={("enemies", self.orc): ((3, 2), "up")})
        combatant = battle._combatant_for(self.orc)
        self.assertEqual((combatant.position, combatant.facing), ((3, 2), "up"))

    def test_without_a_zone_everyone_else_is_placed_as_before(self):
        battle = self.battle()
        self.assertEqual(battle.unplaced, [])
        self.assertEqual(battle._combatant_for(self.hero).position, (0, 0))
        self.assertEqual(battle._combatant_for(self.orc).position, (0, 5))
        run(battle.start())

    def test_with_a_zone_players_are_left_to_place_themselves(self):
        battle = self.battle(ally_zone=ZONE)
        self.assertEqual(battle.unplaced, [self.hero])
        self.assertTrue(places_themselves(self.hero))
        self.assertIn(battle._combatant_for(self.ally).position, ZONE)  # DM-run: placed in the zone
        with self.assertRaisesRegex(ValueError, "not all combatants"):
            run(battle.start())
        self.assertEqual(battle.placement_refusal(self.hero, (2, 4)), "outside_start_zone")
        with self.assertRaisesRegex(ValueError, "start zone"):
            battle.place(self.hero, (2, 4))
        battle.place(self.hero, (4, 1), facing="right")
        self.assertEqual(battle.unplaced, [])
        battle.unplace(self.hero)  # changed their mind
        self.assertEqual(battle.unplaced, [self.hero])
        battle.place(self.hero, (5, 0), facing="right")
        run(battle.start())
        with self.assertRaises(ValueError):
            battle.place(self.hero, (3, 0))  # not once it's started

    def test_the_zone_never_limits_enemies(self):
        battle = self.battle(ally_zone=ZONE, placements={("enemies", self.orc): ((0, 1), "down")})
        self.assertEqual(battle._combatant_for(self.orc).position, (0, 1))

    def test_the_dm_can_place_party_members_but_only_inside_the_zone(self):
        battle = self.battle(ally_zone=ZONE, placements={("allies", self.ally): ((5, 1), "up")})
        self.assertEqual(battle._combatant_for(self.ally).position, (5, 1))
        with self.assertRaisesRegex(ValueError, "Ally can't start there"):
            self.battle(ally_zone=ZONE, placements={("allies", self.ally): ((5, 3), "up")})

    def test_bad_placements_are_refused_with_the_name(self):
        void = painted_grid(6, 6, {(2, 2): SquareType.EMPTY})
        with self.assertRaisesRegex(ValueError, "Orc can't start there .*void"):
            new_battle(BattleType.TACTICS, [self.hero], [self.orc], grid=void,
                       placements={("enemies", self.orc): ((2, 2), "left")})
        with self.assertRaisesRegex(ValueError, "already there"):
            self.battle(placements={("enemies", self.orc): ((1, 1), "left"), ("allies", self.ally): ((1, 1), "up")})

    def test_a_zone_too_small_for_the_dm_run_party(self):
        cpu = make(CPUAlly, "Bot")
        with self.assertRaisesRegex(ValueError, "start zone doesn't have room"):
            new_battle(BattleType.TACTICS, [self.ally, cpu], [self.orc], grid=grid(), ally_zone={(0, 0)})

    def test_a_test_battle_places_the_copies(self):
        # The same character on both teams: each copy gets its own placement.
        battle = new_battle(BattleType.TACTICS, [self.hero], [self.hero], grid=grid(), test=True, ally_zone=ZONE,
                            placements={("enemies", self.hero): ((2, 5), "left")})
        mine, theirs = (c.character for c in battle.combatants)
        self.assertIsNot(mine, self.hero)
        self.assertEqual(battle.unplaced, [mine])  # still a player's character, on the party's side
        self.assertEqual(battle._combatant_for(theirs).position, (2, 5))
        self.assertFalse(places_themselves(theirs))  # the other side's copy is the DM's

    def test_strategy_ignores_it_all(self):
        battle = new_battle(BattleType.STRATEGY, [self.hero], [self.orc], ally_zone=ZONE,
                            placements={("enemies", self.orc): ((0, 0), "left")})
        self.assertEqual(battle.unplaced, [])
        run(battle.start())

    def test_cpu_enemies_and_allies_are_never_left_unplaced(self):
        bot, cpu = make(CPUAlly, "Bot"), make(CPUEnemy, "Cpu")
        battle = new_battle(BattleType.TACTICS, [bot], [cpu], grid=grid(), ally_zone=ZONE)
        self.assertEqual(battle.unplaced, [])


class MapFiles(unittest.TestCase):
    def test_round_trip_with_a_zone(self):
        cells = painted_grid(4, 5, {(0, 0): SquareType.EMPTY, (1, 2): SquareType.DANGEROUS})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "m.json"
            save_map(path, cells, {(1, 1), (0, 1)})
            loaded, zone = load_map(path)
            self.assertEqual(json.loads(path.read_text())["ally_zone"], [[0, 1], [1, 1]])
        self.assertEqual(loaded, cells)
        self.assertEqual(zone, {(0, 1), (1, 1)})

    def test_a_plain_list_of_rows_pads_with_void(self):
        loaded, zone = map_from_data([[1, 1, 1], [0, 1]])
        self.assertEqual(loaded.to_list(), [[1, 1, 1], [0, 1, 0]])
        self.assertEqual(zone, frozenset())

    def test_the_circle_map_loads(self):
        path = Path(__file__).parent.parent / "maps" / "circle_15m.json"
        if not path.exists():
            self.skipTest("no maps/circle_15m.json")
        loaded, _ = load_map(path)
        self.assertEqual((loaded.rows, loaded.cols), (31, 31))

    def test_bad_maps_are_refused(self):
        for bad in ([], [[1, 9]], [[1, "1"]], [[True, 1]], {"cells": [[1, 1]], "zone": []},
                    {"cells": [[1, 1], [1, 1]], "ally_zone": [[5, 5]]}, {"cells": [[1, 1]], "ally_zone": [[0]]},
                    [[1] * 41, [1] * 41], [[1]]):
            with self.subTest(bad=str(bad)[:40]), self.assertRaises(ValueError):
                map_from_data(bad)

    def test_a_loaded_map_works_in_a_battle(self):
        cells, zone = map_from_data({"cells": [[0, 1, 1, 1], [1, 1, 1, 1], [1, 1, 1, 0]], "ally_zone": [[0, 1], [1, 0]]})
        store.characters.clear()
        hero, orc = make(DemonCharacter, "Hero"), make(DemonEnemy, "Orc")
        battle = new_battle(BattleType.TACTICS, [hero], [orc], grid=cells, ally_zone=zone)
        self.assertEqual(battle._combatant_for(orc).position, (0, 3))  # the right edge, top first
        self.assertIsNotNone(battle.placement_refusal(hero, (0, 0)))  # void
        battle.place(hero, (1, 0), facing="right")
        run(battle.start())


class BattleFiles(unittest.TestCase):
    """core.battle_files: a whole encounter in one JSON file, loaded without touching the roster."""

    def setUp(self):
        store.characters.clear()

    def data(self, **changes):
        from core.characters import unregistered
        with unregistered():
            hero, ally = make(DemonCharacter, "Hero"), make(DemonAlly, "Ally")
            orc = make(DemonEnemy, "Orc", on_defeat="knock_out")
        data = {"name": "T", "fallen_leave": True,
                "map": {"cells": painted_grid(6, 6, {}).to_list(), "ally_zone": [list(t) for t in sorted(ZONE)]},
                "allies": [hero.to_dict(), ally.to_dict()],
                "enemies": [{"character": orc.to_dict(), "position": [1, 4], "facing": "down"}]}
        data.update(changes)
        return data

    def test_it_loads_without_registering_anyone(self):
        from core.battle_files import battle_from_data
        self.assertEqual(store.characters, [])
        battle = battle_from_data(self.data())
        self.assertEqual(store.characters, [])
        self.assertTrue(battle.fallen_leave)
        self.assertEqual(battle.ally_zone, ZONE)
        orc = battle.combatants[2]
        self.assertEqual((orc.position, orc.facing, orc.character.on_defeat), ((1, 4), "down", "knock_out"))
        self.assertEqual([c.names["English"] for c in battle.unplaced], ["Hero"])  # the player's; Ally is DM-run
        battle.place(battle.unplaced[0], (4, 1), facing="right")
        run(battle.start())

    def test_place_whole_party_leaves_every_ally_to_place(self):
        from core.battle_files import battle_from_data
        battle = battle_from_data(self.data(), place_whole_party=True)
        self.assertEqual(len(battle.unplaced), 2)

    def test_mistakes_are_named(self):
        from core.battle_files import battle_from_data
        for changes, message in (({"oops": 1}, "unknown keys"), ({"allies": []}, "allies"),
                                 ({"type": "CHESS"}, "TACTICS or STRATEGY"),
                                 ({"enemies": [{"character": {"species": "Human"}, "position": [0]}]}, r"enemies\[0\]")):
            with self.subTest(changes=str(changes)[:30]), self.assertRaisesRegex(ValueError, message):
                battle_from_data(self.data(**changes))

    def test_the_first_battle_files_load(self):
        from core.battle_files import load_battle_file
        root = Path(__file__).parent.parent / "battles"
        for name, party in (("first_battle.json", 7), ("first_battle_with_justo.json", 8)):
            path = root / name
            if not path.exists():
                continue
            with self.subTest(name):
                battle = load_battle_file(path, place_whole_party=True)
                self.assertEqual(len(battle.unplaced), party)
                self.assertTrue(battle.fallen_leave)
                self.assertTrue(all(c.character.on_defeat == "knock_out" for c in battle.combatants
                                    if not c.character.ally))
                self.assertEqual(store.characters, [])


if __name__ == "__main__":
    unittest.main()
