"""
Persisted list of previously-imported songs (their JSON file paths), so they
reappear in a picker without re-browsing. Songs are referenced in place --
nothing is copied into the project. See core.music_song for the song format.
"""
from pathlib import Path
from core.saves import read_pickle, save_file, write_pickle

_LIBRARY_FILE = save_file("music_library.pkl")

_library: list[dict] = []  # [{"title": str, "json_path": str}, ...]


def _load() -> None:
    global _library
    try:
        _library = list(read_pickle(_LIBRARY_FILE))
    except Exception:  # no file yet, or a broken one (which pickle can fail on in any way)
        _library = []


def _save() -> None:
    write_pickle(_LIBRARY_FILE, _library)


def list_songs() -> list[dict]:
    return list(_library)


def remember_song(json_path: str, title: str) -> None:
    json_path = str(Path(json_path))
    for entry in _library:
        if entry["json_path"] == json_path:
            entry["title"] = title
            _save()
            return
    _library.append({"title": title, "json_path": json_path})
    _save()


def forget_song(json_path: str) -> None:
    global _library
    json_path = str(Path(json_path))
    _library = [e for e in _library if e["json_path"] != json_path]
    _save()


_load()
