"""The desktop's part in sharing what the DM plays (core/table_audio.py): `dm` tells the players' apps what's
playing here, and `heard` plays, in this one, what the DM's app says. The DM Operator's panels call `dm`."""
from __future__ import annotations

from pathlib import Path

from nicegui import Client

from core.audio import list_audio_files, resolve_audio
from core.i18n import options
from core.music_song import Song, SongSegment
from core.table_audio import DMAudio, PlayerAudio
from desktop import audio, music_player
from desktop.network import network


def _sounds() -> list[Path]:
    return [resolve_audio(name, folder) for folder in ("sounds", "voicelines", "ambience")
            for name in list_audio_files(folder)]


dm = DMAudio(network, _sounds)


def share_music(client: Client) -> None:
    """Players hear what `client`'s music player has loaded, from now on."""
    song = music_player.loaded_songs.get(client.id)
    if song is None:
        return

    async def read() -> dict | None:
        if not client.has_socket_connection:
            return None
        try:
            return await music_player.peek_status(client)
        except Exception:  # the page is going away
            return None
    dm.share_music(song, read)


class _Player:
    """Plays in the app's own page (the newest one, if several browsers are open)."""

    def __init__(self) -> None:
        self._playing: tuple[str, dict] | None = None  # the page and track of the music that's loaded
        self._ambience: tuple | None = None

    async def follow(self, kind: str, paths: list[Path], track: dict | None, now) -> None:
        client = audio.newest_client()
        if client is None:
            return
        if kind == "ambience":
            play = now()
            on = play is not None and play["playing"]
            wanted = (client.id, paths[0]) if on else None
            if wanted != self._ambience:
                self._ambience = wanted
                if on:
                    await audio.play_ambience_url(client, music_player.file_url(paths[0]))
                else:
                    await audio.stop_ambience(client)
            return
        if now() is None:
            if self._playing:
                self._playing = None
                await music_player.stop_now(client)
            return
        if self._playing != (client.id, track):
            segments = [SongSegment(i, path, file["loop"]) for i, (path, file) in enumerate(zip(paths, track["files"]))]
            self._playing = None
            song = Song(track["title"], "", Path(), Path(), segments, track["loop_starts"], track["loop_ends"])
            try:
                await music_player.load_song(client, song)
            except Exception as exc:
                if isinstance(exc, music_player.SongLoadSuperseded) or not client.has_socket_connection:
                    return  # the page was reloaded meanwhile: the new one starts it again
                raise
            self._playing = (client.id, track)
        play = now()  # (loading took a while)
        if play is None:
            await music_player.stop_now(client)
        else:
            volume = options.get("music_volume", 0.5) * play["volume"]
            await music_player.follow(client, {**play, "volume": volume})

    async def sound(self, kind: str, path: Path | None, volume: float) -> None:
        client = audio.newest_client()
        if client is not None:
            await audio.play_once_url(client, kind, music_player.file_url(path) if path else None)


heard = PlayerAudio(network, _Player())
audio.on_new_page = heard.replay
