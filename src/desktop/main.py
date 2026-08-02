"""Desktop entry point — NiceGUI native window."""
import sys
from pathlib import Path

# Ensure src/ is on the import path when launched directly
sys.path.insert(0, str(Path(__file__).parent.parent))

from nicegui import ui, app

# Serve shared assets (fonts, images, audio)
_ASSETS_DIR = Path(__file__).parent.parent / "assets"
app.add_static_files("/assets", str(_ASSETS_DIR))
app.add_media_files("/audio",   str(_ASSETS_DIR / "audio"))

# Register all pages (decorators fire on import)
from desktop.pages import title              # noqa: F401  /
from desktop.pages import characters         # noqa: F401  /characters
from desktop.pages import character_detail   # noqa: F401  /character_detail
from desktop.pages import character_creator  # noqa: F401  /character_creator
from desktop.pages import tables             # noqa: F401  /tables
from desktop.pages import dm_display         # noqa: F401  /dm_display  (DM desktop only)

if __name__ in {"__main__", "__mp_main__"}:
    ui.run(
        title="Demons & Despair",
        native=True,
        window_size=(1280, 800),
        dark=True,
        reload=False,
        favicon="🔴",
        port=8080,
    )
