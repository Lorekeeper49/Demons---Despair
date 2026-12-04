"""Starts the mobile app. On a phone this is what the root main.py (the one Buildozer / kivy-ios run)
calls; on a PC, `py -3.11 src/mobile/main.py` opens it in a phone-sized window to try it out.

Where things are kept (core/paths.py): the game data (actions/, forms/, shapeshifts/, species/,
translations.json) is read from next to the code, which is how the app package ships it; the saved
characters and options go in the app's own private storage on a phone (DND_USER_DIR), and in the
project folder on a PC — the same characters.pkl the desktop app uses."""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

PHONE_WINDOW = (412, 860)  # how big the window is when trying it out on a PC


def _set_up_storage() -> None:
    if "DND_USER_DIR" in os.environ:
        return
    from kivy.utils import platform  # "android", "ios", "win", "linux", "macosx"

    if platform == "android":
        from android.storage import app_storage_path  # type: ignore[import-not-found]  # python-for-android
        os.environ["DND_USER_DIR"] = app_storage_path()
    elif platform == "ios":
        os.environ["DND_USER_DIR"] = str(Path.home() / "Documents")


def run() -> None:
    os.environ.setdefault("KIVY_NO_ARGS", "1")  # leave sys.argv alone
    _set_up_storage()
    src = str(Path(__file__).resolve().parent.parent)
    if src not in sys.path:
        sys.path.insert(0, src)
    if "DND_USER_DIR" not in os.environ:  # a PC: a phone-shaped window
        from kivy.config import Config
        Config.set("graphics", "width", str(PHONE_WINDOW[0]))
        Config.set("graphics", "height", str(PHONE_WINDOW[1]))

    from mobile.app import DemonsApp

    asyncio.run(DemonsApp().async_run(async_lib="asyncio"))


if __name__ == "__main__":
    run()
