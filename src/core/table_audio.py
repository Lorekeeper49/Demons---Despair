"""What the DM plays (music, ambience, sound effects, voice lines), heard on every player's device. No UI.

The files go through the table's server: the DM's app uploads each once (`PUT /audio/<sha256>`, server/files.py),
players' apps download and keep them (USER_DIR/audio_cache). What to do with them comes over the table's
connection as `audio` messages, from the DM's app (`DMAudio`) to the players' (`PlayerAudio`):

  kind "music" / "ambience"  {"track": {...} | None, "play": {...}}: what's on and where it's got to. A player's app
                             plays on by itself from there (`advance`); the DM's says so again only when that
                             would go wrong (a pause, a jump, a new loop), and every RESYNC seconds.
  kind "sfx" / "voice"       {"file": {...} | None, "volume": 0..}: once, now (None stops it).
  kind "files"               {"files": [...]}: sounds worth having ready, so they play at once.

`play` is {"region", "pos" (seconds into that region's file), "playing", "paused", "loop" ([start, end] set by
hand, or None), "volume" (1 = as recorded), "rate", "pitch"}; a track's "regions" are [file, start, end, loops]
(end None: to the file's end), as desktop/music_player.py's engine cuts a song.

What makes the sound is the app's own: PlayerAudio is given a player with
    async follow(kind, paths, track, now)   now() is `play` as of this moment, or None to stop
    async sound(kind, path | None, volume)
(desktop/table_audio.py, mobile/table_audio.py)."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Awaitable, Callable

from core.i18n import options, save_options
from core.music_song import SUPPORTED_EXTENSIONS, Song
from core.network import NetworkClient, tls_context
from core.paths import user_path

_log = logging.getLogger(__name__)

STREAMS = ("music", "ambience")      # play on until stopped
SOUNDS = ("sfx", "voice")            # play once
MAX_FILE = 100 * 2 ** 20             # bytes (server/files.py refuses more)
RESYNC = 15                          # seconds
DRIFT = 0.3                          # seconds a player may be out before the DM's app says so
TICK = 0.25                          # seconds between looks at the DM's player
STALE = 20                           # a sound that took longer than this to arrive isn't played any more
CACHE_BYTES = 400 * 2 ** 20
_READY_FILE, _READY_TOTAL = 10 * 2 ** 20, 60 * 2 ** 20  # sounds sent ahead: the biggest one, and all of them
_CHUNK = 256 * 1024
_ID = re.compile(r"[0-9a-f]{64}")


# ── Where a stream has got to ─────────────────────────────────────────────────

def advance(regions: list, play: dict, elapsed: float) -> dict:
    """`play` after `elapsed` more seconds of nobody touching anything: loops go round, anything else runs on
    into the next region, and the last one's end is the end."""
    if not play["playing"] or play["paused"]:
        return play
    index, pos, left = play["region"], play["pos"], elapsed * play["rate"]
    while True:
        _file, start, end, loops = regions[index]
        if play["loop"]:
            (start, end), loops = play["loop"], True
        if end is None:
            return {**play, "region": index, "pos": pos + left}
        if pos + left < end:
            return {**play, "region": index, "pos": pos + left}
        if loops:
            return {**play, "region": index, "pos": start + (pos + left - start) % (end - start)}
        left -= end - pos
        index += 1
        if index >= len(regions):
            return {**play, "region": index - 1, "pos": end, "playing": False}
        pos = regions[index][1]


def apart(regions: list, a: dict, b: dict) -> bool:
    """Whether two states of one track would sound different."""
    if any(a[k] != b[k] for k in ("playing", "paused", "loop", "volume", "rate", "pitch")):
        return True
    if not a["playing"]:
        return False
    if a["region"] != b["region"]:
        return True
    gap = abs(a["pos"] - b["pos"])
    _file, start, end, loops = regions[a["region"]]
    if a["loop"]:
        (start, end), loops = a["loop"], True
    if loops and end is not None:
        gap = min(gap, abs(end - start - gap))  # either side of the loop's wrap is close together
    return gap > DRIFT


def _number(value, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("not a number")
    return min(max(float(value), low), high)


def _span(start, end) -> list[float]:
    start, end = _number(start, 0, 1e6), _number(end, 0, 1e6)
    if end - start < 0.01:
        raise ValueError("a loop with no length")
    return [start, end]


def check_file(data) -> dict:
    """A file as a message names it, checked (its id becomes a file name here). Raises ValueError etc."""
    if not _ID.fullmatch(data["id"]) or data["ext"] not in SUPPORTED_EXTENSIONS or not 0 < data["size"] <= MAX_FILE:
        raise ValueError("not a sound file")
    return {"id": data["id"], "ext": data["ext"], "size": int(data["size"]), "loop": bool(data.get("loop"))}


def check_track(data) -> dict:
    files = [check_file(f) for f in data["files"][:200]]
    regions = []
    for file, start, end, loops in data["regions"][:500]:
        files[file]  # (there is one)
        regions.append([int(file), *([_number(start, 0, 1e6), None] if end is None else _span(start, end)), bool(loops)])
    if not files or not regions:
        raise ValueError("an empty track")
    starts, ends = data.get("loop_starts") or [], data.get("loop_ends") or []
    return {"title": str(data.get("title") or "")[:200], "files": files, "regions": regions,
            "loop_starts": [_number(x, 0, 1e6) for x in starts], "loop_ends": [_number(x, 0, 1e6) for x in ends]}


def check_play(data, regions: list) -> dict:
    region = data["region"]
    if not isinstance(region, int) or not 0 <= region < len(regions):
        raise ValueError("no such part")
    return {"region": region, "pos": _number(data["pos"], 0, 1e6), "playing": bool(data["playing"]),
            "paused": bool(data["paused"]), "loop": _span(*data["loop"]) if data.get("loop") else None,
            "volume": _number(data["volume"], 0, 10), "rate": _number(data["rate"], 0.01, 4),
            "pitch": _number(data["pitch"], 0.25, 4)}


# ── Files, to and from the server ─────────────────────────────────────────────

def file_url(table_url: str, file_id: str) -> str:
    """Where the server at `table_url` (ws(s)://…/ws) keeps a file."""
    return f"http{table_url.removeprefix('ws').removesuffix('/ws')}/audio/{file_id}"


def _request(url: str, method: str = "GET", *, data=None, headers: dict | None = None):
    request = urllib.request.Request(url, data=data, method=method,
                                     headers={"User-Agent": "DemonsAndDespair", **(headers or {})})
    return urllib.request.urlopen(request, timeout=60, context=tls_context(url))


def describe(path: Path) -> dict:
    """{"id", "ext", "size"} of a file here. Reads all of it."""
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(_CHUNK):
            digest.update(chunk)
    return {"id": digest.hexdigest(), "ext": path.suffix.lower().lstrip("."), "size": path.stat().st_size}


class _Counted:
    """A file being uploaded, saying how much of it has gone."""
    def __init__(self, f, on_bytes: Callable[[int], None]) -> None:
        self._file, self._on_bytes = f, on_bytes

    def read(self, size: int = -1) -> bytes:
        chunk = self._file.read(size)
        self._on_bytes(len(chunk))
        return chunk


def upload(url: str, path: Path, size: int, key: str, on_bytes: Callable[[int], None]) -> None:
    """Put a file on the server, unless it has it. Raises RuntimeError with a sentence saying why not."""
    try:
        try:
            _request(url, "HEAD").close()
            on_bytes(size)
            return
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code != 404:
                raise
        with open(path, "rb") as f:
            _request(url, "PUT", data=_Counted(f, on_bytes),
                     headers={"X-Upload-Key": key, "Content-Length": str(size),
                              "Content-Type": "application/octet-stream"}).close()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"the server wouldn't take {path.name} ({exc.code})") from exc
    except OSError as exc:
        raise RuntimeError(f"couldn't send {path.name}: {getattr(exc, 'reason', None) or exc}") from exc


def download(url: str, file: dict, target: Path, on_bytes: Callable[[int], None]) -> None:
    """Fetch a file, keeping it only if it's all there and is what was asked for."""
    part = target.with_suffix(".part")
    digest, got = hashlib.sha256(), 0
    try:
        with _request(url) as response, open(part, "wb") as f:
            while chunk := response.read(_CHUNK):
                got += len(chunk)
                if got > file["size"]:
                    break
                digest.update(chunk)
                f.write(chunk)
                on_bytes(len(chunk))
        if got != file["size"] or digest.hexdigest() != file["id"]:
            raise OSError("it didn't arrive whole")
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)


# ── The DM's side ─────────────────────────────────────────────────────────────

class DMAudio:
    """Tells the players' apps what this one is playing, while it's the DM's at a table."""

    def __init__(self, network: NetworkClient, ready_sounds: Callable[[], list[Path]] = list) -> None:
        self.network = network
        self.volume = 1.0                     # the Music panel's slider
        self.problem = ""                     # why players can't hear it, if they can't
        self.players: dict[str, str] = {}     # what each player's app last said about itself
        self._ready_sounds = ready_sounds
        self._key: str | None = None          # the server's leave to upload, given to the DM on joining
        self._described: dict[tuple, dict] = {}
        self._uploads: dict[tuple[str, Path], asyncio.Task] = {}
        self._sending: dict[Path, list[int]] = {}       # [bytes gone, bytes in all] of what's on its way
        self._music: tuple[Song, Callable[[], Awaitable[dict | None]]] | None = None
        self._ambience: tuple[Path, float] | None = None
        self._sent: dict[str, tuple[dict, float]] = {}  # stream -> (message, when)
        self._told: set[str] = set()          # the players who've had everything so far
        self._ready: list[dict] = []
        self._tasks: set[asyncio.Task] = set()
        self._loop: asyncio.Task | None = None
        network.handlers["upload_key"] = self._on_key
        network.handlers["audio_state"] = self._on_state
        network.watchers.append(self._connections)

    @property
    def active(self) -> bool:
        return self.network.connected and self.network.is_dm

    # What the DM's app calls ─────────────────────────────────────────────────

    def prepare(self, song: Song) -> None:
        """A song was picked: start sending its files, so players have them by the time it plays."""
        if self.active:
            self._spawn(self._files(song))

    def share_music(self, song: Song, read: Callable[[], Awaitable[dict | None]]) -> None:
        """Players hear `song` from now on; `read()` is the music engine's status (or None if it's gone)."""
        if self._music is None or self._music[0] is not song:
            self._music = (song, read)
            self._sent.pop("music", None)
        self._music = (song, read)
        self._wake()

    def ambience(self, path: Path | None, volume: float) -> None:
        self._ambience = (path, volume) if path else None
        self._sent.pop("ambience", None)
        if self.active:
            self._spawn(self._send_ambience())

    def ambience_volume(self, volume: float) -> None:
        if self._ambience and "ambience" in self._sent:
            message, when = self._sent["ambience"]
            self._ambience = (self._ambience[0], volume)
            message["play"]["volume"] = volume
            self._spawn(self._send(message))

    def sound(self, kind: str, path: Path | None, volume: float = 1.0) -> None:
        if self.active:
            self._spawn(self._send_sound(kind, path, volume))

    @property
    def line(self) -> str:
        """For the Music panel: how it's going, or "" when not at a table."""
        if not self.active:
            return ""
        if self.problem:
            return f"Players can't hear this: {self.problem}."
        if self._sending:
            gone, size = (sum(x) for x in zip(*self._sending.values()))
            return f"Sending to the table: {gone / 1e6:.1f} / {size / 1e6:.1f} MB"
        if not self.network.available_clients:
            return "No players here to hear it yet."
        return "Players: " + ", ".join(f"{name} ({self.players.get(name, 'no answer: is their app up to date?')})"
                                       for name in self.network.available_clients)

    # Inside ──────────────────────────────────────────────────────────────────

    def _spawn(self, work) -> asyncio.Task:
        task = asyncio.ensure_future(self._quietly(work))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _quietly(self, work) -> None:
        try:
            await work
        except RuntimeError as exc:
            self.problem = str(exc)
        except Exception:
            _log.exception("sharing the DM's audio failed")

    def _wake(self) -> None:
        if self.active and (self._loop is None or self._loop.done()):
            self._loop = self._spawn(self._run())

    def _on_key(self, msg: dict) -> None:
        self._key, self.problem = str(msg.get("key")), ""
        self._spawn(self._send_ready())
        if self._ambience:
            self._spawn(self._send_ambience())
        self._wake()

    def _on_state(self, msg: dict) -> None:
        self.players[str(msg.get("from"))] = str(msg.get("state"))[:80]

    def _connections(self) -> None:
        here = set(self.network.available_clients)
        if not self.active:
            self._key, self._told = None, set()
            self._sent.clear()
            self._uploads.clear()
            self.players.clear()
            return
        self.players = {name: state for name, state in self.players.items() if name in here}
        new = here - self._told
        self._told = here
        if new:
            self._spawn(self._catch_up(sorted(new)))
        self._wake()

    async def _catch_up(self, players: list[str]) -> None:
        for kind, (message, when) in list(self._sent.items()):
            play = message["play"]
            if kind == "music":
                play = advance(message["track"]["regions"], play, time.monotonic() - when)
            await self._send({**message, "play": play}, players)
        if self._ready:
            await self._send({"kind": "files", "files": self._ready}, players)

    async def _send(self, message: dict, to: list[str] | None = None) -> None:
        to = to or list(self.network.available_clients)
        if to and self.active:
            await self.network.send({"type": "audio", "to": to, **message})

    async def _file(self, path: Path) -> dict:
        """The file as messages name it, once the server has it."""
        stat = path.stat()
        about = (path, stat.st_mtime_ns, stat.st_size)
        if stat.st_size > MAX_FILE:
            raise RuntimeError(f"{path.name} is {stat.st_size / 2 ** 20:.0f} MB, and {MAX_FILE // 2 ** 20} is the "
                               f"most that can be sent (an mp3, ogg or opus of it is much smaller)")
        if about not in self._described:
            self._described[about] = await asyncio.to_thread(describe, path)
        file = self._described[about]
        for _ in range(50):  # the key comes just after joining
            if self._key or not self.active:
                break
            await asyncio.sleep(0.1)
        if not self.active:
            raise asyncio.CancelledError
        if not self._key:
            raise RuntimeError("the table's server is an older version, so it needs redeploying")
        job = (self._key, path)
        if job not in self._uploads:
            self._uploads[job] = asyncio.ensure_future(self._upload(path, file, self._key))
        try:
            await asyncio.shield(self._uploads[job])
        except RuntimeError:
            self._uploads.pop(job, None)  # so it can be tried again
            raise
        return file

    async def _upload(self, path: Path, file: dict, key: str) -> None:
        progress = self._sending[path] = [0, file["size"]]

        def on_bytes(count: int) -> None:
            progress[0] += count
        try:
            await asyncio.to_thread(upload, file_url(self.network.url, file["id"]), path, file["size"], key, on_bytes)
        finally:
            self._sending.pop(path, None)

    async def _files(self, song: Song) -> list[dict]:
        return [{**await self._file(segment.path), "loop": segment.is_loop} for segment in song.segments]

    async def _send_ready(self) -> None:
        """Every sound effect, voice line and ambience in the folders, sent ahead (within reason)."""
        self._ready, total = [], 0
        for path in self._ready_sounds():
            size = path.stat().st_size
            if size > _READY_FILE or total + size > _READY_TOTAL:
                continue
            total += size
            self._ready.append(await self._file(path))
        if self._ready:
            await self._send({"kind": "files", "files": self._ready})

    async def _send_ambience(self) -> None:
        wanted = self._ambience
        message = {"kind": "ambience", "track": None, "play": None}
        if wanted:
            path, volume = wanted
            file = await self._file(path)
            message["track"] = {"title": path.stem, "files": [{**file, "loop": True}], "regions": [[0, 0.0, None, True]]}
            message["play"] = {"region": 0, "pos": 0.0, "playing": True, "paused": False, "loop": None,
                               "volume": volume, "rate": 1.0, "pitch": 1.0}
        if self._ambience is not wanted:
            return  # changed while it was uploading
        if wanted:
            self._sent["ambience"] = (message, time.monotonic())
        await self._send(message)

    async def _send_sound(self, kind: str, path: Path | None, volume: float) -> None:
        await self._send({"kind": kind, "file": await self._file(path) if path else None, "volume": volume})

    async def _run(self) -> None:
        while self.active and self._music:
            try:
                await self._music_step()
            except RuntimeError as exc:
                self.problem = str(exc)
                await asyncio.sleep(5)
            await asyncio.sleep(TICK)

    async def _music_step(self) -> None:
        song, read = self._music
        files = await self._files(song)
        self.problem = ""
        status = await read()
        now = time.monotonic()
        if self._music is None or self._music[0] is not song or (status and status.get("starting")):
            return  # another song meanwhile, or the next part is only scheduled so far
        last, when = self._sent.get("music", (None, 0.0))
        if not status or not status.get("ready"):  # its page is gone, or another song's loading
            if last and last["play"]["playing"]:
                stopped = {**last, "play": {**last["play"], "playing": False}}
                self._sent["music"] = (stopped, now)
                await self._send(stopped)
            return
        loop = status.get("manualLoop")
        track = {"title": song.title, "files": files, "regions": status["regions"],
                 "loop_starts": song.loop_starts, "loop_ends": song.loop_ends}
        play = {"region": status["regionIndex"], "pos": max(0.0, status.get("position") or 0.0),
                "playing": bool(status["playing"]), "paused": bool(status["paused"]),
                "loop": [loop["start"], loop["end"]] if loop and loop["end"] - loop["start"] >= 0.01 else None,
                "volume": self.volume, "rate": status["rate"], "pitch": status["pitch"]}
        if last and last["track"] == track and now - when < RESYNC:
            if not apart(track["regions"], play, advance(track["regions"], last["play"], now - when)):
                return
        elif last and last["track"] == track and not play["playing"] and not last["play"]["playing"]:
            return  # nothing to keep in step
        message = {"kind": "music", "track": track, "play": play}
        self._sent["music"] = (message, now)
        await self._send(message)


# ── A player's side ───────────────────────────────────────────────────────────

class PlayerAudio:
    """Plays what the DM's app says, while this one is a player's at a table and they haven't turned it off."""

    def __init__(self, network: NetworkClient, player, folder: Path | None = None) -> None:
        self.network, self.player = network, player
        self.folder = folder or user_path("audio_cache")
        self.watchers: list[Callable[[], None]] = []  # told when `line` changes
        self._latest: dict[str, tuple[dict, float]] = {}
        self._working: dict[str, asyncio.Task] = {}
        self._again: set[str] = set()
        self._fetching: dict[str, asyncio.Task] = {}
        self._progress: dict[str, list[int]] = {}
        self._sounds = dict.fromkeys(SOUNDS, 0)
        self._tasks: set[asyncio.Task] = set()
        self._state = ""
        self._told: tuple | None = None
        network.handlers["audio"] = self._on_audio
        network.watchers.append(self._connections)

    @property
    def on(self) -> bool:
        return bool(options.get("table_audio", True))

    def turn(self, on: bool) -> None:
        options["table_audio"] = on
        save_options()
        for kind in SOUNDS:
            self._sounds[kind] += 1
        if not on:
            self._spawn(self._silence())
        self.replay()

    def replay(self) -> None:
        """Take up what's playing again (after the phone slept, or the page was reloaded)."""
        for kind in list(self._latest):
            self._work(kind)
        self._say("ready" if self.on else "turned off")

    @property
    def line(self) -> str:
        if not self.on:
            return "Off: nothing the DM plays is heard here."
        if self._state.startswith("couldn't"):
            return self._state[0].upper() + self._state[1:] + "."
        now = self._now("music")
        title = self._latest["music"][0]["track"]["title"] if now and now["playing"] else ""
        if self._progress:
            gone, size = (sum(x) for x in zip(*self._progress.values()))
            return f"Getting {title or 'sounds'} from the DM: {gone / 1e6:.1f} / {size / 1e6:.1f} MB"
        return f"Playing {title}{' (paused)' if now['paused'] else ''}." if title else "The DM isn't playing any music."

    # Inside ──────────────────────────────────────────────────────────────────

    def _spawn(self, work) -> asyncio.Task:
        task = asyncio.ensure_future(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def _changed(self) -> None:
        for watcher in list(self.watchers):
            try:
                watcher()
            except Exception:
                _log.exception("an audio watcher failed")

    def _say(self, state: str) -> None:
        """Tell the DM how it's going here."""
        self._state = state
        told = (self.network.dm, state)
        if self.network.connected and self.network.dm and not self.network.is_dm and told != self._told:
            self._told = told
            self._spawn(self.network.send({"type": "audio_state", "to": [self.network.dm], "state": state}))
        self._changed()

    def _connections(self) -> None:
        if not self.network.at_table or self.network.is_dm or (self.network.connected and not self.network.dm):
            self._told = None
            if self._latest:  # we've left, or the DM has
                self._latest.clear()
                self._spawn(self._silence())
        elif self.network.connected:
            self._say("ready" if self.on else "turned off")
        else:
            self._told = None
        self._changed()

    async def _silence(self) -> None:
        for kind in STREAMS:
            self._work(kind)
        for kind in SOUNDS:
            self._sounds[kind] += 1
            await self._play(self.player.sound(kind, None, 0))

    def _on_audio(self, msg: dict) -> None:
        if self.network.is_dm or not self.network.dm or msg.get("from") != self.network.dm:
            return
        kind = msg.get("kind")
        try:
            if kind in STREAMS:
                if msg.get("track") is None:
                    self._latest.pop(kind, None)
                else:
                    track = check_track(msg["track"])
                    play = check_play(msg["play"], track["regions"])
                    self._latest[kind] = ({"track": track, "play": play}, time.monotonic())
                self._work(kind)
            elif kind in SOUNDS:
                self._sounds[kind] += 1
                file = check_file(msg["file"]) if msg.get("file") else None
                if self.on:
                    self._spawn(self._sound(kind, file, _number(msg.get("volume", 1), 0, 10), self._sounds[kind]))
            elif kind == "files":
                self._spawn(self._get_ready([check_file(f) for f in msg["files"][:500]]))
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            _log.warning("the DM's app sent audio this one doesn't understand: %r", exc)
        self._changed()

    def _now(self, kind: str) -> dict | None:
        """Where a stream should be this moment, or None if nothing should be heard."""
        if kind not in self._latest or not self.on:
            return None
        message, when = self._latest[kind]
        return advance(message["track"]["regions"], message["play"], time.monotonic() - when)

    def _work(self, kind: str) -> None:
        """Bring a stream in line with the latest word on it. One at a time: a change meanwhile goes round again."""
        self._again.add(kind)
        if kind not in self._working or self._working[kind].done():
            self._working[kind] = self._spawn(self._follow(kind))

    async def _follow(self, kind: str) -> None:
        while kind in self._again:
            self._again.discard(kind)
            now = self._now(kind)
            track = self._latest[kind][0]["track"] if now else None
            paths: list[Path] = []
            if track:
                try:
                    for file in track["files"]:
                        paths.append(await self._fetch(file))
                except OSError as exc:
                    self._say(f"couldn't get the {kind}: {getattr(exc, 'reason', None) or exc}"[:80])
                    continue
                if kind not in self._latest or self._latest[kind][0]["track"] != track:
                    self._again.add(kind)  # something else is on by now
                    continue
                self._tidy()
            if await self._play(self.player.follow(kind, paths, track, lambda: self._now(kind))) and self.on:
                self._say("ready")

    async def _sound(self, kind: str, file: dict | None, volume: float, number: int) -> None:
        asked = time.monotonic()
        try:
            path = await self._fetch(file) if file else None
        except OSError as exc:
            self._say(f"couldn't get a sound: {getattr(exc, 'reason', None) or exc}"[:80])
            return
        if number == self._sounds[kind] and time.monotonic() - asked < STALE:
            await self._play(self.player.sound(kind, path, volume))

    async def _play(self, work) -> bool:
        try:
            await work
            return True
        except Exception as exc:
            _log.exception("couldn't play the DM's audio")
            self._say(f"couldn't play it: {exc}"[:80])
            return False

    async def _get_ready(self, files: list[dict]) -> None:
        for file in files:
            if not self.on or not self.network.connected:
                return
            try:
                await self._fetch(file)
            except OSError:
                pass  # it's fetched when it's played

    async def _fetch(self, file: dict) -> Path:
        path = self.folder / f"{file['id']}.{file['ext']}"
        if path.is_file():
            return path
        if file["id"] not in self._fetching:
            task = self._fetching[file["id"]] = self._spawn(self._download(file, path))
            task.add_done_callback(lambda t: (self._fetching.pop(file["id"], None), t.cancelled() or t.exception()))
        await asyncio.shield(self._fetching[file["id"]])
        return path

    async def _download(self, file: dict, path: Path) -> None:
        progress = self._progress[file["id"]] = [0, file["size"]]
        shown = 0.0

        def on_bytes(count: int) -> None:
            progress[0] += count
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            for tries_left in (2, 1, 0):
                progress[0] = 0
                work = asyncio.ensure_future(asyncio.to_thread(
                    download, file_url(self.network.url, file["id"]), file, path, on_bytes))
                while not work.done():
                    await asyncio.wait([work], timeout=0.5)
                    if progress[0] != shown:
                        shown = progress[0]
                        self._changed()
                if work.exception() is None:
                    return
                if not tries_left or not isinstance(work.exception(), OSError):
                    raise work.exception()
                await asyncio.sleep(1)
        finally:
            self._progress.pop(file["id"], None)
            self._changed()

    def _tidy(self) -> None:
        """Drop the oldest downloads once there are too many, never what's playing."""
        wanted = {f["id"] for message, _ in self._latest.values() for f in message["track"]["files"]}
        kept = sorted((p for p in self.folder.glob("*.*") if p.suffix != ".part"), key=lambda p: p.stat().st_mtime)
        total = sum(p.stat().st_size for p in kept)
        for path in kept:
            if total <= CACHE_BYTES:
                return
            if path.stem not in wanted:
                total -= path.stat().st_size
                try:
                    path.unlink()
                except OSError:
                    pass  # open in a player
