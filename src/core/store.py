import pickle
import shutil
import time
from core.paths import user_path

_SAVE_FILE = user_path("characters.pkl")

characters: list = []

# Told after every save, which is after every change to a character (core/table_party.py).
save_watchers: list = []

# Whether this run has read the save file yet (which one, in case it's pointed elsewhere), and what went
# wrong if it couldn't. See ensure_loaded.
_state: dict = {"loaded_from": None, "error": None}


def save_characters() -> None:
    if _state["error"] is not None:
        # The save couldn't be read, so `characters` doesn't hold what's in it: keep that file before
        # writing over it.
        try:
            shutil.copy2(_SAVE_FILE, f"{_SAVE_FILE}.unreadable-{time.strftime('%Y%m%d-%H%M%S')}")
        except FileNotFoundError:
            pass
        _state["error"] = None
    with open(_SAVE_FILE, "wb") as f:
        pickle.dump(characters, f, protocol=pickle.HIGHEST_PROTOCOL)
    for watcher in save_watchers:
        watcher()


def load_characters() -> str | None:
    """Load characters from disk in-place. Returns an error string or None.

    This replaces every character object, so anything still holding one (a battle in progress, an open
    sheet) would go on changing a character that's no longer the one being saved. Screens should call
    ensure_loaded instead."""
    _state["loaded_from"], _state["error"] = _SAVE_FILE, None
    try:
        with open(_SAVE_FILE, "rb") as f:
            loaded = pickle.load(f)
        characters.clear()
        characters.extend(loaded)
        return None
    except FileNotFoundError:
        return None
    except Exception as exc:
        _state["error"] = str(exc) or type(exc).__name__
        return _state["error"]


def ensure_loaded() -> str | None:
    """Load the roster if this run hasn't yet. After that the characters in memory are the real ones
    (every change to them saves), so they're left alone. Returns the load's error, if it had one."""
    if _state["loaded_from"] != _SAVE_FILE:
        return load_characters()
    return _state["error"]


def delete_character(character) -> None:
    """Take this exact character (not one with the same name) out of the roster and save. There's no
    undo: export it first to keep a copy. Raises ValueError if it isn't in the roster."""
    for index, existing in enumerate(characters):
        if existing is character:
            del characters[index]
            save_characters()
            return
    raise ValueError("that character isn't in the roster")
