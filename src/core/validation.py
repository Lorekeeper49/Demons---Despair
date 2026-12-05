"""Small validation helpers shared by the model classes."""
import math
from numbers import Real

# Using an attack form or an Action always spends something; nothing is free, and nothing may
# *add* attacks or action points back.
MIN_COST = 1


def check_cost(value, owner: str, field: str = "cost"):
    """Return `value` if it's a usable cost (a finite number of at least MIN_COST), else raise
    ValueError naming `owner` (the form/action) and `field`."""
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        raise ValueError(f"{owner}: {field} must be a number, not {value!r}")
    if value < MIN_COST:
        raise ValueError(f"{owner}: {field} must be at least {MIN_COST} (nothing can be free), not {value!r}")
    return value


def repaired_cost(value):
    """For loading an old save: `value` if it's a valid cost, otherwise MIN_COST. (Loading must
    never fail — see core.store — so an old, invalid cost is raised to the minimum, not rejected.)"""
    try:
        return check_cost(value, "", "cost")
    except ValueError:
        return MIN_COST


def check_difficulty(value, owner: str, field: str = "difficulty"):
    """Return `value` if it's a finite number (any size — unlike a cost, a difficulty may be low),
    else raise ValueError naming `owner` and `field`."""
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        raise ValueError(f"{owner}: {field} must be a number, not {value!r}")
    return value


# A skill's rank: how many times its proficiency bonus it adds (see BATTLE_RULES.md's "Characters").
HALF_PROFICIENCY = 0.5
SKILL_RANK_NAMES = {-1: "incompetent", 0: "untrained", HALF_PROFICIENCY: "half proficiency", 1: "proficient",
                    2: "expertise"}


def check_skill_rank(value, what: str = "a skill rank"):
    """A skill rank: a whole number of -1 or more (-1 incompetent, 0 untrained, 1 proficient, 2
    expertise, ...) or 0.5, half proficiency. A whole float (1.0) comes back as an int."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, bool) or not (value == HALF_PROFICIENCY or (isinstance(value, int) and value >= -1)):
        raise ValueError(f"{what} must be -1, 0, 0.5 (half proficiency), 1, 2 or more, not {value!r}")
    return value


def skill_rank_text(rank) -> str:
    """How a rank reads on a sheet: "½" for half proficiency, the number otherwise."""
    return "½" if rank == HALF_PROFICIENCY else str(rank)
