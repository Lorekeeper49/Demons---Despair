"""The DM's battle on players' apps, over the real server (core/table_battle.py): it opens there, keeps up, and
its players take their own characters' turns, and nothing else."""
import asyncio
import contextlib
import json
import unittest
from unittest import mock

from tests.support import Dice  # (first: it puts src/ on the path and the saves out of the way)
from tests.test_table_party import ATable, person

import core.battle as battle_module
import core.store as store
import core.table_battle as table_battle
from core.battle import BattleType, HitResult, MultiHitOutcome
from core.battle_setup import affinities, health_text, new_battle, painted_grid, settled, take_popups
from core.models import CPUEnemy, DemonCharacter, prompt_roll, set_roll_prompt
from core.network import NetworkClient
from core.table_battle import DMBattle, PlayerBattle


class Player:
    """What a player's app has: its connection and the battle."""

    def __init__(self, network):
        self.opened, self.closed, self.told = 0, [], []
        self.link = PlayerBattle(network, opened=self._open, closed=self.closed.append,
                                 notify=lambda text, kind: self.told.append(text))

    def _open(self):
        self.opened += 1

    @property
    def battle(self):
        return self.link.battle


class OnPlayersApps(ATable):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.redrawn = 0
        self.dice = Dice(d20=15, d100=100)
        for patch in (mock.patch.object(battle_module, "prompt_roll", self.dice),
                      mock.patch.object(table_battle, "TICK", 0.02)):
            patch.start()
            self.addCleanup(patch.stop)
        self.shared = DMBattle(self.table, stage=contextlib.nullcontext, redraw=self._redraw, report=lambda b: None)
        self.player = Player(self.sam)

    async def asyncTearDown(self):
        self.shared.end()
        await super().asyncTearDown()

    def _redraw(self):
        self.redrawn += 1

    @staticmethod
    def hands(character):
        return next(f for f in character.attack_forms if f.name == "Bare Hands")

    async def start(self, battle):
        with mock.patch.object(battle_module, "prompt_roll", prompt_roll):  # (loaded dice would tie for ever)
            await battle.start()

    async def fight(self, *enemies, kind=BattleType.TACTICS, first=None, **kw):
        """Sam's Hero against `enemies` (an Orc), on Sam's app too; the Hero goes first."""
        self.copy = await self.bring()
        self.table.add_to_party(self.copy)
        grid = painted_grid(6, 6, {}) if kind is BattleType.TACTICS else None
        self.battle = new_battle(kind, [self.copy], list(enemies) or [self.orc], grid=grid, **kw)
        self.shared.show(self.battle)
        if not self.battle.unplaced:
            await self.start(self.battle)
            self.battle.turn_order.sort(key=lambda c: c.character is not (first or self.copy))
            self.battle.turn_index = 0
            self.battle._begin_turn(self.battle.current)
        await self.until(lambda: self.player.battle and "Sam" in self.shared.here)
        await self.same()
        return self.player.battle

    async def same(self):
        """Until Sam's copy shows what the DM's battle is now."""
        def what(battle):
            return [(c.character.names["English"], health_text(self.player.battle, mine.character) == "HP hidden"
                     or c.character.health, c.position, c.standing)
                    for c, mine in zip(battle.combatants, self.player.battle.combatants)]
        await self.until(lambda: what(self.player.battle) == what(self.battle)
                         and self.player.battle.turns_taken == self.battle.turns_taken
                         and self.player.battle.playing == self.shared._status()[0])

    async def test_it_opens_on_the_players_app_and_ends_there(self):
        copy = await self.fight()
        hero, orc = (c.character for c in copy.combatants)
        self.assertEqual((self.player.opened, copy.my_turn, copy.is_mine(hero), copy.is_mine(orc)), (1, True, True, False))
        self.assertIn("It's Hero's turn!", self.player.told)
        self.assertEqual(self.shared.played_by(self.battle), "Sam")
        self.assertEqual(copy.reposition_routes(hero).keys(), self.battle.reposition_routes(self.copy).keys())
        self.assertEqual(len(store.characters), 3)  # none of the copies got into the roster
        self.shared.end()
        await self.until(lambda: self.player.battle is None)
        self.assertEqual(self.player.closed, ["The DM ended the battle."])

    async def test_a_player_moves_attacks_and_ends_their_turn(self):
        copy = await self.fight()
        hero, orc = (c.character for c in copy.combatants)
        target = min(copy.reposition_routes(hero), key=lambda tile: abs(tile[1] - 5) + abs(tile[0]))
        self.assertTrue((await copy.reposition(hero, target)).success)
        self.assertEqual((self.battle.position_of(self.copy), copy.position_of(hero)), (target, target))
        self.battle._combatant_for(self.orc).position = (target[0], target[1] + 1)
        await self.same()
        take_popups(copy)
        result = await copy.attack(hero, orc, self.hands(hero))
        self.assertIsInstance(result, HitResult)
        self.assertTrue(result.hit, result)
        self.assertLess(self.orc.health, 60)
        self.assertEqual(orc.health, self.orc.health)  # it's there with the answer
        self.assertIn("damage", [p["kind"] for p in take_popups(copy)])
        self.assertGreater(self.redrawn, 0)
        await self.same()
        if copy.my_turn:
            self.assertTrue((await copy.pass_turn(hero)).success)
        self.assertIs(self.battle.current.character, self.orc)
        self.assertFalse(copy.my_turn)
        self.assertEqual(copy.waiting_for, "The DM is playing Orc.")

    async def test_an_action_an_item_and_guarding(self):
        self.hero.learn_action("Double Cut")
        self.hero.technique = 60
        self.hero.locker = [battle_module.Item(name="Tonic", description="", value=1, cures=["BURN"])]
        copy = await self.fight()
        hero, orc = (c.character for c in copy.combatants)
        self.battle._combatant_for(self.orc).position = (0, 1)
        self.battle._add_ailment(self.copy, "BURN", 3)
        await self.until(lambda: hero.has_ailment("BURN") and copy.position_of(orc) == (0, 1))
        object.__setattr__(self.copy, "attacks_remaining", 3)
        await self.until(lambda: hero.attacks_remaining == 3)
        self.assertTrue((await copy.use_item(hero, hero, hero.locker[0])).success)
        self.assertEqual((hero.ailments, hero.locker, self.copy.locker), ([], [], []))
        await self.until(lambda: self.hero.locker == [])  # and it's gone from Sam's own character
        action = next(a for a in hero.actions if a.name == "Double Cut")
        outcome = await copy.use_action(hero, [orc], action)
        self.assertIsInstance(outcome, MultiHitOutcome)
        self.assertEqual((outcome.reason, list(outcome.results), len(outcome.results[orc])), ("", [orc], action.hits))
        self.battle.next_turn()
        await self.until(lambda: copy.my_turn)
        self.assertTrue((await copy.guard(hero)).success)
        self.assertTrue(self.copy.guarding)

    async def test_only_the_player_whose_turn_it_is_and_one_thing_at_a_time(self):
        copy = await self.fight()
        hero, orc = (c.character for c in copy.combatants)
        eve = NetworkClient()
        other = Player(eve)
        self.assertIsNone(await eve.connect(self.url, "Eve"))
        await self.until(lambda: other.battle is not None)
        self.assertFalse(other.battle.my_turn)
        self.assertEqual(other.battle.waiting_for, "Sam is playing Hero.")
        theirs = [c.character for c in other.battle.combatants]
        self.assertEqual((await other.battle.pass_turn(theirs[0])).reason, "not_your_turn")
        await eve.send({"type": "battle", "to": ["Sam"], "id": "fake", "full": True, "state": {}, "sheets": {}})
        await eve.send({"type": "battle_end", "to": ["Sam"], "id": copy.id})
        going = asyncio.Event()

        async def slow(*args, **kw):
            await going.wait()
            return await Dice.__call__(self.dice, *args, **kw)
        self.battle._combatant_for(self.orc).position = (0, 1)
        with mock.patch.object(battle_module, "prompt_roll", slow):
            attack = asyncio.ensure_future(copy.attack(hero, orc, self.hands(hero)))
            await self.until(lambda: self.shared.busy)
            self.assertFalse((await copy.pass_turn(hero)).success)
            self.assertFalse(self.shared.take_over())
            going.set()
            self.assertTrue((await attack).success)
        self.assertIs(self.player.battle, copy)  # Eve isn't the DM
        await eve.disconnect()

    async def test_what_a_player_sends_is_checked(self):
        copy = await self.fight()
        turn = self.battle.turns_taken
        for do, args in (("attack", {"target": 99, "form": [0, "x"]}), ("attack", {"target": -1, "form": [0, "x"]}),
                         ("attack", {}), ("move", {"position": [99, 0]}), ("move", {"position": "ab"}),
                         ("fly", {"altitude": "high"}), ("start", {}), ("_die", {}), ("shapeshift", {"name": 5}),
                         ("place", {"who": 1, "position": [0, 0], "facing": "up"}), ("action", {"targets": [[]]})):
            with self.subTest(do=do, args=args):
                self.assertFalse((await copy._ask(do, **args)).success)
        self.assertEqual((self.battle.turns_taken, self.orc.health, self.shared.busy), (turn, 60, False))

    async def test_the_dm_takes_a_turn_over(self):
        copy = await self.fight()
        self.assertTrue(self.shared.take_over())
        self.assertIsNone(self.shared.played_by(self.battle))
        await self.until(lambda: not copy.my_turn)
        self.assertFalse((await copy.pass_turn(copy.current.character)).success)
        self.battle.next_turn()
        self.battle.next_turn()
        await self.until(lambda: copy.my_turn)  # only that one turn

    async def test_a_lost_player_is_played_by_the_dm_until_they_are_back(self):
        copy = await self.fight()
        await self.sam._close()  # (lost, not left)
        await self.until(lambda: self.shared.played_by(self.battle) is None)
        self.assertFalse((await copy.pass_turn(copy.current.character)).success)
        self.assertIn("Not connected", copy.waiting_for)
        self.battle._change_health(self.orc, -10)
        self.assertIsNone(await self.sam.connect(self.url, "Sam"))
        await self.until(lambda: self.shared.played_by(self.battle) == "Sam")
        await self.same()
        self.assertEqual((self.player.battle is copy, copy.combatants[1].character.health, copy.my_turn), (True, 50, True))
        await self.sam._close()
        self.shared.end()
        self.assertIsNone(await self.sam.connect(self.url, "Sam"))
        await self.until(lambda: self.player.battle is None)  # it ended while they were gone

    async def test_an_app_that_cant_show_it_leaves_the_turn_to_the_dm(self):
        old = {k: v for k, v in self.sam.handlers.items() if k != "battle"}
        with mock.patch.object(self.sam, "handlers", old), mock.patch.object(table_battle, "LATE_SECONDS", 0.05):
            copy = await self.bring()
            self.table.add_to_party(copy)
            battle = new_battle(BattleType.STRATEGY, [copy], [self.orc])
            self.shared.show(battle)
            await self.start(battle)
            battle.turn_order.sort(key=lambda c: c.character is not copy)
            await self.until(lambda: self.shared.late(battle) == "Sam")
            self.assertIsNone(self.shared.played_by(battle))

    async def test_players_only_learn_what_the_table_can_see(self):
        ogre = person(CPUEnemy, "Ogre", strength=77, background="secretly a prince", CPU_diff=9, veins_shown=False,
                      element_affinities={"FIRE": "weak", "ICE": "resist"})
        copy = await self.fight(ogre)
        sent = json.dumps([json.loads(sheet) for sheet in self.shared._sent["Sam"][1].values()][1])
        self.assertNotIn("77", sent)
        self.assertNotIn("prince", sent)
        self.assertNotIn("weak", sent)
        shown = copy.combatants[1].character
        self.assertEqual((health_text(copy, shown), health_text(self.battle, ogre)), ("HP hidden", "60/60 HP"))
        self.battle._change_health(ogre, -5)
        ogre.discovered_elements.add("FIRE")
        await self.until(lambda: dict(affinities(copy, shown))["FIRE"] == "weak")
        self.assertEqual((dict(affinities(copy, shown))["ICE"], shown.health), ("?", 1))

    async def test_players_place_their_own_characters(self):
        zone = {(r, c) for r in range(3) for c in range(2)}
        self.copy = await self.bring()
        self.table.add_to_party(self.copy)
        self.battle = new_battle(BattleType.TACTICS, [self.copy], [self.orc], grid=painted_grid(6, 6, {}), ally_zone=zone)
        self.shared.show(self.battle)
        await self.until(lambda: self.shared.placed_by(self.copy) == "Sam")
        copy = self.player.battle
        [hero] = copy.unplaced
        self.assertEqual((await copy.place(hero, (5, 5), facing="up")).reason, "outside_start_zone")
        self.assertTrue((await copy.place(hero, (1, 1), facing="up")).success)
        self.assertEqual((self.battle.position_of(self.copy), copy.unplaced), ((1, 1), []))
        self.assertTrue((await copy.unplace(hero)).success)
        self.assertEqual(self.battle.unplaced, [self.copy])
        await copy.place(hero, (0, 0), facing="right")
        await self.start(self.battle)
        await self.until(lambda: copy.started)
        self.assertFalse((await copy.place(hero, (1, 1))).success)

    async def test_a_puppeteer_plays_who_they_took_over(self):
        self.hero = person(DemonCharacter, "Puppet Master", species="Puppeteer", technique=200, charisma=30)
        demon = person(CPUEnemy, "Imp", species="Demon", puppet_difficulty=5)
        self.battle_party = await self.bring()
        self.table.add_to_party(self.battle_party)
        object.__setattr__(demon, "control_cost", 3)
        object.__setattr__(demon, "puppet_difficulty", 5)
        self.copy = self.battle_party
        self.battle = battle = new_battle(BattleType.STRATEGY, [self.copy], [demon, self.orc])
        self.shared.show(battle)
        await self.start(battle)
        battle.turn_order.sort(key=lambda c: [self.copy, demon, self.orc].index(c.character))
        battle.turn_index = 0
        battle._begin_turn(battle.current)
        await self.until(lambda: self.player.battle and self.player.battle.my_turn)
        copy = self.player.battle
        me, imp, orc = (c.character for c in copy.combatants)
        self.assertEqual(imp.actions, [])
        outcome = await copy.take_control(me, imp)
        self.assertTrue(outcome.controlled, outcome)
        await self.until(lambda: copy.current.character is imp and copy.my_turn)
        self.assertEqual([f.name for f in imp.attack_forms], [f.name for f in demon.attack_forms])
        self.assertTrue((await copy.attack(imp, orc, imp.attack_forms[0])).success)
        await copy.pass_turn(imp)
        await self.until(lambda: imp.actions == [] and not copy.my_turn)

    async def test_the_desktop_draws_it_at_every_stage(self):
        from nicegui import Client, ui
        from nicegui.page import page

        from desktop.pages import battle as screen
        set_roll_prompt(None)  # (importing it registers its dice pop-up)

        def drawn() -> str:
            copy, client = self.player.battle, Client(page("/a_test"), request=None)
            with client:
                (screen._battle_screen if copy.started else screen._placement_screen)(copy, lambda: None)
            return " ".join(e.text for e in client.elements.values() if isinstance(e, (ui.label, ui.button)))

        self.copy = await self.bring()
        self.table.add_to_party(self.copy)
        for kind in BattleType:
            with self.subTest(kind=kind):
                tactics = kind is BattleType.TACTICS
                battle = new_battle(kind, [self.copy], [self.orc], grid=painted_grid(5, 5, {}) if tactics else None,
                                    ally_zone={(0, 0)} if tactics else None)
                self.shared.show(battle)
                await self.until(lambda: self.player.battle and self.player.battle.id == self.shared.id)
                copy = self.player.battle
                self.assertIn("start zone for Hero" if tactics else "The DM starts the battle", drawn())
                if tactics:
                    await copy.place(copy.unplaced[0], (0, 0), facing="up")
                await self.start(battle)
                battle.turn_order.sort(key=lambda c: c.character is not self.copy)
                battle.turn_index = 0
                await self.until(lambda: copy.my_turn)
                self.assertIn("End Turn", drawn())
                battle.next_turn()
                await self.until(lambda: not copy.my_turn)
                shown = drawn()
                self.assertIn("The DM is playing Orc.", shown)
                self.assertNotIn("End Turn", shown)
                battle._change_health(self.orc, -1000)
                await self.until(copy.is_over)
                shown = drawn()
                self.assertIn("The DM ends the battle.", shown)
                self.assertNotIn("End Battle", shown)
                self.orc.__dict__["health"] = 60

    async def test_settled_takes_either(self):
        async def later():
            return 2
        self.assertEqual((await settled(1), await settled(later())), (1, 2))


if __name__ == "__main__":
    unittest.main()
