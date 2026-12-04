"""
Demon types: what kind of demon a Demon is (see core/species.py's "Demon" entry and BATTLE_RULES.md's
"Species" section). Demons are CPU-only, and each is exactly one demon type, which gives it its only
two attack forms:

- a **light** attack, which uses one attack: by default ×1 damage, ×1 support, ranged (range 10);
- a **strong** attack, which uses two: by default ×2.5 damage, ×0.5 support, melee (range 1).

Any of those can differ per type. One JSON file per type in the project's demons/ folder:

    {"name": "Imp", "description": "...",
     "light":  {"name": "Ember Flick", "description": "...", "range": 6},
     "strong": {"name": "Pitchfork Lunge", "description": "...", "damage_multiplier": 2.0}}

`light`/`strong` take the AttackForm fields (core/attack_forms.py); anything left out gets the
default above, and both are always `can_equip ["Demon"]`. A demon stores only its type's *name*
(`DemonCharacter.demon_type`), like a Skinwalker's shapeshifts, so editing a type's file changes
every demon of that type. The forms aren't in ATTACK_FORM_POOL: no one learns them.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from core.attack_forms import AttackForm
from core.paths import data_path

DEMON_SPECIES = "Demon"

# What a light/strong attack is unless its type says otherwise.
LIGHT_DEFAULTS = {"cost": 1, "damage_multiplier": 1.0, "heal_multiplier": 1.0, "range": 10}
STRONG_DEFAULTS = {"cost": 2, "damage_multiplier": 2.5, "heal_multiplier": 0.5, "range": 1}

# The type a Demon is given when none is named (it has to be one of them).
DEFAULT_DEMON_TYPE = "Lesser Demon"

_FORM_FIELDS = {"name", "description", "range", "bonus", "damage_multiplier", "heal_multiplier", "cost",
                "element", "melee_damage_multiplier"}


@dataclass(frozen=True)
class DemonType:
    name: str
    description: str
    light: AttackForm
    strong: AttackForm

    @property
    def forms(self) -> list[AttackForm]:
        return [self.light, self.strong]


def _form(data, defaults: dict, type_name: str, which: str) -> AttackForm:
    if not isinstance(data, dict):
        raise ValueError(f"{which!r} must be an object")
    unknown = set(data) - _FORM_FIELDS
    if unknown:
        raise ValueError(f"{which!r} has unknown field(s): {', '.join(sorted(unknown))}")
    fields = {**defaults, "name": f"{type_name} {which.title()} Attack", "description": "", **data}
    return AttackForm(**fields, can_equip=[DEMON_SPECIES])


def demon_type_from_dict(data: dict) -> DemonType:
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    unknown = set(data) - {"name", "description", "light", "strong"}
    if unknown:
        raise ValueError(f"unknown field(s): {', '.join(sorted(unknown))}")
    name = str(data.get("name") or "").strip()
    if not name:
        raise ValueError("a demon type needs a name")
    if "light" not in data or "strong" not in data:
        raise ValueError("a demon type needs both a 'light' and a 'strong' attack")
    light = _form(data["light"], LIGHT_DEFAULTS, name, "light")
    strong = _form(data["strong"], STRONG_DEFAULTS, name, "strong")
    if light.name == strong.name:
        raise ValueError("its light and strong attacks need different names")
    return DemonType(name, str(data.get("description", "")), light, strong)


_DEMONS_DIR = data_path("demons")


def load_demon_types(directory: Path = _DEMONS_DIR) -> dict[str, DemonType]:
    """Every demon type in `directory` (one per *.json file), by name. A bad file (not valid JSON,
    missing or unknown fields, a cost below 1, a type or attack name used twice) raises a ValueError
    that names the file."""
    directory = Path(directory)
    types: dict[str, DemonType] = {}
    form_names: dict[str, str] = {}
    for path in sorted(directory.glob("*.json")):
        try:
            demon_type = demon_type_from_dict(json.loads(path.read_text(encoding="utf-8")))
            if demon_type.name.lower() in {t.lower() for t in types}:
                raise ValueError(f"there is already a demon type called {demon_type.name!r}")
            for form in demon_type.forms:
                if form.name in form_names:
                    raise ValueError(f"the attack name {form.name!r} is already {form_names[form.name]}'s")
        except (ValueError, TypeError) as exc:  # json.JSONDecodeError is a ValueError
            raise ValueError(f"{path.name}: {exc}") from exc
        types[demon_type.name] = demon_type
        for form in demon_type.forms:
            form_names[form.name] = demon_type.name
    return types


DEMON_TYPES: dict[str, DemonType] = load_demon_types()


def find_demon_type(name: str | None) -> DemonType | None:
    """The demon type called `name` (any case), or None."""
    if not name:
        return None
    wanted = name.strip().lower()
    return next((t for t in DEMON_TYPES.values() if t.name.lower() == wanted), None)
