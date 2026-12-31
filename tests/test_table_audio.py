"""What the DM plays reaching the players, over the real server: the files (server/files.py), the messages
(core/table_audio.py). The phone's player: tests/test_phone_audio.py."""
import asyncio
import hashlib
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import tests.support  # noqa: F401  (keeps the real save out of it)
import core.table_audio as table_audio
from core.i18n import options
from core.music_song import Song, SongSegment
from core.network import NetworkClient
from core.table_audio import DMAudio, PlayerAudio, advance, apart, check_play, check_track
from server.main import app as server_app, manager

PARTS = [[0, 0.0, 10.0, False], [0, 10.0, 30.0, True], [0, 30.0, 35.0, False]]


def play(**changes) -> dict:
    return {"region": 0, "pos": 0.0, "playing": True, "paused": False, "loop": None, "volume": 1.0, "rate": 1.0,
            "pitch": 1.0, **changes}


class WhereItsGotTo(unittest.TestCase):
    def at(self, elapsed, **changes):
        now = advance(PARTS, play(**changes), elapsed)
        return now["region"], round(now["pos"], 3), now["playing"]

    def test_runs_on_and_goes_round(self):
        self.assertEqual(self.at(4), (0, 4, True))
        self.assertEqual(self.at(12), (1, 12, True))
        self.assertEqual(self.at(35), (1, 15, True))
        self.assertEqual(self.at(4, region=2, pos=30.0), (2, 34, True))
        self.assertEqual(self.at(6, region=2, pos=30.0), (2, 35, False))
        self.assertEqual(self.at(3, rate=2.0), (0, 6, True))
        self.assertEqual(self.at(9, loop=[2.0, 5.0]), (0, 3, True))
        self.assertEqual(self.at(9, paused=True), (0, 0, True))
        self.assertEqual(advance([[0, 0.0, None, True]], play(), 99)["pos"], 99)

    def test_apart(self):
        loop = play(region=1, pos=10.05)
        self.assertFalse(apart(PARTS, loop, play(region=1, pos=29.95)))  # just either side of the wrap
        self.assertTrue(apart(PARTS, loop, play(region=1, pos=20.0)))
        self.assertTrue(apart(PARTS, loop, {**loop, "paused": True}))

    def test_nonsense_is_refused(self):
        file = {"id": "a" * 64, "ext": "ogg", "size": 5}
        good = {"files": [file], "regions": PARTS}
        check_track(good)
        for bad in ({**good, "files": [{**file, "id": "../../evil"}]}, {**good, "files": [{**file, "ext": "exe"}]},
                    {**good, "files": [{**file, "size": 10 ** 12}]}, {**good, "regions": [[1, 0, 5, False]]},
                    {**good, "regions": [[0, 5, 5, True]]}, {**good, "regions": []}):
            with self.subTest(bad), self.assertRaises((ValueError, IndexError)):
                check_track(bad)
        for bad in (play(region=3), play(region=-1), play(pos=float("nan")), play(loop=[3, 3])):
            with self.subTest(bad), self.assertRaises(ValueError):
                check_play(bad, PARTS)


class Player:
    """Stands in for an app's player: notes what it was told."""
    def __init__(self):
        self.streams, self.sounds, self.loads = {}, [], 0

    async def follow(self, kind, paths, track, now):
        self.streams[kind] = ([p.read_bytes() for p in paths], track, now())

    async def sound(self, kind, path, volume):
        self.sounds.append((kind, path.read_bytes() if path else None))


class AtATable(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import uvicorn
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for patch in (mock.patch.object(table_audio, "save_options", lambda: None),
                      mock.patch.object(table_audio, "TICK", 0.02), mock.patch.dict(options, {"table_audio": True})):
            patch.start()
            self.addCleanup(patch.stop)
        self.server = uvicorn.Server(uvicorn.Config(server_app, host="127.0.0.1", port=0, log_level="error"))
        self.serving = asyncio.create_task(self.server.serve())
        while not self.server.started:
            await asyncio.sleep(0.01)
        self.port = self.server.servers[0].sockets[0].getsockname()[1]
        self.url = f"ws://127.0.0.1:{self.port}/ws"
        self.sfx = self.file("door.wav", b"creak" * 1000)
        self.dm_net, self.dm, self.players = NetworkClient(), None, []
        self.dm = DMAudio(self.dm_net, lambda: [self.sfx])
        self.assertIsNone(await self.dm_net.connect(self.url, "Mara", dm=True))
        self.sam = await self.join("Sam")
        self.song = Song("Battle", "", Path(), Path(), [SongSegment(0, self.file("audio.opus", b"music" * 90000), False)],
                         [10.0], [30.0])
        self.status = {"ready": True, "starting": False, "playing": False, "paused": False, "regionIndex": 0,
                       "position": 0.0, "manualLoop": None, "regions": PARTS, "rate": 1.0, "pitch": 1.0}

    async def asyncTearDown(self):
        for audio in self.players:
            await audio.network.disconnect()
        await self.dm_net.disconnect()
        await asyncio.sleep(0.05)
        self.server.should_exit = True
        await self.serving

    def file(self, name, content) -> Path:
        path = self.folder / name
        path.write_bytes(content)
        return path

    async def join(self, name) -> PlayerAudio:
        audio = PlayerAudio(NetworkClient(), Player(), self.folder / f"cache {name}")
        self.players.append(audio)
        self.assertIsNone(await audio.network.connect(self.url, name))
        return audio

    async def until(self, condition):
        for _ in range(500):
            if condition():
                return
            await asyncio.sleep(0.01)
        self.fail("it never happened")

    async def read(self):
        return self.status

    def heard(self, audio, kind="music"):
        return audio.player.streams.get(kind, (None, None, None))[2]

    async def start(self):
        self.dm.share_music(self.song, self.read)
        self.status.update(playing=True, position=3.0)
        await self.until(lambda: (self.heard(self.sam) or {}).get("playing"))

    async def test_music_and_every_control(self):
        await self.start()
        paths, track, now = self.sam.player.streams["music"]
        self.assertEqual((paths, track["title"], track["regions"]), ([b"music" * 90000], "Battle", PARTS))
        self.assertAlmostEqual(now["pos"], 3.0, delta=0.5)
        self.assertIn("Playing Battle", self.sam.line)
        await self.until(lambda: "Sam (ready)" in self.dm.line)
        self.status["paused"] = True
        await self.until(lambda: self.heard(self.sam)["paused"])
        self.status.update(paused=False, regionIndex=1, position=20.0)
        await self.until(lambda: self.heard(self.sam)["region"] == 1 and not self.heard(self.sam)["paused"])
        self.dm.volume = 0.3
        self.status.update(rate=1.5, pitch=2.0, manualLoop={"start": 12.0, "end": 28.0})
        await self.until(lambda: self.heard(self.sam)["loop"] == [12.0, 28.0])
        self.assertEqual([self.heard(self.sam)[k] for k in ("volume", "rate", "pitch")], [0.3, 1.5, 2.0])
        self.status["playing"] = False
        await self.until(lambda: not self.heard(self.sam)["playing"])

    async def test_nothing_is_said_while_it_just_plays_on(self):
        await self.start()
        sent = []
        real = self.dm_net.send
        self.dm_net.send = lambda msg: (sent.append(msg), real(msg))[1]
        began = asyncio.get_running_loop().time()
        for _ in range(30):
            self.status["position"] = 3.0 + asyncio.get_running_loop().time() - began
            await asyncio.sleep(0.02)
        self.assertEqual(sent, [])

    async def test_someone_joining_late_hears_it_from_where_its_got_to(self):
        await self.start()
        self.status["position"] = 25.0
        self.status["regionIndex"] = 1
        await self.until(lambda: self.heard(self.sam)["region"] == 1)
        kim = await self.join("Kim")
        await self.until(lambda: self.heard(kim))
        self.assertEqual(self.heard(kim)["region"], 1)
        self.assertAlmostEqual(self.heard(kim)["pos"], 25.0, delta=1)

    async def test_sounds_voices_and_ambience(self):
        await self.until(lambda: (self.sam.folder / f"{hashlib.sha256(b'creak' * 1000).hexdigest()}.wav").is_file())
        self.dm.sound("sfx", self.sfx)  # (sent ahead, so it's there already)
        await self.until(lambda: ("sfx", b"creak" * 1000) in self.sam.player.sounds)
        self.dm.sound("voice", self.file("line.mp3", b"hello there"))
        await self.until(lambda: ("voice", b"hello there") in self.sam.player.sounds)
        self.dm.sound("voice", None)
        await self.until(lambda: self.sam.player.sounds[-1] == ("voice", None))
        self.dm.ambience(self.file("rain.ogg", b"drip"), 0.5)
        await self.until(lambda: self.heard(self.sam, "ambience"))
        self.assertEqual((self.sam.player.streams["ambience"][0], self.heard(self.sam, "ambience")["volume"]),
                         ([b"drip"], 0.5))
        self.dm.ambience(None, 0)
        await self.until(lambda: self.heard(self.sam, "ambience") is None)

    async def test_turning_it_off_and_leaving(self):
        await self.start()
        self.sam.turn(False)
        await self.until(lambda: self.heard(self.sam) is None)
        await self.until(lambda: "Sam (turned off)" in self.dm.line)
        self.sam.turn(True)
        await self.until(lambda: self.heard(self.sam))
        await self.sam.network.disconnect()
        await self.until(lambda: self.heard(self.sam) is None)

    async def test_the_dm_leaving_stops_it_and_rejoining_starts_it_again(self):
        await self.start()
        await self.dm_net.disconnect()
        await self.until(lambda: self.heard(self.sam) is None)
        self.assertIsNone(await self.dm_net.connect(self.url, "Mara", dm=True))
        await self.until(lambda: self.heard(self.sam))

    async def test_only_the_dm_can_play_or_upload(self):
        kim = NetworkClient()
        self.assertIsNone(await kim.connect(self.url, "Kim"))
        await kim.send({"type": "audio", "to": ["Sam"], "kind": "sfx", "file": None})
        await asyncio.sleep(0.1)
        await kim.disconnect()
        self.assertEqual(self.sam.player.sounds, [])
        name = hashlib.sha256(b"x").hexdigest()

        def put(key, body=b"x", path=name):
            request = urllib.request.Request(f"http://127.0.0.1:{self.port}/audio/{path}", data=body, method="PUT",
                                             headers={"X-Upload-Key": key})
            try:
                return urllib.request.urlopen(request).status
            except urllib.error.HTTPError as exc:
                exc.close()
                return exc.code
        self.assertEqual(await asyncio.to_thread(put, "guess"), 403)
        self.assertEqual(await asyncio.to_thread(put, manager.upload_key, b"y"), 400)
        self.assertEqual(await asyncio.to_thread(put, manager.upload_key, b"x", "nonsense"), 400)
        self.assertEqual(await asyncio.to_thread(put, manager.upload_key), 200)

    async def test_the_files_go_when_everyone_has(self):
        await self.start()
        self.assertTrue(list(manager.files._folder.iterdir()))
        await self.sam.network.disconnect()
        await self.dm_net.disconnect()
        await self.until(lambda: manager.files._folder is None)

    async def test_an_old_server_is_explained(self):
        self.dm._key = None
        with mock.patch.object(table_audio.asyncio, "sleep", mock.AsyncMock()):
            with self.assertRaisesRegex(RuntimeError, "older version"):
                await self.dm._file(self.file("new.wav", b"new"))


if __name__ == "__main__":
    unittest.main()
