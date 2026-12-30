"""Joining a table by link: the forms an address comes in, the QR code's link, the server's page behind it,
and waiting for a free Render server that's asleep (core/table_link.py, core/network.py, server/join_page.py)."""
import asyncio
import re
import unittest
import urllib.request
import xml.etree.ElementTree as ET
from unittest import mock
from urllib.parse import quote

import tests.support  # noqa: F401  (keeps the real save out of it)
from tests.support import ROOT
from core import network as network_module
from core.network import NetworkClient
from core.table_link import APP_SCHEME, join_page, table_address
from server.join_page import JOIN_PAGE
from server.main import app as server_app

RENDER = "wss://my-table.onrender.com/ws"


class Addresses(unittest.TestCase):
    def test_every_way_of_writing_it(self):
        for text in (RENDER, f" {RENDER}\n", "https://my-table.onrender.com", "https://my-table.onrender.com/",
                     "my-table.onrender.com", "My-Table.onrender.com/join", "https://my-table.onrender.com/join",
                     f"demonsanddespair://join?table={quote(RENDER, safe='')}"):
            with self.subTest(text):
                self.assertEqual(table_address(text), RENDER)
        for text, address in (("localhost:8765", "ws://localhost:8765/ws"),
                              ("192.168.1.20:8765", "ws://192.168.1.20:8765/ws"),
                              ("http://[::1]:8765/join", "ws://[::1]:8765/ws"),
                              ("ws://127.0.0.1:5/other", "ws://127.0.0.1:5/other")):
            with self.subTest(text):
                self.assertEqual(table_address(text), address)

    def test_what_isnt_one(self):
        for text in ("", "wss://", "ftp://x.com", "javascript://x", "demonsanddespair://join", "two words",
                     "x.com:notaport", "http://[::1", "demonsanddespair://join?table=demonsanddespair://join"):
            with self.subTest(text):
                self.assertIsNone(table_address(text))

    def test_the_qr_link_leads_back_to_the_same_table(self):
        self.assertEqual(join_page(RENDER), "https://my-table.onrender.com/join")
        self.assertEqual(table_address(join_page(RENDER)), RENDER)

    def test_a_phone_is_never_sent_to_its_own_localhost(self):
        for host in ("localhost", "127.0.0.1", "[::1]"):
            self.assertEqual(join_page(f"ws://{host}:8765/ws", this_computer="192.168.1.20"),
                             "http://192.168.1.20:8765/join")
        self.assertEqual(join_page(RENDER, this_computer="192.168.1.20"), "https://my-table.onrender.com/join")

    def test_page_and_android_agree_on_the_link(self):
        self.assertIn(f'"{APP_SCHEME}://join?table="', JOIN_PAGE)
        spec = (ROOT / "buildozer.spec").read_text(encoding="utf-8")
        path = re.search(r"^android\.manifest\.intent_filters = (.+)$", spec, re.M).group(1).strip()
        xml = (ROOT / path).read_text(encoding="utf-8")
        android = "http://schemas.android.com/apk/res/android"
        data = ET.fromstring(xml.replace("<intent-filter>", f'<intent-filter xmlns:android="{android}">')).find("data")
        self.assertEqual((data.get(f"{{{android}}}scheme"), data.get(f"{{{android}}}host")), (APP_SCHEME, "join"))
        self.assertRegex(spec, r"(?m)^android\.manifest\.launch_mode = singleTask$")


class Asleep(Exception):
    def __init__(self, status):
        self.response = mock.Mock(status_code=status)


class WakingUp(unittest.IsolatedAsyncioTestCase):
    async def open(self, url, *answers):
        connect = mock.AsyncMock(side_effect=answers)
        with mock.patch("websockets.connect", connect), mock.patch.object(network_module, "_WAKE_PAUSE", 0):
            try:
                return await network_module._open(url), connect.await_count
            except Exception as exc:
                return exc, connect.await_count

    async def test_keeps_trying_one_thats_asleep(self):
        self.assertEqual(await self.open(RENDER, Asleep(503), TimeoutError(), Asleep(200), "open"), ("open", 4))

    async def test_gives_up_at_once_on_anything_else(self):
        for wrong in (Asleep(404), OSError("no such host")):
            self.assertEqual(await self.open(RENDER, wrong), (wrong, 1))
        asleep = Asleep(503)
        self.assertEqual(await self.open("ws://127.0.0.1:1/ws", asleep), (asleep, 1))

    async def test_gives_up_in_the_end(self):
        asleep = Asleep(503)
        with mock.patch.object(network_module, "_WAKE_TIME", 0):
            self.assertEqual(await self.open(RENDER, asleep), (asleep, 1))


class OverTheServer(unittest.IsolatedAsyncioTestCase):
    async def test_the_page_is_served_and_its_link_joins(self):
        import uvicorn
        server = uvicorn.Server(uvicorn.Config(server_app, host="127.0.0.1", port=0, log_level="error"))
        serving = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        client = NetworkClient()
        try:
            self.assertIn("isn't a table's address", await client.connect("nonsense here", "Ann"))
            page = join_page(f"ws://127.0.0.1:{port}/ws")
            with await asyncio.to_thread(urllib.request.urlopen, page) as answer:
                self.assertEqual(answer.read().decode(), JOIN_PAGE)
                self.assertIn("text/html", answer.headers["content-type"])
            self.assertIsNone(await client.connect(page, "Ann"))
            self.assertEqual(client.url, f"ws://127.0.0.1:{port}/ws")
        finally:
            await client.disconnect()
            server.should_exit = True
            await serving


if __name__ == "__main__":
    unittest.main()
