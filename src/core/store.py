import pickle
from core.paths import user_path

_SAVE_FILE = user_path("characters.pkl")

characters: list = []


def save_characters() -> None:
    with open(_SAVE_FILE, "wb") as f:
        pickle.dump(characters, f, protocol=pickle.HIGHEST_PROTOCOL)


def load_characters() -> str | None:
    """Load characters from disk in-place. Returns an error string or None."""
    try:
        with open(_SAVE_FILE, "rb") as f:
            loaded = pickle.load(f)
        characters.clear()
        characters.extend(loaded)
        return None
    except FileNotFoundError:
        return None
    except Exception as exc:
        return str(exc)
