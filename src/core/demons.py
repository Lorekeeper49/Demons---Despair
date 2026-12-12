"""
Demon types: what kind of demon a Demon is (see core/species.py's "Demon" entry and BATTLE_RULES.md's
"Species" section). Demons are CPU-only, and each is exactly one demon type, which gives it its only
two attack forms:

- a **light** attack, which uses one attack: by default ×1 damage, ×1 support, ranged (range 10);
- a **strong** attack, which uses two: by default ×2.5 damage, ×0.5 support, melee (range 1).

Any of those can differ per type, and each type has its own body **size** ({"x": tiles across,
"y": tiles long, "z": meters tall}, or a plain number N for NxNxN; like a shapeshift's — see
BATTLE_RULES.md's "Bodies, height and flight"; left out, it's core.grid.CHARACTER_SIZE). One JSON
file per type in the project's demons/ folder:

    {"name": "Imp", "description": "...", "size": {"x": 1, "y": 1, "z": 1},
     "light":  {"name": "Ember Flick", "description": "...", "range": 6},
     "strong": {"name": "Pitchfork Lunge", "description": "...", "damage_multiplier": 2.0}}

`light`/`strong` take the AttackForm fields (core/attack_forms.py); anything left out gets the
default above, and both are always `can_equip ["Demon"]`.

A type's **Actions** are an optional "actions" list, and every demon of that type has exactly those
(nothing else: no demon learns Actions on its sheet). Each entry is one of:

- an Action's name, like "Hellfire Lash", or its file in the actions/ folder, like "hellfire_lash.json"
  (or "actions/hellfire_lash.json"): a shared Action, which has to be a Demon one (its can_equip
  names "Demon"), and several types can list the same one;
- an object: an Action written right there (core/actions.py's Action fields: name, description, cost,
  available_elements, ...), which only this type has. Its can_equip is ["Demon"] if left out, and its
  name can't be one in actions/ or another type's.

A type's **stats** are every demon of that type's, too: the six battle stats ("stats"), the six
ability scores ("ability_scores"), skill ranks ("skills"), "proficiency_bonus", "initiative_bonus",
"attack_limit", "known_elements", "element_affinities", "control_cost" and "puppet_difficulty" — a
character's, minus the exp: demons don't level up. Anything left out is STAT_DEFAULTS'.
demons/template/template.json is a type with every field written out, to copy.

A demon stores only its type's *name* (`DemonCharacter.demon_type`), like a Skinwalker's
shapeshifts, so editing a type's file changes every demon of that type. The forms aren't in
ATTACK_FORM_POOL: no one learns them.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from core.actions import ACTION_POOL, Action, check_action_details
from core.actions import _ACTIONS_DIR as ACTIONS_DIR
from core.attack_forms import AttackForm
from core.constants import ABILITY_SCORES, ALL_ELEMENTS, ALL_SKILLS, BATTLE_STATS, ELEMENT_AFFINITIES
from core.grid import CHARACTER_SIZE
from core.paths import data_path
from core.shapeshifts import checked_size
from core.species import DEFAULT_CONTROL_COST, DEFAULT_PUPPET_DIFFICULTY, KNOWABLE_ELEMENTS, find_species
from core.validation import check_skill_rank

DEMON_SPECIES = "Demon"

# What a light/strong attack is unless its type says otherwise.
LIGHT_DEFAULTS = {"cost": 1, "damage_multiplier": 1.0, "heal_multiplier": 1.0, "range": 10}
STRONG_DEFAULTS = {"cost": 2, "damage_multiplier": 2.5, "heal_multiplier": 0.5, "range": 1}

# The type a Demon is given when none is named (it has to be one of them).
DEFAULT_DEMON_TYPE = "Tiensie"

# A type's stats when its file leaves them out: the same as a new character's (the character
# creator's) — placeholders, like every number here.
STAT_DEFAULTS = {
    "stats": {"health": 20, "strength": 10, "defense": 0, "speed": 6.0, "technique": 10, "support": 10},
    "ability_scores": {score: 10 for score in ABILITY_SCORES},
    "skills": {},  # every skill rank 0
    "proficiency_bonus": 2,
    "initiative_bonus": 0,
    "attack_limit": 1,
    "known_elements": [],
    "element_affinities": {},
    "control_cost": DEFAULT_CONTROL_COST,
    "puppet_difficulty": DEFAULT_PUPPET_DIFFICULTY,
}

# The DemonCharacter fields a demon's type decides (DemonType.stats' keys), and their exp, which a
# demon never has (it stays 0).
STAT_FIELDS = ("max_health", "strength", "defense", "speed", "technique", "support", *ABILITY_SCORES,
               "proficencies", "proficency_bonus", "initiative_bonus", "attack_limit", "known_elements",
               "element_affinities", "control_cost", "puppet_difficulty")
EXP_FIELDS = tuple(f"{stat}_exp" for stat in (*BATTLE_STATS, *ABILITY_SCORES))

_FORM_FIELDS = {"name", "description", "range", "bonus", "damage_multiplier", "heal_multiplier", "cost",
                "element", "melee_damage_multiplier"}


@dataclass(frozen=True)
class DemonType:
    name: str
    description: str
    light: AttackForm
    strong: AttackForm
    size: dict = None  # {"x", "y", "z"}; demon_type_from_dict always fills it in
    actions: tuple = ()  # Action, ...: what every demon of this type has
    own_actions: frozenset = frozenset()  # the names of the ones written inside its file (only it has them)
    stats: dict = None  # DemonCharacter field -> value, for every one of STAT_FIELDS (always filled in)

    @property
    def forms(self) -> list[AttackForm]:
        return [self.light, self.strong]

    @property
    def dimensions(self) -> tuple[int, int, int]:
        """(x, y, z), as Battle.size_of wants it."""
        size = self.size or dict(zip("xyz", CHARACTER_SIZE))
        return size["x"], size["y"], size["z"]


def _form(data, defaults: dict, type_name: str, which: str) -> AttackForm:
    if not isinstance(data, dict):
        raise ValueError(f"{which!r} must be an object")
    unknown = set(data) - _FORM_FIELDS
    if unknown:
        raise ValueError(f"{which!r} has unknown field(s): {', '.join(sorted(unknown))}")
    fields = {**defaults, "name": f"{type_name} {which.title()} Attack", "description": "", **data}
    return AttackForm(**fields, can_equip=[DEMON_SPECIES])


def _names_demon(action: Action) -> bool:
    return any(str(s).strip().lower() == DEMON_SPECIES.lower() for s in action.can_equip)


def _pointed_action(entry: str) -> Action:
    """A shared Action, by name or by its file in actions/."""
    text = entry.strip()
    if text.lower().endswith(".json"):
        relative = Path(text.replace("\\", "/"))
        if relative.parts and relative.parts[0].lower() == "actions":
            relative = Path(*relative.parts[1:])
        path = ACTIONS_DIR / relative
        if relative.is_absolute() or ".." in relative.parts or path.parent != ACTIONS_DIR or not path.is_file():
            raise ValueError(f"there's no file {relative.as_posix()!r} in the actions/ folder")
        name = json.loads(path.read_text(encoding="utf-8")).get("name")
        action = ACTION_POOL.get(name)
        if action is None:
            raise ValueError(f"actions/{relative.as_posix()} isn't a valid Action")
    else:
        action = ACTION_POOL.get(text) or next((a for n, a in ACTION_POOL.items() if n.lower() == text.lower()), None)
        if action is None:
            raise ValueError(f"there's no Action called {text!r} in the actions/ folder")
    if not _names_demon(action):
        raise ValueError(f"{action.name!r} isn't a Demon Action (its can_equip doesn't name Demon)")
    return action


def _own_action(data: dict) -> Action:
    """An Action written inside the type's file."""
    action = Action(**{"can_equip": [DEMON_SPECIES], **data})
    # No test watches an Action written in a type's file (unlike actions/), so check it here: a bad
    # ailment entry would otherwise just never work in battle.
    check_action_details(action, f"{action.name!r}")
    if not _names_demon(action):
        raise ValueError(f"{action.name!r}: an Action written in a demon type has to be a Demon one")
    if action.name in ACTION_POOL:
        raise ValueError(f"there's already an Action called {action.name!r} in the actions/ folder; "
                         f"give this one another name, or list just its name to use that one")
    return action


def _actions(entries) -> tuple[tuple[Action, ...], frozenset]:
    if not isinstance(entries, list):
        raise ValueError("'actions' must be a list")
    actions, own = [], set()
    for number, entry in enumerate(entries, 1):
        try:
            if isinstance(entry, str):
                action = _pointed_action(entry)
            elif isinstance(entry, dict):
                action = _own_action(entry)
                own.add(action.name)
            else:
                raise ValueError("each one must be an Action's name, its file, or an Action written out")
        except (ValueError, TypeError) as exc:
            raise ValueError(f"action {number} in 'actions': {exc}") from exc
        if any(a.name == action.name for a in actions):
            raise ValueError(f"{action.name!r} is in its 'actions' twice")
        actions.append(action)
    return tuple(actions), frozenset(own)


def _whole(value, what: str, *, least: int | None = 0, fractions: bool = False):
    kinds = (int, float) if fractions else int
    if isinstance(value, bool) or not isinstance(value, kinds) or (least is not None and value < least):
        kind = "number" if fractions else "whole number"
        raise ValueError(f"{what} must be a {kind}{f' of at least {least}' if least is not None else ''}, not {value!r}")
    return value


def _table(data, what: str, keys, defaults: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError(f"{what!r} must be an object")
    unknown = set(data) - set(keys)
    if unknown:
        raise ValueError(f"{what!r} has unknown field(s): {', '.join(sorted(unknown))}")
    return {**defaults, **data}


def _stats(data: dict) -> dict:
    """The DemonCharacter fields (STAT_FIELDS) a type's file gives, checked; left out = STAT_DEFAULTS."""
    get = lambda key: data.get(key, STAT_DEFAULTS[key])
    battle = _table(get("stats"), "stats", BATTLE_STATS, STAT_DEFAULTS["stats"])
    scores = _table(get("ability_scores"), "ability_scores", ABILITY_SCORES, STAT_DEFAULTS["ability_scores"])
    skills = get("skills")
    if not isinstance(skills, dict):
        raise ValueError("'skills' must be an object")
    ranks = {skill: 0 for skill in ALL_SKILLS}
    for skill, rank in skills.items():
        skill = "Ethereal" if skill == "Arcana" else skill
        if skill not in ranks:
            raise ValueError(f"unknown skill: {skill!r}")
        ranks[skill] = check_skill_rank(rank, f"skill {skill!r}'s rank")

    elements = get("known_elements")
    if not isinstance(elements, list):
        raise ValueError("'known_elements' must be a list")
    elements = [e for e in dict.fromkeys(elements) if e != "BASIC"]
    unknown = [e for e in elements if e not in KNOWABLE_ELEMENTS]
    if unknown:
        raise ValueError(f"unknown element(s) in 'known_elements': {', '.join(map(str, unknown))}")
    cap = find_species(DEMON_SPECIES).max_elements
    if len(elements) > cap:
        raise ValueError(f"a {DEMON_SPECIES} can know at most {cap} element(s)")
    affinities = get("element_affinities")
    if not isinstance(affinities, dict):
        raise ValueError("'element_affinities' must be an object")
    for element, affinity in affinities.items():
        if element not in ALL_ELEMENTS or affinity not in ELEMENT_AFFINITIES:
            raise ValueError(f"bad element affinity: {element!r}: {affinity!r} "
                             f"(an affinity is one of {', '.join(ELEMENT_AFFINITIES)})")
    control_cost = get("control_cost")
    if control_cost is not None:
        _whole(control_cost, "control_cost")

    return {
        "max_health": _whole(battle["health"], "stats' health", least=1),
        **{stat: _whole(battle[stat], f"stats' {stat}", fractions=stat == "speed")
           for stat in BATTLE_STATS if stat != "health"},
        **{score: _whole(scores[score], f"ability_scores' {score}") for score in ABILITY_SCORES},
        "proficencies": ranks,
        "proficency_bonus": _whole(get("proficiency_bonus"), "proficiency_bonus", least=None),
        "initiative_bonus": _whole(get("initiative_bonus"), "initiative_bonus", least=None),
        "attack_limit": _whole(get("attack_limit"), "attack_limit", least=1),
        "known_elements": elements,
        "element_affinities": dict(affinities),
        "control_cost": control_cost,
        "puppet_difficulty": _whole(get("puppet_difficulty"), "puppet_difficulty", least=None, fractions=True),
    }


def demon_type_from_dict(data: dict) -> DemonType:
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    unknown = set(data) - {"name", "description", "size", "light", "strong", "actions", *STAT_DEFAULTS}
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
    size = checked_size(data["size"]) if "size" in data else dict(zip("xyz", CHARACTER_SIZE))
    actions, own = _actions(data.get("actions", []))
    return DemonType(name, str(data.get("description", "")), light, strong, size, actions, own, _stats(data))


_DEMONS_DIR = data_path("demons")


def load_demon_types(directory: Path = _DEMONS_DIR) -> dict[str, DemonType]:
    """Every demon type in `directory` (one per *.json file), by name. A bad file (not valid JSON,
    missing or unknown fields, a cost below 1, a bad size or stat, a type or attack name used twice, an
    Action that isn't there or isn't a Demon one, two types writing out Actions of the same name)
    raises a ValueError that names the file."""
    directory = Path(directory)
    types: dict[str, DemonType] = {}
    form_names: dict[str, str] = {}
    own_actions: dict[str, str] = {}
    for path in sorted(directory.glob("*.json")):
        try:
            demon_type = demon_type_from_dict(json.loads(path.read_text(encoding="utf-8")))
            if demon_type.name.lower() in {t.lower() for t in types}:
                raise ValueError(f"there is already a demon type called {demon_type.name!r}")
            for form in demon_type.forms:
                if form.name in form_names:
                    raise ValueError(f"the attack name {form.name!r} is already {form_names[form.name]}'s")
            for action_name in demon_type.own_actions:
                if action_name in own_actions:
                    raise ValueError(f"the Action name {action_name!r} is already {own_actions[action_name]}'s")
        except (ValueError, TypeError) as exc:  # json.JSONDecodeError is a ValueError
            raise ValueError(f"{path.name}: {exc}") from exc
        types[demon_type.name] = demon_type
        for form in demon_type.forms:
            form_names[form.name] = demon_type.name
        for action_name in demon_type.own_actions:
            own_actions[action_name] = demon_type.name
    return types


DEMON_TYPES: dict[str, DemonType] = load_demon_types()


def find_demon_type(name: str | None) -> DemonType | None:
    """The demon type called `name` (any case), or None."""
    if not name:
        return None
    wanted = name.strip().lower()
    return next((t for t in DEMON_TYPES.values() if t.name.lower() == wanted), None)
