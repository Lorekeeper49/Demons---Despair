import json
from pathlib import Path

from core.species import can_equip_matches
from core.validation import check_cost, repaired_cost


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
        available_elements: list[str] = None,
        inflict_ailments: list[tuple] = None,
        cure_ailments: list[str] = None,
        self_move: tuple = None,    # (distance, direction) forced movement on the user
        target_move: tuple = None,  # (distance, direction) forced movement on each hit target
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
        self.available_elements = list(available_elements or [])
        # each entry: (ailment: str, chance: int, hits: list[int] | "ALL")
        self.inflict_ailments = [tuple(a) for a in (inflict_ailments or [])]
        self.cure_ailments = list(cure_ailments or [])
        # (distance: int, direction: "forward" | "back" | "left" | "right") — see BATTLE_RULES.md
        self.self_move = tuple(self_move) if self_move else None
        self.target_move = tuple(target_move) if target_move else None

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
        state.setdefault("can_equip", [])  # saves from before it existed
        if "ailments" in state:  # renamed inflict_ailments
            state.setdefault("inflict_ailments", state.pop("ailments"))
        state.setdefault("inflict_ailments", [])
        state.setdefault("cure_ailments", [])
        self.__dict__.update(state)

    def __iter__(self):
        yield from vars(self).items()

# Ready-made actions by name. Empty for now — fill it like
#   {a.name: a for a in (Action("Name", "description", cost=3), ...)}
ACTION_POOL: dict[str, Action] = {}

# Ready-made actions can also be written as JSON files, one Action per file (the Action's
# constructor arguments as keys: name, description, cost, ...), in the project's actions/ folder
# — next to species/ and translations.json, found from this file rather than from whatever
# directory the app happened to be started in.
_ACTIONS_DIR = Path(__file__).parent.parent.parent / "actions"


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
    ranged: bool = None, force_move: bool = None,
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
        return True

    return {name: action for name, action in ACTION_POOL.items() if matches(action)}
