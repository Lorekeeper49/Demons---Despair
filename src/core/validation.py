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
