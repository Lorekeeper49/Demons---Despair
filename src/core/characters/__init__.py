"""The character classes, one module each, and the pool of them. See DemonCharacter's docstring."""
from core.characters.battle_copy import battle_copy
from core.characters.cpu_ally import CPUAlly
from core.characters.cpu_enemy import CPUEnemy
from core.characters.demon_ally import DemonAlly
from core.characters.demon_character import DemonCharacter
from core.characters.demon_enemy import DemonEnemy


# Every kind of character by class name — the pool character_from_dict() and the character
# creator pick from.
CHARACTER_TYPES: dict[str, type[DemonCharacter]] = {
    cls.__name__: cls for cls in (DemonCharacter, DemonAlly, DemonEnemy, CPUEnemy, CPUAlly)
}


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
