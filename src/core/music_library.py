"""
Persisted list of previously-imported songs (their JSON file paths), so they
reappear in a picker without re-browsing. Songs are referenced in place --
nothing is copied into the project. See core.music_song for the song format.
"""
import json
from pathlib import Path
from core.paths import user_path

_LIBRARY_FILE = user_path("music_library.json")

_library: list[dict] = []  # [{"title": str, "json_path": str}, ...]


def _load() -> None:
    global _library
    try:
        with open(_LIBRARY_FILE, "r", encoding="utf-8") as f:
            _library = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        _library = []


def _save() -> None:
    with open(_LIBRARY_FILE, "w", encoding="utf-8") as f:
        json.dump(_library, f, indent=2)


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
