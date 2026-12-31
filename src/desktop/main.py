"""Desktop entry point — NiceGUI native window, or a browser build with --web."""
import os
import sys
from pathlib import Path

# Ensure src/ is on the import path when launched directly
sys.path.insert(0, str(Path(__file__).parent.parent))

# `--self-check`: report whether this build's game data (the JSON in actions/, forms/, shapeshifts/,
# translations.json, species/) loaded, and exit — 0 if it all did, 1 if not. Before NiceGUI, so it
# opens no window. See core/selfcheck.py.
if "--self-check" in sys.argv:
    from core.selfcheck import main as _self_check
    sys.exit(_self_check())

from nicegui import ui, app

# Serve shared assets (fonts, images, audio) — from src/assets, or a desktop build's bundle (core/paths.py)
from core.paths import ASSETS_DIR as _ASSETS_DIR  # noqa: E402
app.add_static_files("/assets", str(_ASSETS_DIR))
app.add_media_files("/audio",   str(_ASSETS_DIR / "audio"))

# Imported songs (see desktop/music_player.py) are referenced in place rather
# than copied into assets/, so they need their own token-gated route.
from desktop.music_player import register_song_file_route
register_song_file_route()

# The whole app is a single page (see app_shell.py), so this only ever fires
# once per real session — set up audio then.
from desktop.audio import setup_persistent_audio

# core.models.prompt_roll's dialog for a person's roll (core itself has no UI).
import desktop.roll_dialog  # noqa: F401
import desktop.table_audio  # noqa: F401  (what the DM plays, at a table)
app.on_connect(setup_persistent_audio)

# dm_display is a real, separate page (opened in its own browser window on a
# second monitor) — register its exact route before the SPA shell's catch-all
# so it isn't swallowed by "/{_:path}".
from desktop.pages import dm_display  # noqa: F401  /dm_display  (DM desktop only)

# app_shell registers "/" plus a catch-all that hosts every other in-app view
# (title, characters, character_detail, character_creator, tables) as
# ui.sub_pages() — navigating between them never reloads the page.
from desktop.pages import app_shell  # noqa: F401

_WEB_MODE = "--web" in sys.argv or os.environ.get("DND_WEB") == "1"

if __name__ in {"__main__", "__mp_main__"}:
    if _WEB_MODE:
        # Browser build — reachable over the network instead of a pywebview
        # window. Native-only features (tkinter file pickers for manuscript
        # import, character import, video load) won't work for a client
        # connecting from a different machine than the one running this.
        ui.run(
            title="Demons & Despair",
            native=False,
            dark=True,
            reload=False,
            favicon="🔴",
            host="0.0.0.0",
            port=int(os.environ.get("PORT", 8080)),
        )
    else:
        ui.run(
            title="Demons & Despair",
            native=True,
            window_size=(1280, 800),
            dark=True,
            reload=False,
            favicon="🔴",
            port=8080,
        )
