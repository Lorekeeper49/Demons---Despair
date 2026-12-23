"""The table's chat, over the real server: who a message reaches, and above all who it doesn't
(core/network.py, server/manager.py)."""
import asyncio
import unittest

import tests.support  # noqa: F401  (keeps the real save out of it)
from core.network import MAX_CHAT, NetworkClient
from server.main import app as server_app, manager


class Ticks(unittest.TestCase):
    """Who's ticked, with no server: the DM and three players, seen from Ann's app."""

    def setUp(self):
        self.ann = NetworkClient()
        self.ann.name = "Ann"
        self.at_table("Ann", "Zed", "bob", "Cat")

    def at_table(self, *names, dm="Zed"):
        self.ann._handle({"type": "client_list", "clients": list(names), "dm": dm})

    def ticked(self):
        return [name for name in self.ann.available_clients if self.ann.is_ticked(name)]

    def test_the_dm_is_listed_first_and_everyone_is_ticked_to_begin_with(self):
        self.assertEqual(self.ann.people, ["Zed", "bob", "Cat"])
        self.assertTrue(self.ann.to_all)
        self.assertEqual(self.ticked(), ["Zed", "bob", "Cat"])

    def test_unticking_and_ticking_again(self):
        self.ann.tick("Zed", False)
        self.assertEqual((self.ann.to_all, self.ticked()), (False, ["bob", "Cat"]))
        self.ann.tick("bob", False)
        self.ann.tick("Zed", True)
        self.assertFalse(self.ann.to_all)
        self.ann.tick("bob", True)
        self.assertTrue(self.ann.to_all)

    def test_the_everyone_tick(self):
        self.ann.tick_everyone(False)
        self.assertEqual(self.ticked(), [])
        self.ann.tick("Cat", True)
        self.assertEqual(self.ticked(), ["Cat"])
        self.ann.tick_everyone(True)
        self.assertEqual(self.ticked(), ["Zed", "bob", "Cat"])

    def test_someone_who_joins_is_ticked_only_if_its_everyone(self):
        self.at_table("Ann", "Zed", "bob", "Cat", "Dan")
        self.assertIn("Dan", self.ticked())
        self.ann.tick("Zed", False)
        self.at_table("Ann", "Zed", "bob", "Cat", "Dan", "Eve")
        self.assertEqual(self.ticked(), ["bob", "Cat", "Dan"])

    def test_someone_unticked_who_leaves_and_comes_back_is_still_unticked(self):
        self.ann.tick("Zed", False)
        self.at_table("Ann", "bob", "Cat", dm=None)
        self.ann.tick("bob", False)
        self.ann.tick("bob", True)  # everyone here is ticked now, but that isn't everyone
        self.at_table("Ann", "Zed", "bob", "Cat")
        self.assertEqual(self.ticked(), ["bob", "Cat"])

    def test_someone_ticked_who_leaves_stays_listed(self):
        self.ann.tick("bob", False)
        self.at_table("Ann", "Zed", "bob")
        self.assertEqual((self.ann.people, self.ann.missing_recipients), (["Zed", "bob", "Cat"], ["Cat"]))
        self.ann.tick("Cat", False)
        self.assertEqual(self.ann.people, ["Zed", "bob"])

    def test_a_server_from_before_that_names_no_dm(self):
        self.ann._handle({"type": "client_list", "clients": ["Ann", "bob"]})
        self.assertEqual((self.ann.dm, self.ann.people), (None, ["bob"]))

    def test_the_log_is_kept_to_a_length(self):
        for n in range(700):
            self.ann._handle({"type": "chat", "from": "bob", "to": [], "content": str(n)})
        self.assertEqual((len(self.ann.messages), self.ann.messages[-1]["content"]), (500, "699"))


class OverTheServer(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import uvicorn
        self.server = uvicorn.Server(uvicorn.Config(server_app, host="127.0.0.1", port=0, log_level="error"))
        self.serving = asyncio.create_task(self.server.serve())
        while not self.server.started:
            await asyncio.sleep(0.01)
        self.url = f"ws://127.0.0.1:{self.server.servers[0].sockets[0].getsockname()[1]}/ws"
        self.clients = []
        self.dm = await self.join("Mara", dm=True)
        self.ann, self.bob, self.cat = [await self.join(name) for name in ("Ann", "Bob", "Cat")]
        await self.until(lambda: all(len(c.available_clients) == 3 for c in self.clients))

    async def asyncTearDown(self):
        for client in self.clients:
            await client.disconnect()
        self.server.should_exit = True
        await self.serving
        self.assertEqual((manager.client_names, manager._dm), ([], None))

    async def join(self, name, **options):
        client = NetworkClient()
        self.clients.append(client)
        self.assertIsNone(await client.connect(self.url, name, **options))
        return client

    async def until(self, condition):
        for _ in range(300):
            if condition():
                return
            await asyncio.sleep(0.01)
        self.fail("it never happened")

    async def got(self, sender, text):
        """Who has `text`, once anything still on its way has come: everyone's connection is in order, so a
        message sent to all afterwards by the same person arrives last."""
        was = (sender.to_all, set(sender.recipients), set(sender._unticked))
        sender.tick_everyone(True)
        marker = f"after {text}"
        self.assertIsNone(await sender.send_chat(marker))
        sender.to_all, sender.recipients, sender._unticked = was
        others = [c for c in self.clients if c.connected and c is not sender]
        await self.until(lambda: all(any(m["content"] == marker for m in c.messages) for c in others))
        return {c.name for c in self.clients if any(m["content"] == text for m in c.messages)}

    async def test_the_dm_is_marked_for_everyone(self):
        self.assertEqual({c.dm for c in self.clients}, {"Mara"})
        self.assertEqual(self.ann.people, ["Mara", "Bob", "Cat"])

    async def test_everyone_gets_it_by_default_whoever_sends_it(self):
        for sender in self.clients:
            self.assertIsNone(await sender.send_chat(f"hi from {sender.name}"))
            self.assertEqual(await self.got(sender, f"hi from {sender.name}"), {"Mara", "Ann", "Bob", "Cat"})

    async def test_every_choice_of_people_reaches_exactly_them(self):
        others = ["Mara", "Bob", "Cat"]
        for picks in range(1, 8):
            chosen = {name for bit, name in enumerate(others) if picks >> bit & 1}
            self.ann.tick_everyone(False)
            for name in chosen:
                self.ann.tick(name, True)
            with self.subTest(chosen):
                self.assertIsNone(await self.ann.send_chat(f"secret {picks}"))
                self.assertEqual(await self.got(self.ann, f"secret {picks}"), {"Ann"} | chosen)

    async def test_players_can_leave_the_dm_out(self):
        self.ann.tick("Mara", False)
        self.assertIsNone(await self.ann.send_chat("don't tell the DM"))
        self.assertEqual(await self.got(self.ann, "don't tell the DM"), {"Ann", "Bob", "Cat"})
        msg = next(m for m in self.bob.messages if m["content"] == "don't tell the DM")
        self.assertEqual((msg["from"], self.bob.addressed(msg)), ("Ann", "you, Cat"))

    async def test_nobody_ticked_sends_to_nobody(self):
        self.ann.tick_everyone(False)
        self.assertIn("nobody's ticked", await self.ann.send_chat("psst"))
        self.assertEqual(await self.got(self.ann, "psst"), set())

    async def test_a_newcomer_doesnt_get_a_private_one_or_what_was_said_before(self):
        self.ann.tick("Cat", False)
        eve = await self.join("Eve")
        await self.until(lambda: "Eve" in self.ann.available_clients)
        self.assertIsNone(await self.ann.send_chat("just us"))
        self.assertEqual(await self.got(self.ann, "just us"), {"Ann", "Mara", "Bob"})
        self.assertFalse([m for m in eve.messages if m["type"] == "chat" and not m["content"].startswith("after")])

    async def test_one_who_left_holds_a_private_message_back_until_unticked(self):
        self.ann.tick("Mara", False)
        await self.bob.disconnect()
        await self.until(lambda: "Bob" not in self.ann.available_clients)
        self.assertIn("Bob isn't connected", await self.ann.send_chat("secret"))
        self.ann.tick("Bob", False)
        self.assertIsNone(await self.ann.send_chat("secret"))
        self.assertEqual(await self.got(self.ann, "secret"), {"Ann", "Cat"})

    async def test_a_dropped_connection_doesnt_turn_a_private_chat_public(self):
        self.ann.tick("Mara", False)
        await manager._clients["Ann"].close()  # the server's end goes
        await self.until(lambda: not self.ann.connected)
        self.assertIsNotNone(await self.ann.connect("ws://127.0.0.1:1/ws", "Ann"))  # not back yet
        await self.until(lambda: "Ann" not in manager.client_names)
        self.assertIsNone(await self.ann.connect(self.url, "Ann"))
        await self.until(lambda: len(self.ann.available_clients) == 3)
        self.assertIsNone(await self.ann.send_chat("still secret"))
        self.assertEqual(await self.got(self.ann, "still secret"), {"Ann", "Bob", "Cat"})

    async def test_leaving_the_table_goes_back_to_everyone(self):
        self.ann.tick("Mara", False)
        await self.ann.disconnect()
        self.assertTrue(self.ann.to_all)

    async def test_the_server_never_guesses_who_a_message_is_for(self):
        """Straight to the server, as a broken or tampered-with app might."""
        for to in ("Bob", None, {"Bob": 1}, ["Bob", 5], 7):
            with self.subTest(to):
                await self.ann.send({"type": "chat", "to": to, "content": f"odd {to}"})
                self.assertEqual(await self.got(self.ann, f"odd {to}"), set())
        self.assertTrue(any("nobody got it" in m["content"] for m in self.ann.messages))
        for content in (None, "", "   ", ["x"], "x" * (MAX_CHAT + 1)):
            await self.ann.send({"type": "chat", "to": [], "content": content})
        await self.ann.send_chat("fine")
        await self.until(lambda: any(m["content"] == "fine" for m in self.bob.messages))
        self.assertEqual([m["content"] for m in self.bob.messages if m["type"] == "chat" and m["from"] == "Ann"
                          and not m["content"].startswith("after")], ["fine"])
        self.assertTrue(self.ann.connected)

    async def test_nobody_can_write_as_someone_else(self):
        await self.ann.send({"type": "chat", "to": [], "content": "gold for all", "from": "Mara", "_sent": True})
        await self.until(lambda: any(m["content"] == "gold for all" for m in self.bob.messages))
        msg = next(m for m in self.bob.messages if m["content"] == "gold for all")
        self.assertEqual((msg["from"], "_sent" in msg), ("Ann", False))

    async def test_told_when_someone_had_just_left(self):
        await self.ann.send({"type": "chat", "to": ["Bob", "Ghost"], "content": "boo"})
        await self.until(lambda: any("Ghost had already left" in m["content"] for m in self.ann.messages))
        self.assertTrue(any(m["content"] == "boo" for m in self.bob.messages))

    async def test_one_dm_and_no_lookalike_names(self):
        extra = NetworkClient()
        self.assertIn("already has a DM: Mara", await extra.connect(self.url, "Max", dm=True))
        self.assertIn("already taken", await extra.connect(self.url, "bob"))
        self.assertIn("up to 40", await extra.connect(self.url, "x" * 41))
        self.assertFalse(extra.connected)
        await self.dm.disconnect()
        await self.until(lambda: self.ann.dm is None)
        self.assertIsNone(await extra.connect(self.url, "Max", dm=True))
        self.clients.append(extra)
        await self.until(lambda: self.ann.dm == "Max")

    async def test_what_cant_be_sent(self):
        self.assertIn(str(MAX_CHAT), await self.ann.send_chat("x" * (MAX_CHAT + 1)))
        self.assertIsNone(await self.ann.send_chat("   "))
        self.assertEqual([m for m in self.ann.messages if m["type"] == "chat"], [])
        for client in (self.dm, self.bob, self.cat):
            await client.disconnect()
        await self.until(lambda: not self.ann.available_clients)
        self.assertIn("nobody else", await self.ann.send_chat("hello?"))
        await self.ann.disconnect()
        self.assertIn("not at a table", await self.ann.send_chat("hello?"))

    async def test_any_text_arrives_as_written(self):
        for text in ('<b>bold</b> <script>alert("x")</script>', "日本語 🎲 ñ", "line one\nline two", "{}[]\\\"'"):
            self.assertIsNone(await self.ann.send_chat(text))
            self.assertEqual(await self.got(self.ann, text), {"Mara", "Ann", "Bob", "Cat"})

    async def test_unread_counts_others_messages_only(self):
        self.assertIsNone(await self.ann.send_chat("one"))
        self.assertIsNone(await self.ann.send_chat("two"))
        await self.until(lambda: self.bob.unread == 2)
        self.assertEqual(self.ann.unread, 0)

    async def test_many_at_once(self):
        await asyncio.gather(*(c.send_chat(f"{c.name} {n}") for n in range(40) for c in self.clients))
        for client in self.clients:
            await self.until(lambda: sum(m["type"] == "chat" for m in client.messages) == 160)
            for other in self.clients:  # in the order they were written
                said = [m["content"] for m in client.messages if m.get("from") == other.name]
                self.assertEqual(said, [f"{other.name} {n}" for n in range(40)])


if __name__ == "__main__":
    unittest.main()
