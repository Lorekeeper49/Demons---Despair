"""Rolls the DM calls for: what each character adds (core/roll_call.py), and the whole trip through the
real table server from the DM's app to a player's and back (desktop/network.py, desktop/roll_calls.py)."""
import contextlib
import asyncio
import json
import unittest
from unittest import mock

from tests.support import make
import core.party as party
import core.store as store
from core.models import CPUEnemy, DemonCharacter, DemonEnemy, roulette_values, set_roll_prompt
from core.roll_call import CHECKS, RollRequest, build_request, passes, perform, request_from_message
from desktop import roll_calls, roll_panel
from desktop.network import NetworkClient, network
from server.main import app as server_app


class Requests(unittest.TestCase):
    def setUp(self):
        store.characters.clear()
        self.addCleanup(party._state.__setitem__, "d20_bonus", 0)

    def test_a_skill_check_adds_the_skill_the_dms_extra_and_the_party_bonus(self):
        party.set_party_d20_bonus(2)
        hero = make(DemonCharacter, "Hero", wisdom=14, proficencies={"Perception": 1}, proficiency_bonus=3)
        request = build_request(hero, "Hero", "skill:Perception", extra=-1)
        self.assertEqual(request.parts, (("Perception", 5), ("extra", -1), ("party", 2)))
        self.assertEqual(request.explain(16), "Natural 10 + 5 (Perception) - 1 (extra) + 2 (party) = 16")

    def test_the_other_checks(self):
        hero = make(DemonCharacter, "Hero", charisma=8, initiative_bonus=4)
        self.assertEqual(build_request(hero, "Hero", "ability:charisma").bonus, -1)
        self.assertEqual(build_request(hero, "Hero", "initiative").bonus, 4)
        self.assertEqual(build_request(hero, "Hero", "plain", sides=6).sides, 6)
        self.assertEqual(build_request(hero, "Hero", "skill:History", sides=6).sides, 20)
        for bad in (dict(check="skill:Juggling"), dict(check="plain", sides=7), dict(check="plain", advantage=2)):
            with self.subTest(bad), self.assertRaises(ValueError):
                build_request(hero, "Hero", **bad)

    def test_every_check_can_be_called_for_everyone(self):
        for character in (make(DemonCharacter, "A"), make(DemonEnemy, "B"), make(CPUEnemy, "C")):
            for check in CHECKS:
                build_request(character, "X", check)

    def test_enemies_dont_get_the_party_bonus(self):
        party.set_party_d20_bonus(2)
        self.assertEqual(build_request(make(DemonEnemy, "Orc"), "Orc", "plain").bonus, 0)

    def test_natural_1_and_20_against_a_dc(self):
        request = RollRequest("Hero", "d20", 20, (("x", 30),))
        self.assertTrue(passes(request, 50, 45))
        self.assertFalse(passes(request, -20, 5))
        self.assertTrue(passes(request, 14, 14))
        self.assertIsNone(passes(request, 14, None))

    def test_a_message_round_trips_and_says_nothing_of_a_dc(self):
        request = build_request(make(DemonCharacter, "Hero", wisdom=14), "Hero", "skill:Insight", advantage=1)
        data = json.loads(json.dumps(request.to_message()))
        self.assertEqual(request_from_message(data), request)
        self.assertNotIn("dc", data)

    def test_a_bad_message_is_refused(self):
        good = {"name": "H", "what": "d20", "sides": 20, "parts": [["x", 1]], "advantage": 0}
        request_from_message(good)
        for bad in (None, [], {}, {**good, "sides": 10**9}, {**good, "sides": "20"}, {**good, "parts": [["x", 1.5]]},
                    {**good, "parts": [["x"]]}, {**good, "parts": [["x", 10**9]]}, {**good, "advantage": 5},
                    {**good, "parts": [["x", 1]] * 99}):
            with self.subTest(bad), self.assertRaises(ValueError):
                request_from_message(bad)

    def test_advantage_keeps_the_better_of_two(self):
        rolled = iter([4, 15])

        async def prompt(sides, bonus, name, title_suffix="", *, describe=None):
            return roulette_values(sides, bonus)[next(rolled) - 1]

        set_roll_prompt(prompt)
        self.addCleanup(set_roll_prompt, None)
        self.assertEqual(asyncio.run(perform(RollRequest("Hero", "d20", 20, (("x", 1),), 1))), 16)


class WhoPlaysWhom(unittest.TestCase):
    def setUp(self):
        store.characters.clear()
        self.justo = make(DemonCharacter, "Justo Makidolo")

    def test_by_full_name_or_part_of_it(self):
        self.assertEqual(roll_panel.guess_player(self.justo, ["Sam", "justo"]), "justo")
        self.assertEqual(roll_panel.guess_player(self.justo, ["Justo", "Justo Makidolo"]), "Justo Makidolo")

    def test_no_guess_when_unsure(self):
        self.assertEqual(roll_panel.guess_player(self.justo, ["Sam", "Just"]), "")
        self.assertEqual(roll_panel.guess_player(self.justo, ["Justo", "Makidolo"]), "")


class Player(NetworkClient):
    """Another computer's connection, that records what it's sent."""

    def __init__(self):
        super().__init__()
        self.got = []
        for kind in ("roll_request", "roll_cancel"):
            self.handlers[kind] = self.got.append


class OverTheServer(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import uvicorn
        store.characters.clear()
        roll_calls.calls.clear()
        network.messages.clear()
        self.server = uvicorn.Server(uvicorn.Config(server_app, host="127.0.0.1", port=0, log_level="error"))
        self.serving = asyncio.create_task(self.server.serve())
        while not self.server.started:
            await asyncio.sleep(0.01)
        self.url = f"ws://127.0.0.1:{self.server.servers[0].sockets[0].getsockname()[1]}/ws"
        self.player, self.other = Player(), Player()
        self.assertIsNone(await network.connect(self.url, "DM"))
        self.assertIsNone(await self.player.connect(self.url, "Justo"))
        await self.until(lambda: network.available_clients == ["Justo"])
        self.hero = make(DemonCharacter, "Justo Makidolo")

    async def asyncTearDown(self):
        for client in (network, self.player, self.other):
            await client.disconnect()
        self.server.should_exit = True
        await self.serving

    async def until(self, condition):
        for _ in range(300):
            if condition():
                return
            await asyncio.sleep(0.01)
        self.fail("it never happened")

    async def ask(self, **options):
        call = await roll_calls.call_roll([(self.hero, "Justo Makidolo", 0, "Justo")], "skill:History", **options)
        await self.until(lambda: self.player.got)
        return call.entries[0], self.player.got[-1]

    async def answer(self, client, message, **fields):
        await client.send({"to": ["DM"], "id": message["id"], **fields})

    async def test_there_and_back(self):
        entry, message = await self.ask(dc=14)
        self.assertNotIn("14", json.dumps(message["request"]))
        await self.answer(self.player, message, type="roll_ack")
        await self.until(lambda: entry.status == roll_calls.ROLLING)
        await self.answer(self.player, message, type="roll_result", value=12)
        await self.until(lambda: entry.status == roll_calls.DONE)
        self.assertEqual(entry.value, 12)

    async def test_an_impossible_result_isnt_taken(self):
        entry, message = await self.ask()
        await self.answer(self.player, message, type="roll_result", value=999)
        await self.until(lambda: entry.status == roll_calls.STOPPED)
        self.assertIsNone(entry.value)

    async def test_nobody_else_can_answer(self):
        await self.other.connect(self.url, "Sam")
        entry, message = await self.ask()
        await self.answer(self.other, message, type="roll_result", value=12)
        await asyncio.sleep(0.1)
        self.assertTrue(entry.pending)

    async def test_calling_it_off_tells_the_player(self):
        entry, message = await self.ask()
        await roll_calls.cancel(entry)
        await self.until(lambda: self.player.got[-1]["type"] == "roll_cancel")
        self.assertEqual(self.player.got[-1]["id"], message["id"])
        await self.answer(self.player, message, type="roll_result", value=12)  # too late
        await asyncio.sleep(0.05)
        self.assertIsNone(entry.value)

    async def test_a_player_who_leaves_doesnt_leave_it_waiting(self):
        entry, _ = await self.ask()
        await self.player.disconnect()
        await self.until(lambda: not entry.pending)
        self.assertIn("disconnected", entry.note)

    async def test_a_cpu_run_character_just_rolls(self):
        call = await roll_calls.call_roll([(make(CPUEnemy, "Imp"), "Imp", 0, "Justo")], "plain")
        self.assertIn(call.entries[0].value, roulette_values(20, 0))
        self.assertEqual(self.player.got, [])

    async def test_nobody_picked(self):
        with self.assertRaises(ValueError):
            await roll_calls.call_roll([], "plain")

    async def test_a_taken_name_is_refused_and_its_owner_stays(self):
        self.assertIn("already taken", await self.other.connect(self.url, "DM"))
        self.assertFalse(self.other.connected)
        self.assertIsNone(await self.player.send_chat("hello"))
        await self.until(lambda: any(m.get("content") == "hello" for m in network.messages))

    async def test_a_private_message_never_becomes_a_broadcast(self):
        await self.other.connect(self.url, "Sam")
        await self.until(lambda: len(network.available_clients) == 2)
        network.recipients = {"Justo"}
        self.assertIsNone(await network.send_chat("secret"))
        await self.until(lambda: any(m.get("content") == "secret" for m in self.player.messages))
        await self.player.disconnect()
        await self.until(lambda: network.available_clients == ["Sam"])
        self.assertIn("Justo", await network.send_chat("another secret"))
        await asyncio.sleep(0.05)
        self.assertFalse([m for m in self.other.messages if "secret" in m.get("content", "")])

    async def test_a_broadcast_shows_once_to_its_sender(self):
        network.recipients = set()
        self.assertIsNone(await network.send_chat("hi all"))
        await self.until(lambda: any(m.get("content") == "hi all" for m in self.player.messages))
        await asyncio.sleep(0.05)
        self.assertEqual(len([m for m in network.messages if m.get("content") == "hi all"]), 1)

    async def test_a_failing_page_callback_doesnt_end_the_connection(self):
        def broken(_):
            raise RuntimeError("that page is gone")

        network.on_message = broken
        self.addCleanup(setattr, network, "on_message", None)
        with self.assertLogs("desktop.network", "ERROR"):
            await self.player.send_chat("one")
            await self.until(lambda: any(m.get("content") == "one" for m in network.messages))
        self.assertTrue(network.connected)


class Page:
    """As much of a NiceGUI client as a prompt needs."""

    def __init__(self):
        self.content = contextlib.nullcontext()
        self.is_deleted = False
        self.has_socket_connection = True


class APageGoingAway(unittest.IsolatedAsyncioTestCase):
    async def test_the_prompt_comes_back_on_the_next_page(self):
        shown = []

        async def prompt(request):
            shown.append(request)
            if len(shown) == 1:
                await asyncio.sleep(60)  # nobody answers on the page that's about to go
            return 12

        first, second = Page(), Page()
        with mock.patch.object(roll_calls, "_clients", [first]), mock.patch.object(roll_calls, "perform", prompt), \
                mock.patch.object(roll_calls, "PAGE_CHECK_SECONDS", 0.01):
            rolling = asyncio.create_task(roll_calls._prompt_here("a roll"))
            await asyncio.sleep(0.05)
            first.is_deleted = True
            await asyncio.sleep(0.05)
            self.assertFalse(rolling.done())  # waiting for a page to open
            roll_calls._clients.append(second)
            self.assertEqual(await asyncio.wait_for(rolling, 5), 12)
        self.assertEqual(shown, ["a roll", "a roll"])


if __name__ == "__main__":
    unittest.main()
