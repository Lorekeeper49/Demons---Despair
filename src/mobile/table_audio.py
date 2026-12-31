"""What the DM plays, on the phone (core/table_audio.py tells `PhonePlayer` what to play and where it's got to).

On Android that's its own MediaPlayer (through pyjnius, which only exists in the Android build): it streams from
the file, takes wav, mp3, ogg and opus by what's in them, and can change speed and pitch. Elsewhere it's Kivy's,
with no speed or pitch. A loop over a whole file is Android's own; one with loop points jumps back when it gets
to the end, which can be heard as a tiny gap."""
from __future__ import annotations

import logging
import time
from pathlib import Path

from kivy.clock import Clock
from kivy.utils import platform

from core.table_audio import apart

_log = logging.getLogger(__name__)
_TICK = 0.03


class AndroidTrack:
    """One audio file in Android's MediaPlayer."""

    def __init__(self, path: Path, *, stream: bool) -> None:
        from jnius import autoclass  # type: ignore[import-not-found]
        self._media = autoclass("android.media.MediaPlayer")()
        try:
            self._media.setDataSource(str(path))
            self._media.prepare()
        except Exception:
            self._media.release()
            raise
        self._speed = (1.0, 1.0)

    def play(self, pos: float) -> None:
        self._media.seekTo(int(pos * 1000))
        self._media.start()

    def pause(self) -> None:
        if self._media.isPlaying():
            self._media.pause()

    @property
    def playing(self) -> bool:
        return bool(self._media.isPlaying())

    @property
    def pos(self) -> float:
        return self._media.getCurrentPosition() / 1000

    @property
    def length(self) -> float:
        return self._media.getDuration() / 1000

    def loop(self, on: bool) -> None:
        self._media.setLooping(on)

    def volume(self, volume: float) -> None:
        self._media.setVolume(min(volume, 1.0), min(volume, 1.0))  # (it can't go over what's recorded)

    def speed(self, rate: float, pitch: float) -> None:
        """Only while it's playing: setting a speed starts a MediaPlayer that isn't."""
        if (rate, pitch) == self._speed:
            return
        self._speed = (rate, pitch)
        try:
            params = self._media.getPlaybackParams()
            params.setSpeed(rate)
            params.setPitch(pitch)
            self._media.setPlaybackParams(params)
        except Exception as exc:  # more than this phone can do: play it as it is
            _log.warning("couldn't set the speed and pitch: %s", exc)

    def release(self) -> None:
        self._media.release()


class KivyTrack:
    """One audio file in Kivy's SDL player, for trying the app on a PC. It can't say where it is, so it's timed."""

    def __init__(self, path: Path, *, stream: bool) -> None:
        from kivy.core.audio.audio_sdl2 import MusicSDL2, SoundSDL2
        self._sound = (MusicSDL2 if stream else SoundSDL2)(source=str(path))
        self._seeks = stream  # (SDL's one-shot sounds can't)
        self._from, self._since = 0.0, None
        self.length = self._sound.length if self._sound.length > 0 else float("inf")

    def play(self, pos: float) -> None:
        self._sound.stop()
        self._sound.play()
        if self._seeks and pos > 0:
            self._sound.seek(pos)
        self._from, self._since = pos, time.monotonic()

    def pause(self) -> None:
        self._from, self._since = self.pos, None
        self._sound.stop()

    @property
    def playing(self) -> bool:
        return self._since is not None and (self._sound.loop or self.pos < self.length)

    @property
    def pos(self) -> float:
        pos = self._from + (time.monotonic() - self._since if self._since is not None else 0)
        return pos % self.length if self._sound.loop else pos

    def loop(self, on: bool) -> None:
        self._sound.loop = on

    def volume(self, volume: float) -> None:
        self._sound.volume = min(volume, 1.0)

    def speed(self, rate: float, pitch: float) -> None:
        pass

    def release(self) -> None:
        self._sound.stop()
        self._sound.unload()


def open_track(path: Path, *, stream: bool = False):
    return (AndroidTrack if platform == "android" else KivyTrack)(path, stream=stream)


class _Stream:
    """Music or ambience: a track's parts in turn, going round the loops."""

    def __init__(self, open_file, stream: bool) -> None:
        self._open, self._stream = open_file, stream
        self.files: list[Path] = []
        self.regions: list = []
        self.play: dict | None = None    # as last told, its region kept up to date
        self.track = None                # the open file...
        self._file: int | None = None    # ...and which it is

    def _bounds(self) -> tuple[int, float, float, bool]:
        file, start, end, loops = self.regions[self.play["region"]]
        if self.play["loop"]:
            (start, end), loops = self.play["loop"], True
        return file, start, end if end is not None else self.track.length, loops

    def follow(self, files: list[Path], regions: list, play: dict | None) -> None:
        if (files, regions) != (self.files, self.regions):
            self.close()
            self.files, self.regions = files, regions
        if play is None or not play["playing"] or play["paused"]:
            if self.track:
                self.track.pause()
            self.play = None
            return
        last = {**self.play, "pos": self.track.pos} if self.play and self.track and self.track.playing else None
        self.play = play
        same = last and not apart(self.regions, {**last, **{k: play[k] for k in ("volume", "rate", "pitch")}}, play)
        if same:
            self._sound_as_told()
        else:
            self._start(play["pos"])

    def _start(self, pos: float) -> None:
        file = self.regions[self.play["region"]][0]
        if file != self._file:
            if self.track:
                self.track.release()
                self.track = self._file = None
            self.track = self._open(self.files[file], stream=self._stream)
            self._file = file
        self._loop_natively()
        self.track.volume(self.play["volume"])
        self.track.play(pos)
        self._sound_as_told()

    def _loop_natively(self) -> bool:
        """A loop that's the whole file is the phone's own to go round, without a gap."""
        _file, start, end, loops = self._bounds()
        whole = loops and start < 0.02 and end > self.track.length - 0.05
        self.track.loop(whole)
        return whole

    def _sound_as_told(self) -> None:
        self.track.volume(self.play["volume"])
        self.track.speed(self.play["rate"], self.play["pitch"])

    def tick(self) -> None:
        if not self.play or not self.track:
            return
        _file, start, end, loops = self._bounds()
        if self.track.playing and self.track.pos < end - _TICK / 2:
            return
        if loops:
            if not (self._loop_natively() and self.track.playing):
                self.track.play(start)
            return
        after = self.play["region"] + 1
        if after >= len(self.regions):
            self.track.pause()
            self.play = None
            return
        self.play = {**self.play, "region": after}
        file, start, _end, _loops = self.regions[after]
        if file == self._file and abs(start - end) < 0.05 and self.track.playing:
            self._loop_natively()  # it simply runs on into the next part
        else:
            self._start(start)

    def close(self) -> None:
        if self.track:
            self.track.release()
        self.track = self._file = self.play = None


class PhonePlayer:
    def __init__(self, open_file=open_track) -> None:
        self._open = open_file
        self.streams = {"music": _Stream(open_file, True), "ambience": _Stream(open_file, False)}
        self.sounds: dict = {}
        self._ticking = None

    async def follow(self, kind: str, paths: list[Path], track: dict | None, now) -> None:
        stream = self.streams[kind]
        play = now()
        if play is None:
            stream.close()
        else:
            stream.follow(paths, track["regions"], play)
        self._keep_ticking()

    async def sound(self, kind: str, path: Path | None, volume: float) -> None:
        if kind in self.sounds:
            self.sounds.pop(kind).release()
        if path is not None:
            track = self._open(path)
            track.volume(volume)
            track.play(0)
            self.sounds[kind] = track
        self._keep_ticking()

    def hush(self) -> None:
        """The app's going to the background, where nothing here runs to keep it in step."""
        for stream in self.streams.values():
            stream.close()
        for kind in list(self.sounds):
            self.sounds.pop(kind).release()

    def _keep_ticking(self) -> None:
        if self._ticking is None:
            self._ticking = Clock.schedule_interval(self.tick, _TICK)

    def tick(self, *_):
        for stream in self.streams.values():
            try:
                stream.tick()
            except Exception:
                _log.exception("the DM's audio stopped here")
                stream.close()
        for kind, track in list(self.sounds.items()):
            if not track.playing:
                self.sounds.pop(kind).release()
        if not self.sounds and not any(s.play for s in self.streams.values()):
            self._ticking = None
            return False  # (tells Kivy's clock to stop)
