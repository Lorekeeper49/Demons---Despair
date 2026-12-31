"""Where the app's files are, the same way in every build.

DATA_DIR — the read-only game data shipped with the app: actions/, demons/, forms/, shapeshifts/, species/
           and translations.json (DATA_FOLDERS / DATA_FILES). From source it's the project root; in
           a PyInstaller build it's the bundle (sys._MEIPASS), where the --add-data lines put them;
           in an Android/iOS build it's the packaged app folder (the project root, minus what
           buildozer.spec leaves out), which is the same as running from source.
ASSETS_DIR — src/assets (fonts, images, audio, video): from source and in a phone build that's where it
           is; a desktop build has it in the bundle as assets/ (the first --add-data line).
USER_DIR — where the app writes: the save files in SAVES_DIR (its saves/ folder, see core/saves.py), and
           screenshots/ and audio_cache/. From source it's the project root (as it always has been); in a desktop build it's the folder the
           executable is in; the mobile app points it at the phone's private app storage by setting
           DND_USER_DIR before anything in core is imported (see src/mobile/main.py).

DND_DATA_DIR / DND_USER_DIR in the environment override either one.
"""
import os
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# Everything a build has to ship besides the code — build distributions.bat, release.yml and
# buildozer.spec all have to include these (tests/test_packaging.py checks that they do).
DATA_FOLDERS = ("actions", "demons", "forms", "shapeshifts", "species")
DATA_FILES = ("translations.json",)


def _frozen_bundle() -> Path | None:
    """The PyInstaller bundle folder, when running from a desktop build."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return None


def _data_dir() -> Path:
    if os.environ.get("DND_DATA_DIR"):
        return Path(os.environ["DND_DATA_DIR"])
    return _frozen_bundle() or _PROJECT_ROOT


def _user_dir() -> Path:
    if os.environ.get("DND_USER_DIR"):
        path = Path(os.environ["DND_USER_DIR"])
        path.mkdir(parents=True, exist_ok=True)
        return path
    if _frozen_bundle() is not None:
        return Path(sys.executable).resolve().parent
    return _PROJECT_ROOT


def _assets_dir() -> Path:
    bundle = _frozen_bundle()
    return bundle / "assets" if bundle is not None else _PROJECT_ROOT / "src" / "assets"


DATA_DIR = _data_dir()
ASSETS_DIR = _assets_dir()
USER_DIR = _user_dir()
SAVES_DIR = USER_DIR / "saves"


def data_path(*parts: str) -> Path:
    return DATA_DIR.joinpath(*parts)


def user_path(*parts: str) -> Path:
    return USER_DIR.joinpath(*parts)
