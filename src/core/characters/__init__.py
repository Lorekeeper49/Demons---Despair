"""The character classes, one module each, and the pool of them. See DemonCharacter's docstring."""
import json
from contextlib import contextmanager
from pathlib import Path

from core.characters.battle_copy import battle_copy
from core.characters.cpu_ally import CPUAlly
from core.characters.cpu_enemy import CPUEnemy
from core.characters.demon_ally import DemonAlly
from core.characters.demon_character import _REGISTER, DemonCharacter
from core.characters.demon_enemy import DemonEnemy


# Every kind of character by class name — the pool character_from_dict() and the character
# creator pick from.
CHARACTER_TYPES: dict[str, type[DemonCharacter]] = {
    cls.__name__: cls for cls in (DemonCharacter, DemonAlly, DemonEnemy, CPUEnemy, CPUAlly)
}


@contextmanager
def unregistered():
    """Characters made inside this block aren't added to the roster or saved (like a battle_copy):
    for battles loaded from a file (core.battle_files), which must never touch characters.pkl."""
    token = _REGISTER.set(False)
    try:
        yield
    finally:
        _REGISTER.reset(token)


def character_from_dict(data: dict) -> DemonCharacter:
    """Build (and register + save, like any new character) the character that to_dict()
    described. Data with no "type" is a plain DemonCharacter — or a CPUEnemy if it has a
    `CPU_diff`, which is how an older DemonEnemy export looks. An older export may also give
    max health as "max_health" with current HP as "health"."""
    data = dict(data)
    type_name = data.pop("type", None) or ("CPUEnemy" if "CPU_diff" in data else "DemonCharacter")
    if type_name not in CHARACTER_TYPES:
        raise ValueError(f"unknown character type: {type_name!r}")
    if not str(data.get("species") or "").strip():
        raise ValueError("a primary species is required")
    if "max_health" in data:
        data["current_health"] = data.get("health")
        data["health"] = data.pop("max_health")
    return CHARACTER_TYPES[type_name](**data)


def export_character(character: DemonCharacter, path) -> Path:
    """Write `character` as JSON (its to_dict(): what the Characters screen's Import reads back)."""
    path = Path(path)
    path.write_text(json.dumps(character.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def export_roster(roster, folder) -> list[Path]:
    """Write every character in `roster` into `folder`, one <file_id>.json each (a number added
    when two would get the same name). Returns the files written."""
    folder = Path(folder)
    written, used = [], set()
    for character in roster:
        stem = character.file_id or "character"
        name, n = f"{stem}.json", 2
        while name.lower() in used:
            name, n = f"{stem}_{n}.json", n + 1
        used.add(name.lower())
        written.append(export_character(character, folder / name))
    return written


def add_forms_from_files(character: DemonCharacter, paths) -> tuple[list[str], list[str]]:
    """add_actions_from_files, for attack forms (DemonCharacter.add_custom_form)."""
    return _add_from_files(character.add_custom_form, paths)


def add_actions_from_files(character: DemonCharacter, paths) -> tuple[list[str], list[str]]:
    """Copy every Action in these JSON files (each one Action's fields, or a list of them) onto
    `character` with add_custom_action: (names added, one message per problem). A bad Action is
    skipped; the rest are still added."""
    return _add_from_files(character.add_custom_action, paths)


def _add_from_files(add, paths) -> tuple[list[str], list[str]]:
    added, problems = [], []
    for path in paths or ():
        name = Path(path).name
        try:
            loaded = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            problems.append(f"{name}: {exc}")
            continue
        for entry in loaded if isinstance(loaded, list) else [loaded]:
            try:
                added.append(add(entry).name)
            except (ValueError, TypeError) as exc:
                problems.append(f"{name}: {exc}")
    return added, problems

