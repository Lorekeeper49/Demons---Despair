"""
Desktop audio — four singleton HTML5 channels controlled via JavaScript.

Channels
--------
bg-music  : looping background music  (change_music / start_music) -- no longer used by the
            title screen, which plays a song through desktop/music_player.py (see start_title_theme)
ambience  : looping ambient track     (change_ambience / start_ambience)
sfx       : one-shot sound effect     (play_sfx)
voice     : one-shot voice line       (play_voice, optional subtitle sync)

All loop points are in seconds as floats.
Add all four elements to a page with setup_audio_elements().
"""
from __future__ import annotations

import asyncio
import logging
from urllib.parse import quote

from nicegui import ui, Client

from core.audio import resolve_audio, resolve_subtitle, load_subtitles
from core.paths import ASSETS_DIR
from core.i18n import options
from core.music_song import Song, load_song as parse_song
from desktop import music_player
import desktop.state as state

_log = logging.getLogger(__name__)

# The title theme is a song in the song format (core/music_song.py, "how the music works.txt"): a
# JSON next to its audio file in its own folder. Its `title` and `credits` are shown on the title screen.
TITLE_THEME_JSON = ASSETS_DIR / "audio" / "music" / "title_theme" / "title_theme.json"


def title_theme() -> Song | None:
    """The title theme song, or None (with a logged warning) if its JSON or audio is missing or
    invalid -- the title screen then just has no music rather than failing."""
    try:
        return parse_song(TITLE_THEME_JSON)
    except (OSError, ValueError) as exc:
        _log.warning("title theme unavailable: %s", exc)
        return None


def may_play_title_theme() -> bool:
    """Not over what the DM is playing, on a player's page opened (or reloaded) at a table."""
    from desktop.network import network
    return not network.at_table or network.is_dm


def title_theme_credit() -> str:
    """"<title> -- <credits>" for the title theme, or "" if it's unavailable."""
    song = title_theme()
    if song is None:
        return ""
    return f"{song.title} \u2014 {song.credits}" if song.credits else song.title


async def start_title_theme(client: Client) -> None:
    """Load the title theme into the song player and start it, at the saved music volume. Never
    raises: the session just has no title music if it can't (or the page goes away mid-load)."""
    song = title_theme()
    if song is None or client.id in music_player.loaded_songs or not may_play_title_theme():
        return
    try:
        await music_player.load_song(client, song)
        await music_player.set_volume(client, options.get("music_volume", 0.5) * 100)
        await music_player.play_segment(client, 0)
    except music_player.SongLoadSuperseded:
        pass  # the DM loaded another song before the title theme had finished loading
    except Exception as exc:  # TimeoutError, a client that disconnected, ...
        _log.warning("couldn't start the title theme: %s", exc)


# ── URL helpers ───────────────────────────────────────────────────────────────

def _audio_url(src: str, audio_type: str) -> str:
    try:
        path = resolve_audio(src, audio_type)
        name = path.name
    except FileNotFoundError:
        name = f"{src}.mp3"
    # Quoted: a "#" or "%" would break the address, and a quote mark ("Queen's call") the JavaScript it goes in.
    return f"/audio/{audio_type}/{quote(name, safe='')}"

def music_url(src: str)    -> str: return _audio_url(src, "music")
def ambience_url(src: str) -> str: return _audio_url(src, "ambience")
def sfx_url(src: str)      -> str: return _audio_url(src, "sounds")
def voice_url(src: str)    -> str: return _audio_url(src, "voicelines")


# ── Page setup ────────────────────────────────────────────────────────────────

def _audio_elements_html() -> str:
    m = state.current_music
    a = state.current_ambience
    return (
        f'<audio id="bg-music" src="{music_url(m.src) if m.src else ""}"'
        f' preload="auto"  style="display:none"></audio>'
        f'<audio id="ambience"  src="{ambience_url(a.src) if a.src else ""}"'
        f' preload="none" style="display:none"></audio>'
        f'<audio id="voice"     src=""'
        f' preload="none" style="display:none"></audio>'
        f'<audio id="sfx"       src=""'
        f' preload="none" style="display:none"></audio>'
    )


def setup_audio_elements() -> None:
    """
    Inject all four audio channel elements into the current page.
    Call once near the top of each page handler that needs audio.
    """
    ui.add_body_html(_audio_elements_html())


# The pages with audio in them, oldest first, and who to tell of a new one (desktop/table_audio.py).
_clients: list[Client] = []
on_new_page = lambda: None  # noqa: E731


def newest_client() -> Client | None:
    """The page sounds from the DM's app are played in: the last one opened that's still there."""
    _clients[:] = [c for c in _clients if c.has_socket_connection]
    return _clients[-1] if _clients else None


_background_tasks: set[asyncio.Task] = set()  # strong references, so a running task isn't garbage-collected


async def setup_persistent_audio(client: Client) -> None:
    """
    Register with app.on_connect(). The app is a single-page app (see
    desktop/pages/app_shell.py) — ui.navigate.to() between views never
    reloads the page, so this only ever runs once per real session and the
    <audio> elements it creates live for the lifetime of that session.

    Awaits the injection directly via run_javascript rather than relying on
    ui.add_body_html()'s fire-and-forget scheduling, so the elements are
    guaranteed to exist before start_music()/start_ambience() try to play
    them.
    """
    await client.run_javascript(
        f'document.querySelector("#app").insertAdjacentHTML("beforebegin", {_audio_elements_html()!r});'
    )
    if not (client.page and client.page.path == "/dm_display"):  # (the players' screen isn't the app)
        _clients.append(client)
        on_new_page()
    # Loading the (long) title theme takes a moment; don't hold the rest of the page up for it.
    _title_theme_task = asyncio.create_task(start_title_theme(client))
    _background_tasks.add(_title_theme_task)
    _title_theme_task.add_done_callback(_background_tasks.discard)
    await start_ambience(client)


# ── Internal: generic looping JS ─────────────────────────────────────────────

def _loop_js(elem_id: str, loop_start: float, loop_end: float, volume: float, src_url: str = "") -> str:
    """
    (Re-)attach a custom loop handler on the named element.
    Optionally swap the src first. Loop points in seconds.

    Also sets the native `loop` attribute as a fallback so a track played
    without precisely-tuned loop points (e.g. from the DM operator screen)
    still restarts seamlessly once it reaches its actual end, before the
    custom loop_start/loop_end are ever reached.
    """
    load_block = f"a.src = '{src_url}'; a.load();" if src_url else ""
    return f"""
    (function() {{
        var a = document.getElementById('{elem_id}');
        if (!a) return;
        a.volume = {volume:.3f};
        a.loop = true;
        {load_block}
        if (a._loopHandler) a.removeEventListener('timeupdate', a._loopHandler);
        a._loopHandler = function() {{
            if (a.currentTime >= {loop_end:.3f}) a.currentTime = {loop_start:.3f};
        }};
        a.addEventListener('timeupdate', a._loopHandler);
        if (a.paused) a.play().catch(function(){{}});
    }})();
    """


def _play_js(elem_id: str) -> str:
    """
    Play the named element. If the browser blocks autoplay (e.g. the very
    first page of a fresh pywebview session, before any user gesture), retry
    on the next click/tap/keypress anywhere in the page instead of staying
    silent forever.
    """
    return f"""
    (function() {{
        var a = document.getElementById('{elem_id}');
        if (!a) return;
        function attemptPlay() {{
            var p = a.play();
            if (p && p.catch) {{
                p.catch(function() {{
                    document.addEventListener('pointerdown', attemptPlay, {{once: true}});
                    document.addEventListener('keydown', attemptPlay, {{once: true}});
                }});
            }}
        }}
        attemptPlay();
    }})();
    """


def _set_volume_js(elem_id: str, volume: float) -> str:
    return (
        f"(function(){{"
        f"var a=document.getElementById('{elem_id}');"
        f"if(a) a.volume={volume:.3f};"
        f"}})();"
    )


def _stop_js(elem_id: str) -> str:
    return (
        f"(function(){{"
        f"var a=document.getElementById('{elem_id}');"
        f"if(a){{a.pause();a.currentTime=0;}}"
        f"}})();"
    )


# ── Music ─────────────────────────────────────────────────────────────────────

async def start_music(client: Client) -> None:
    """Start the current music track (call after page load)."""
    m = state.current_music
    vol = options.get("music_volume", 0.5)
    await client.run_javascript(
        _play_js("bg-music")
        + _loop_js("bg-music", m.loop_start, m.loop_end, vol)
    )


async def change_music(
    client: Client,
    src: str,
    loop_start: float,
    loop_end: float,
    title: str = "",
) -> None:
    """Swap the background music track at runtime."""
    state.current_music.src = src
    state.current_music.loop_start = loop_start
    state.current_music.loop_end = loop_end
    if title:
        state.current_music.title = title
    vol = options.get("music_volume", 0.5)
    await client.run_javascript(
        _loop_js("bg-music", loop_start, loop_end, vol, src_url=music_url(src))
    )


async def stop_music(client: Client) -> None:
    await client.run_javascript(_stop_js("bg-music"))


async def set_music_volume(client: Client, volume: float) -> None:
    """Music volume, 0..1 (the Options slider): sets the saved option and the song player's gain."""
    options["music_volume"] = volume
    await client.run_javascript(_set_volume_js("bg-music", volume))
    await music_player.set_volume(client, volume * 100)


# ── Ambience ──────────────────────────────────────────────────────────────────

async def start_ambience(client: Client) -> None:
    """Start the current ambience track."""
    a = state.current_ambience
    if not a.src:
        return
    vol = options.get("ambience_volume", 0.5)
    await client.run_javascript(
        _play_js("ambience")
        + _loop_js("ambience", a.loop_start, a.loop_end, vol)
    )


async def change_ambience(
    client: Client,
    src: str,
    loop_start: float,
    loop_end: float,
    title: str = "",
) -> None:
    """Swap the ambience track at runtime."""
    state.current_ambience.src = src
    state.current_ambience.loop_start = loop_start
    state.current_ambience.loop_end = loop_end
    if title:
        state.current_ambience.title = title
    vol = options.get("ambience_volume", 0.5)
    await client.run_javascript(
        _loop_js("ambience", loop_start, loop_end, vol, src_url=ambience_url(src))
    )


async def play_ambience_url(client: Client, url: str) -> None:
    """Loop an ambience from an address, whole (one the DM's app sent: desktop/table_audio.py)."""
    vol = options.get("ambience_volume", 0.5)
    await client.run_javascript(_loop_js("ambience", 0.0, 99999.0, vol, src_url=url))


async def stop_ambience(client: Client) -> None:
    await client.run_javascript(_stop_js("ambience"))


async def set_ambience_volume(client: Client, volume: float) -> None:
    options["ambience_volume"] = volume
    await client.run_javascript(_set_volume_js("ambience", volume))


# ── SFX ───────────────────────────────────────────────────────────────────────

async def play_sfx(client: Client, src: str) -> None:
    """Play a one-shot sound effect. Interrupts any currently playing SFX."""
    await play_once_url(client, "sfx", sfx_url(src))


async def play_once_url(client: Client, kind: str, url: str | None) -> None:
    """Play a sound ("sfx" or "voice") from an address once, or stop that kind (None)."""
    if url is None:
        await client.run_javascript(_stop_js(kind))
        return
    vol = options.get("sound_effects_volume" if kind == "sfx" else "voice_volume", 0.5)
    await client.run_javascript(f"""
    (function() {{
        var a = document.getElementById('{kind}');
        if (!a) return;
        a.src = '{url}';
        a.volume = {vol:.3f};
        a.load();
        a.play().catch(function(){{}});
    }})();
    """)


# ── Voice ─────────────────────────────────────────────────────────────────────

_voice_timer: ui.timer | None = None


async def play_voice(
    client: Client,
    src: str,
    subtitle_el: ui.element | None = None,
) -> None:
    """
    Play a one-shot voice line (non-looping). Interrupts any current voice.

    If subtitle_el is provided it must be a NiceGUI container element. The
    function builds a name / divider / text structure inside it and updates
    the text every 50 ms while the audio plays:

        Speaker Name
        ────────────
        What's said

    Subtitle file is auto-detected by filename (.srt preferred, .json fallback).
    Times are in seconds (floats) in both formats.
    """
    global _voice_timer

    await stop_voice(client)

    await play_once_url(client, "voice", voice_url(src))

    if subtitle_el is None:
        return

    sub_path = resolve_subtitle(src, "voicelines")
    subtitles = load_subtitles(sub_path) if sub_path else []

    # Build the fixed structure once; update text values each tick.
    subtitle_el.clear()
    subtitle_el.set_visibility(False)
    with subtitle_el:
        name_label = ui.label("").style(
            "color: white; font-weight: bold; font-size: 14px; font-family: 'Cinzel', serif;"
        )
        ui.separator().style("border-color: rgba(255,255,255,0.6); margin: 4px 0;")
        text_label = ui.label("").style("color: #dddddd; font-size: 13px;")

    async def _tick() -> None:
        global _voice_timer
        try:
            result = await client.run_javascript(
                "(function(){"
                " var a=document.getElementById('voice');"
                " return [a.currentTime, !a.paused];"
                "})()"
            )
            pos_s, playing = result
        except Exception:
            return

        if not playing:
            subtitle_el.set_visibility(False)
            if _voice_timer is not None:
                _voice_timer.cancel()
                _voice_timer = None
            return

        current = next(
            (s for s in subtitles if s["start"] <= pos_s <= s["end"]),
            None,
        )
        if current:
            name_label.text = current["label"]
            text_label.text = current["text"]
            subtitle_el.set_visibility(True)
        else:
            subtitle_el.set_visibility(False)

    _voice_timer = ui.timer(0.05, _tick)


async def stop_voice(client: Client) -> None:
    """Stop voice playback and cancel any subtitle timer."""
    global _voice_timer
    if _voice_timer is not None:
        _voice_timer.cancel()
        _voice_timer = None
    await client.run_javascript(_stop_js("voice"))


async def set_voice_volume(client: Client, volume: float) -> None:
    options["voice_volume"] = volume
    await client.run_javascript(_set_volume_js("voice", volume))
