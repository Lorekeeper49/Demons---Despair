"""The characters at a table, over the real server: players' chosen characters reaching the DM, the DM's party,
and what the DM does to them reaching their players (core/table_party.py), dice included (desktop/table.py)."""
import asyncio
import unittest
from unittest import mock

import tests.support  # noqa: F401  (keeps the real save out of it)
import core.characters.demon_character as demon_character
import core.store as store
import core.table_party as table_party
from core.battle_setup import new_battle
from core.battle import BattleType
from core.i18n import options
from core.models import DemonAlly, DemonCharacter, DemonEnemy, set_roll_prompt
from core.network import NetworkClient
from core.table_party import Bringing, DMTable, character_of, sheet_of
from server.main import app as server_app


def person(cls, name, **fields):
    """Like tests.support.make, but with the weapons built into their species, as real ones have."""
    return cls(**{"names": {"English": name}, "species": "Human", "health": 60, "strength": 14, "defense": 0,
                  "speed": 4, "technique": 10, "support": 10, **fields})


class Sheets(unittest.TestCase):
    def test_a_sheet_makes_the_same_character_outside_the_roster(self):
        store.characters.clear()
        hero = person(DemonCharacter, "Hero", credits=5, proficencies={"History": 0.5})
        hero.set_tab_locked("skills")
        hero.health = 12
        copy = character_of(sheet_of(hero))
        self.assertEqual(sheet_of(copy), sheet_of(hero))
        self.assertEqual((copy.health, copy.locked_tabs, len(store.characters)), (12, ["skills"], 1))

    def test_pictures_on_this_computer_stay_here(self):
        hero = person(DemonCharacter, "Hero", image="C:/me/hero.png", icon="https://x.org/i.png")
        self.assertEqual((sheet_of(hero)["image"], sheet_of(hero)["icon"]), (None, "https://x.org/i.png"))

    def test_uids_tell_same_named_characters_apart_and_old_saves_get_one(self):
        a, b = person(DemonCharacter, "Twin"), person(DemonCharacter, "Twin")
        self.assertNotEqual(a.uid, b.uid)
        old = {k: v for k, v in a.__dict__.items() if k != "uid"}
        loaded = DemonCharacter.__new__(DemonCharacter)
        loaded.__setstate__(old)
        self.assertTrue(loaded.uid)


class ATable(unittest.IsolatedAsyncioTestCase):
    """The DM's app and Sam's. Both are in this process, so they share a roster: Sam's are the players'.
    No tests of its own."""

    async def asyncSetUp(self):
        import uvicorn
        store.characters.clear()
        for patch in (mock.patch.object(demon_character, "save_characters", store.save_characters),
                      mock.patch.object(table_party, "save_options", lambda: None),
                      mock.patch.object(table_party, "FLUSH_SECONDS", 0.01),
                      mock.patch.object(store, "save_watchers", []),
                      mock.patch.dict(options, {"table_characters": None})):
            patch.start()
            self.addCleanup(patch.stop)
        self.server = uvicorn.Server(uvicorn.Config(server_app, host="127.0.0.1", port=0, log_level="error"))
        self.serving = asyncio.create_task(self.server.serve())
        while not self.server.started:
            await asyncio.sleep(0.01)
        self.url = f"ws://127.0.0.1:{self.server.servers[0].sockets[0].getsockname()[1]}/ws"
        self.dm, self.sam, self.told = NetworkClient(), NetworkClient(), []
        self.table = DMTable(self.dm)
        self.bringing = Bringing(self.sam, lambda text, kind: self.told.append(text))
        self.hero, self.spare = person(DemonCharacter, "Hero"), person(DemonCharacter, "Spare")
        self.orc = person(DemonEnemy, "Orc")
        self.assertIsNone(await self.dm.connect(self.url, "Mara", dm=True))
        self.assertIsNone(await self.sam.connect(self.url, "Sam"))

    async def asyncTearDown(self):
        await self.sam.disconnect()
        await self.dm.disconnect()
        self.server.should_exit = True
        await self.serving

    async def until(self, condition):
        for _ in range(300):
            if condition():
                return
            await asyncio.sleep(0.01)
        self.fail("it never happened")

    async def quiet(self):
        """Until nothing's on its way: every change answered."""
        await asyncio.sleep(0.1)
        await self.until(lambda: all(g.token is None for g in self.table.guests))

    async def bring(self):
        self.bringing.bring(self.hero, True)
        await self.until(lambda: self.table.guests)
        return self.table.guests[0].character


class AtATable(ATable):
    async def test_only_the_ticked_ones_go_and_nobody_is_in_the_party(self):
        await asyncio.sleep(0.1)
        self.assertEqual(self.table.guests, [])  # two to choose from and none chosen
        copy = await self.bring()
        self.assertIsNot(copy, self.hero)
        self.assertEqual(sheet_of(copy), sheet_of(self.hero))
        self.assertEqual((len(self.table.guests), self.table.party), (1, []))
        self.assertEqual(self.table.player_of(copy), "Sam")
        self.assertFalse(any(c is copy for c in store.characters))
        self.table.add_to_party(copy)
        self.assertEqual(self.table.everyone(), [copy, self.orc])  # none of the roster's own party side
        self.bringing.bring(self.hero, False)
        await self.until(lambda: not self.table.guests)
        self.assertEqual(self.table.party, [])

    async def test_an_only_character_is_ticked_to_begin_with(self):
        self.assertEqual(self.bringing.brought(), [])
        store.delete_character(self.spare)
        await self.until(lambda: self.table.guests)

    async def test_locks_and_edits_reach_the_player(self):
        copy = await self.bring()
        copy.set_tab_locked("skills")
        await self.until(lambda: self.hero.locked_tabs == ["skills"])
        self.assertIn("The DM locked Hero's skills tab.", self.told)
        copy.set_actions_locked(True)
        await self.until(lambda: self.hero.actions_locked)
        copy.set_tab_locked("skills", False)
        await self.until(lambda: self.hero.locked_tabs == [])
        copy.set_tab_locked("stats")      # on and off again before the player's app can answer
        self.table._flush()
        copy.set_tab_locked("stats", False)
        await self.quiet()
        self.assertEqual((self.hero.locked_tabs, copy.locked_tabs), ([], []))
        copy.learn_action("Double Cut")
        await self.until(lambda: [a.name for a in self.hero.actions] == ["Double Cut"])

    async def test_the_players_own_changes_reach_the_dm(self):
        copy = await self.bring()
        self.hero.strength = 21
        await self.until(lambda: copy.strength == 21)

    async def test_both_changing_it_at_once_keeps_both(self):
        copy = await self.bring()
        for n in range(20):
            copy.health = 50 - n
            self.hero.credits = n
            await asyncio.sleep(0.004)
        await self.quiet()
        self.assertEqual((self.hero.health, copy.health, self.hero.credits, copy.credits), (31, 31, 19, 19))

    async def test_a_real_battle_is_saved_to_the_players_character(self):
        copy = await self.bring()
        self.table.add_to_party(copy)
        battle = new_battle(BattleType.STRATEGY, self.table.party_members(), [self.orc])
        set_roll_prompt(None)
        await battle.start()
        form = copy.attack_forms[0]
        battle._change_health(copy, -25)
        await self.until(lambda: self.hero.health == 35)
        self.assertIs(copy.attack_forms[0], form)  # what the battle's holding wasn't swapped
        battle._combatant_for(copy).standing = "dead"
        battle.aftermath()
        await self.until(lambda: self.hero.dead)

    async def test_what_happened_while_they_were_gone_catches_up(self):
        copy = await self.bring()
        self.table.add_to_party(copy)
        await self.sam.disconnect()
        await self.until(lambda: self.table.player_of(copy) is None)
        self.assertEqual(self.table.party_members(), [copy])  # kept for when they're back
        copy.health = 9
        self.hero.credits = 77
        self.assertIsNone(await self.sam.connect(self.url, "Sam"))
        await self.until(lambda: self.hero.health == 9 and copy.credits == 77)
        self.assertIs(self.table.guests[0].character, copy)
        await self.quiet()

    async def test_the_dm_coming_later_gets_them_too(self):
        await self.bring()
        await self.dm.disconnect()
        await self.until(lambda: self.sam.dm is None)
        self.assertEqual(self.table.guests, [])
        self.assertIsNone(await self.dm.connect(self.url, "Mara", dm=True))
        await self.until(lambda: self.table.guests)

    async def test_only_the_dm_can_change_one_and_only_what_was_brought(self):
        await self.bring()
        eve = NetworkClient()
        self.assertIsNone(await eve.connect(self.url, "Eve"))
        change = {"type": "sheet_change", "to": ["Sam"], "token": "x", "changes": {"current_health": 1}}
        await eve.send({**change, "uid": self.hero.uid})
        await self.dm.send({**change, "uid": self.spare.uid})
        await self.dm.send({**change, "uid": self.hero.uid, "changes": {"names": {"English": "Mud"}, "credits": 3}})
        await self.until(lambda: self.hero.credits == 3)
        self.assertEqual((self.hero.health, self.spare.health, self.hero.names["English"]), (60, 60, "Hero"))
        for bad in ({"current_health": "lots"}, {"locked_tabs": ["nonsense"]}, {"actions": [{"no": 1}]}, None):
            await self.dm.send({**change, "uid": self.hero.uid, "changes": bad})
        await self.dm.send({**change, "uid": self.hero.uid, "changes": {"credits": 4}})
        await self.until(lambda: self.hero.credits == 4)
        self.assertEqual((self.hero.health, self.hero.locked_tabs, self.hero.actions), (60, [], []))
        await eve.disconnect()

    async def test_bad_sheets_are_reported_and_change_nothing(self):
        await self.sam.send({"type": "sheets", "to": ["Mara"], "characters": [
            {"uid": "1", "sheet": {"nope": 1}}, 5, {"uid": "2", "sheet": sheet_of(self.orc)}]})
        await self.until(lambda: self.table.problems.get("Sam"))
        self.assertEqual((len(self.table.problems["Sam"]), self.table.guests), (3, []))
        self.assertEqual(len(store.characters), 3)

    async def test_the_dms_own_ally_can_join_but_an_enemy_cant(self):
        ally = person(DemonAlly, "Ally")
        self.table.add_to_party(ally)
        self.assertEqual(self.table.party_members(), [ally])
        with self.assertRaises(ValueError):
            self.table.add_to_party(self.orc)
        store.delete_character(ally)
        self.assertEqual(self.table.party_members(), [])


class PlayersDice(unittest.IsolatedAsyncioTestCase):
    async def test_a_players_roll_is_asked_of_their_app_and_the_rest_here(self):
        import core.models as models
        from desktop import roll_calls
        from desktop import table as desktop_table
        set_roll_prompt(None)
        hero, orc = person(DemonCharacter, "Hero"), person(DemonEnemy, "Orc")
        asked = []

        async def by_player(player, request):
            asked.append((player, request.name, request.sides, request.bonus, request.advantage))
            return 17
        with mock.patch.object(desktop_table.table, "player_of", lambda c: "Sam" if c is hero else None), \
                mock.patch.object(roll_calls, "roll_by_player", by_player):
            self.assertEqual(await models.prompt_roll(20, 2, hero, advantage=1), [17])
            await models.prompt_roll(20, 2, orc)
        self.assertEqual(asked, [("Sam", "Hero", 20, 2, 1)])


if __name__ == "__main__":
    unittest.main()
