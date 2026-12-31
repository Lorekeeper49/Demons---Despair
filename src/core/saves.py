"""The save files: everything the app keeps for the person using it, in paths.SAVES_DIR (saves/).

characters.pkl     the roster (core/store.py)
options.pkl        the options (core/i18n.py)
music_library.pkl  the songs imported so far (core/music_library.py)
party.json         the party's d20 bonus (core/party.py)

They used to be loose in USER_DIR, the options and music library as .json. save_file moves each one the
first time it's asked for. A file already in saves/ always wins, and an old one that can't be moved is
left where it is.
"""
import json
import pickle
import shutil
from pathlib import Path

from core.paths import SAVES_DIR, user_path


def save_file(name: str) -> Path:
    """Where the save file `name` is, having brought over the one an older version left, if any."""
    path = SAVES_DIR / name
    if path.exists():
        return path
    same, as_json = user_path(name), user_path(name).with_suffix(".json")
    if same.is_file():
        # Not caught: starting without the roster that's there, then saving over it, would be worse.
        SAVES_DIR.mkdir(parents=True, exist_ok=True)
        shutil.move(same, path)
    elif as_json.is_file():
        try:
            write_pickle(path, json.loads(as_json.read_text(encoding="utf-8")))
            as_json.unlink()
        except (OSError, ValueError):
            pass  # unreadable, or can't be written or removed
    return path


def write_pickle(path: Path, data) -> None:
    content = pickle.dumps(data, protocol=pickle.HIGHEST_PROTOCOL)  # first: if it fails, the file's untouched
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def read_pickle(path: Path):
    with open(path, "rb") as f:
        return pickle.load(f)
