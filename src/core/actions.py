import json
from pathlib import Path

import copy
import inspect

from core.ailments import AILMENT_RULES
from core.constants import ALL_ELEMENTS
from core.species import can_equip_matches
from core.validation import check_cost, repaired_cost
from core.paths import data_path

# An Action always hits with an element, and BASIC is never one of them (see BATTLE_RULES.md's "Actions").
ACTION_ELEMENTS = [e for e in ALL_ELEMENTS if e != "BASIC"]


# An area Action's circle is around the user's body ("user"), a tile it aims at ("target"), or the
# user's body all along its own self_move ("path": a rush that hits whatever it passes) — see
# BATTLE_RULES.md's "Area Actions".
AREAS = ("user", "target", "path")


def area_target_count(radius: float) -> int:
    """How many targets an area Action picks in a Strategy battle (no map): one per meter of radius,
    rounded down, at least 1."""
    return max(1, int(radius))


def check_area(area, radius, what: str) -> tuple:
    """An Action's (area, radius): both None, or one of AREAS and a radius in meters above 0."""
    if area is None:
        if radius is not None:
            raise ValueError(f"{what}: a radius needs an area ({' or '.join(map(repr, AREAS))})")
        return None, None
    if area not in AREAS:
        raise ValueError(f"{what}: area must be one of {', '.join(map(repr, AREAS))}, not {area!r}")
    if isinstance(radius, bool) or not isinstance(radius, (int, float)) or not radius > 0:
        raise ValueError(f"{what}: an area Action needs a radius (meters) above 0, not {radius!r}")
    return area, radius


def check_action_elements(elements, what: str) -> list[str]:
    """An Action's available_elements: at least one, each a real element other than BASIC."""
    elements = list(elements or [])
    if not elements:
        raise ValueError(f"{what} needs at least one element (an Action can't be BASIC)")
    for element in elements:
        if element == "BASIC":
            raise ValueError(f"{what}: an Action can't have the BASIC element")
        if element not in ACTION_ELEMENTS:
            raise ValueError(f"{what}: {element!r} isn't an element")
    if len(set(elements)) != len(elements):
        raise ValueError(f"{what} lists an element twice")
    return elements


class Action:
    """A special move — see BATTLE_RULES.md. Resolution lives on core.battle.Battle,
    since it needs turn/positioning context an Action instance doesn't have on its own."""

    def __init__(
        self,
        name: str,
        description: str,
        cost: int,
        *,
        hits: int = 1,
        can_equip: list[str] = None,  # species that can equip this Action; empty/None means every species can
        damage_multiplier: float = 1.0,
        heal_multiplier: float = 1.0,
        attacks: int = 1,
        targets: int = 1,
        range: int = 1,
        bonus: int = 0,             # added to each hit's d20 to-hit roll (the only bonus it gets)
        available_elements: list[str] = None,
        inflict_ailments: list[tuple] = None,
        cure_ailments: list[str] = None,
        self_move: tuple = None,    # (distance, direction) forced movement on the user
        target_move: tuple = None,  # (distance, direction) forced movement on each hit target
        requires_form: str = None,  # the form the user has to be in to use it (None = any)
        end_form: str = None,       # the form the user is in once it's done (None = no change)
        area: str = None,           # "user" / "target": hits everyone in a circle (see AREAS); None = picked targets
        radius: float = None,       # an area's radius, in meters (tiles)
    ):
        self.name = name
        self.description = description
        self.hits = hits
        self.damage_multiplier = damage_multiplier
        self.heal_multiplier = heal_multiplier
        self.cost = cost        # action points; at least 1 (see the property)
        self.can_equip = list(can_equip or [])  # a copy: a shared list would be shared by every Action
        self.attacks = attacks  # attacks used; at least 1 (see the property)
        self.targets = targets
        self.range = range
        self.bonus = bonus
        # The elements its hits can have (one per hit, chosen when it's used; the first is free and
        # every other different one adds 1 AP — see extra_cost). Never empty, never BASIC.
        self.available_elements = check_action_elements(available_elements, f"action {name!r}")
        # each entry: (ailment: str, chance: int, hits: list[int] | "ALL")
        self.inflict_ailments = [tuple(a) for a in (inflict_ailments or [])]
        self.cure_ailments = list(cure_ailments or [])
        # (distance: int, direction: "forward" | "back" | "left" | "right") — see BATTLE_RULES.md
        self.self_move = tuple(self_move) if self_move else None
        self.target_move = tuple(target_move) if target_move else None
        # Forms (see BATTLE_RULES.md's "Actions"): an Origin's traversal form, a Dragonborn's element
        # form or a Skinwalker's shapeshift, by name.
        self.requires_form = requires_form
        self.end_form = end_form
        self.area, self.radius = check_area(area, radius, f"action {name!r}")
        if self.area == "path" and not self.self_move:
            raise ValueError(f"action {name!r}: a \"path\" area needs a self_move (the rush it hits along)")

    @property
    def target_limit(self) -> int:
        """The most targets it can have where targets are picked: `targets`, or for an area Action (in
        a Strategy battle) one per meter of radius."""
        return area_target_count(self.radius) if self.area else self.targets

    @property
    def reach(self) -> float:
        """How far from the user it can hit anyone: its range, plus the radius around a target spot, or
        just the radius around the user (plus how far it rushes, for a path)."""
        if self.area == "user":
            return self.radius
        if self.area == "path":
            return self.self_move[0] + self.radius
        if self.area == "target":
            return self.range + self.radius
        return self.range

    @staticmethod
    def extra_cost(elements) -> int:
        """The AP its elements add: the first one is free, each other *different* one costs 1."""
        return max(0, len(set(elements)) - 1)

    def cost_with(self, elements) -> int:
        """What using it with these per-hit elements costs in action points."""
        return self.cost + self.extra_cost(elements)

    @property
    def cost(self) -> int:
        return self.__dict__["cost"]

    @cost.setter
    def cost(self, value) -> None:
        """Action points this Action costs. Must be at least 1 — a free Action, or one that gives
        points back, is a ValueError, now or on any later assignment."""
        self.__dict__["cost"] = check_cost(value, f"action {getattr(self, 'name', '?')!r}")

    @property
    def attacks(self) -> int:
        return self.__dict__["attacks"]

    @attacks.setter
    def attacks(self, value) -> None:
        """How many of the user's attacks this Action uses. Must be at least 1 too: 0 would make
        it free and a negative would hand attacks back."""
        self.__dict__["attacks"] = check_cost(value, f"action {getattr(self, 'name', '?')!r}", "attacks")

    def __setstate__(self, state: dict) -> None:
        """Loading an old save must never fail, so an invalid stored cost/attacks is raised to the
        minimum rather than rejected (the old default cost was 0)."""
        state["cost"] = repaired_cost(state.get("cost", 1))
        state["attacks"] = repaired_cost(state.get("attacks", 1))
        for key, default in (("hits", 1), ("damage_multiplier", 1.0), ("heal_multiplier", 1.0), ("targets", 1),
                             ("range", 1), ("self_move", None), ("target_move", None)):
            state.setdefault(key, default)
        state.setdefault("can_equip", [])  # saves from before it existed
        if "ailments" in state:  # renamed inflict_ailments
            state.setdefault("inflict_ailments", state.pop("ailments"))
        state.setdefault("inflict_ailments", [])
        state.setdefault("cure_ailments", [])
        # BASIC was never meant to be an Action's element; an old Action left with none at all still
        # loads, but can't be used in a battle until it's given one (Battle.action_refusal).
        state["available_elements"] = [e for e in state.get("available_elements", []) if e != "BASIC"]
        state.setdefault("requires_form", None)
        state.setdefault("end_form", None)
        state.setdefault("area", None)
        state.setdefault("radius", None)
        state.setdefault("bonus", 0)  # saves from before Actions had a to-hit bonus
        self.__dict__.update(state)

    def __iter__(self):
        yield from vars(self).items()

# The directions a self_move / target_move can go, counted from the way the user faces.
MOVE_DIRECTIONS = ("forward", "back", "left", "right")


def action_fields() -> list[str]:
    """Every key an Action's dictionary (a file in actions/, a demon type's, a custom one) can have."""
    return [name for name in inspect.signature(Action.__init__).parameters if name != "self"]


def check_action_details(action: Action, what: str = None) -> None:
    """The checks the tests make on every file in actions/, for an Action that has no test watching
    it (one a character makes for itself): known ailments, each chance 1-100, hit numbers the Action
    has, and moves of [distance, direction]."""
    what = what or f"action {action.name!r}"
    if not str(action.name or "").strip():
        raise ValueError("an Action needs a name")
    for entry in action.inflict_ailments:
        if len(entry) != 3:
            raise ValueError(f"{what}: each inflicted ailment is [ailment, chance, which hits], not {list(entry)!r}")
        name, chance, hits = entry
        if name not in AILMENT_RULES:
            raise ValueError(f"{what}: {name!r} isn't an ailment")
        if isinstance(chance, bool) or not isinstance(chance, (int, float)) or not 0 < chance <= 100:
            raise ValueError(f"{what}: {name}'s chance must be above 0 and at most 100, not {chance!r}")
        if hits != "ALL" and (not isinstance(hits, (list, tuple)) or not hits or any(
                isinstance(h, bool) or not isinstance(h, int) or not 0 <= h < action.hits for h in hits)):
            raise ValueError(f'{what}: {name}\'s hits must be "ALL" or hit numbers from 0 to {action.hits - 1}, '
                             f"not {hits!r}")
    for name in action.cure_ailments:
        if not isinstance(name, str):
            raise ValueError(f'{what}: cure_ailments is a list of ailment names, like ["POISON"], '
                             f"not {name!r} (a cure always works when a hit lands: there's no chance)")
        if name not in AILMENT_RULES:
            raise ValueError(f"{what}: {name!r} isn't an ailment it could cure")
    for label, move in (("self_move", action.self_move), ("target_move", action.target_move)):
        if move is None:
            continue
        if (len(move) != 2 or isinstance(move[0], bool) or not isinstance(move[0], int) or move[0] < 1
                or move[1] not in MOVE_DIRECTIONS):
            raise ValueError(f"{what}: {label} must be [distance of 1 or more, one of "
                             f"{', '.join(MOVE_DIRECTIONS)}], not {list(move)!r}")
    for label in ("hits", "targets", "range"):
        value = getattr(action, label)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{what}: {label} must be a whole number of 1 or more, not {value!r}")
    if isinstance(action.bonus, bool) or not isinstance(action.bonus, int):
        raise ValueError(f"{what}: bonus (to hit) must be a whole number, not {action.bonus!r}")
    for label in ("damage_multiplier", "heal_multiplier"):
        value = getattr(action, label)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{what}: {label} must be a number, not {value!r}")


def action_from_dict(data: dict, what: str = "the Action") -> Action:
    """An Action from its dictionary (a copy: nothing in `data` is shared with it). Unknown keys and
    missing required ones are a ValueError naming them, rather than Python's TypeError."""
    if not isinstance(data, dict):
        raise ValueError(f"{what} must be a JSON object of an Action's fields, not {type(data).__name__}")
    fields = action_fields()
    unknown = [key for key in data if key not in fields]
    if unknown:
        raise ValueError(f"{what}: unknown field(s) {', '.join(map(repr, unknown))} "
                         f"(see actions/template/how actions work.txt)")
    missing = [key for key in ("name", "description", "cost", "available_elements") if key not in data]
    if missing:
        raise ValueError(f"{what} is missing {', '.join(map(repr, missing))}")
    return Action(**copy.deepcopy(data))


def action_to_dict(action: Action) -> dict:
    """An Action as plain JSON-ready data (the shape a file in actions/ has)."""
    data = copy.deepcopy(dict(action))
    data["inflict_ailments"] = [list(entry) for entry in data.get("inflict_ailments", [])]
    for key in ("self_move", "target_move"):
        if data.get(key) is not None:
            data[key] = list(data[key])
    return {key: data[key] for key in action_fields() if key in data}


# Ready-made actions by name. Empty for now — fill it like
#   {a.name: a for a in (Action("Name", "description", cost=3), ...)}
ACTION_POOL: dict[str, Action] = {}

# Ready-made actions can also be written as JSON files, one Action per file (the Action's
# constructor arguments as keys: name, description, cost, ...), in the project's actions/ folder
# — next to species/ and translations.json, found from this file rather than from whatever
# directory the app happened to be started in.
_ACTIONS_DIR = data_path("actions")


def load_action_pool(directory: Path = _ACTIONS_DIR) -> dict[str, Action]:
    """Every actions/*.json in `directory`, by action name. A bad file (not valid JSON, missing
    fields, a cost below 1, a name used twice) raises a ValueError that names the file."""
    pool: dict[str, Action] = {}
    for path in sorted(Path(directory).glob("*.json")):
        try:
            action = Action(**json.loads(path.read_text(encoding="utf-8")))
        except (ValueError, TypeError) as exc:  # json.JSONDecodeError is a ValueError
            raise ValueError(f"{path.name}: {exc}") from exc
        if action.name in pool:
            raise ValueError(f"{path.name}: there is already an action called {action.name!r}")
        pool[action.name] = action
    return pool


ACTION_POOL.update(load_action_pool())

def _check_count(name: str, value) -> None:
    if value is not None and (isinstance(value, bool) or not isinstance(value, int)):
        raise ValueError(f"{name} must be a whole number, not {value!r}")


def _count_matches(count: int, equal: int | None, greater_than: int | None, less_than: int | None) -> bool:
    """Whether `count` meets every comparison given (one left as None doesn't limit anything)."""
    return (
        (equal is None or count == equal)
        and (greater_than is None or count > greater_than)
        and (less_than is None or count < less_than)
    )


def filter_actions(
    *, species: list[str] = None, elements: list[str] = None,
    inflict_ailments: list[str] = None, cure_ailments: list[str] = None,
    hit_count: int = None, hits_greater_than: int = None, hits_less_than: int = None,
    target_count: int = None, targets_greater_than: int = None, targets_less_than: int = None,
    ranged: bool = None, force_move: bool = None, requires_form: str = None, end_form: str = None,
    area: bool | str = None,
) -> dict[str, Action]:
    """The ACTION_POOL entries matching every filter given (a filter left as None / empty doesn't
    limit anything). Returns a dict of actions by name.

    species           — equippable by at least one of these species (an Action with no
                        `can_equip` is equippable by every species)
    elements          — can be imbued with at least one of these elements
    inflict_ailments  — can inflict at least one of these ailments
    cure_ailments     — can cure at least one of these ailments
    hit_count, hits_greater_than, hits_less_than
                      — the number of hits is exactly / more than / fewer than that. Combine them
                        for a range: hits_greater_than=1, hits_less_than=4 means 2 or 3 hits.
    target_count, targets_greater_than, targets_less_than
                      — the same, for the number of targets
    ranged            — True: reaches past melee (range > 1); False: melee only
    force_move        — True: forces movement on the user or its targets; False: doesn't
    requires_form     — needs the user to be in this form
    end_form          — leaves the user in this form
    area              — True: an area Action; False: not one; "user" / "target" / "path": that kind of area
    """
    for name, value in (
        ("hit_count", hit_count), ("hits_greater_than", hits_greater_than), ("hits_less_than", hits_less_than),
        ("target_count", target_count), ("targets_greater_than", targets_greater_than),
        ("targets_less_than", targets_less_than),
    ):
        _check_count(name, value)

    def matches(action: Action) -> bool:
        if species and not can_equip_matches(action.can_equip, species):
            return False
        if elements and not any(e in action.available_elements for e in elements):
            return False
        if inflict_ailments and not any(ailment[0] in inflict_ailments for ailment in action.inflict_ailments):
            return False
        if cure_ailments and not any(ailment in cure_ailments for ailment in action.cure_ailments):
            return False
        if not _count_matches(action.hits, hit_count, hits_greater_than, hits_less_than):
            return False
        if not _count_matches(action.targets, target_count, targets_greater_than, targets_less_than):
            return False
        if ranged is not None and (action.range > 1) != ranged:
            return False
        if force_move is not None and bool(action.self_move or action.target_move) != force_move:
            return False
        if requires_form is not None and action.requires_form != requires_form:
            return False
        if end_form is not None and action.end_form != end_form:
            return False
        if area is not None and (action.area != area if isinstance(area, str) else bool(action.area) != area):
            return False
        return True

    return {name: action for name, action in ACTION_POOL.items() if matches(action)}
