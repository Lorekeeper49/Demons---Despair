"""Rolls the DM calls for outside a battle ("everyone roll a History check"): which checks there are, what
each character adds to one, and the message that carries one to a player's own app. No UI and no
networking here: desktop/roll_calls.py shows the prompts and sends the messages.

The bonuses are worked out where the DM calls the roll, from the DM's roster, and travel with the
request, so a player's app doesn't need that character in its own roster to roll for it. The difficulty
(DC) is deliberately not part of a request: only the DM sees it."""
from dataclasses import dataclass

from core.constants import ABILITY_SCORES, ALL_SKILLS
from core.models import _rng_roll, roll_breakdown, roll_for_person, roulette_values
from core.party import d20_bonus_for

PLAIN = "plain"
INITIATIVE = "initiative"
DICE = (4, 6, 8, 10, 12, 20, 100)

# What the DM can call for: key -> label. Everything but a plain die is a d20.
CHECKS: dict[str, str] = {
    **{f"skill:{skill}": skill for skill in ALL_SKILLS},
    **{f"ability:{ability}": f"{ability.title()} (ability)" for ability in ABILITY_SCORES},
    INITIATIVE: "Initiative",
    PLAIN: "Plain die (no bonus)",
}


@dataclass(frozen=True)
class RollRequest:
    """One character's roll. `parts` are its bonuses and where each is from, `advantage` is
    prompt_roll's (1, 0 or -1)."""
    name: str
    what: str
    sides: int = 20
    parts: tuple[tuple[str, int], ...] = ()
    advantage: int = 0

    @property
    def bonus(self) -> int:
        return sum(bonus for _, bonus in self.parts)

    def is_possible(self, value) -> bool:
        return isinstance(value, int) and not isinstance(value, bool) and value in roulette_values(self.sides, self.bonus)

    def explain(self, value: int) -> str:
        return roll_breakdown(self.sides, list(self.parts), value)

    def to_message(self) -> dict:
        return {"name": self.name, "what": self.what, "sides": self.sides,
                "parts": [list(part) for part in self.parts], "advantage": self.advantage}


def build_request(character, name: str, check: str, *, advantage: int = 0, extra: int = 0, sides: int = 20) -> RollRequest:
    """What `character` rolls for `check` (a key of CHECKS). `extra` is a bonus the DM adds to this one roll;
    `sides` only matters for a plain die. Like every d20, one here also gets the party's d20 bonus."""
    if check not in CHECKS:
        raise ValueError(f"unknown check: {check!r}")
    if advantage not in (-1, 0, 1):
        raise ValueError("advantage must be -1, 0, or 1")
    kind, _, which = check.partition(":")
    parts: list[tuple[str, int]] = []
    if kind == "skill":
        what, sides = f"{which} check", 20
        parts.append((which, character.get_skill_bonus(which)))
    elif kind == "ability":
        what, sides = f"{which.title()} check", 20
        parts.append((which.title(), character.get_stat_bonus(which)))
    elif kind == INITIATIVE:
        what, sides = "Initiative", 20
        parts.append(("initiative", character.initiative_bonus))
    else:
        if sides not in DICE:
            raise ValueError(f"there's no d{sides}")
        what = f"d{sides}"
    parts.append(("extra", int(extra)))
    if sides == 20:
        parts.append(("party", d20_bonus_for(character)))
    return RollRequest(name, what, sides, tuple(part for part in parts if part[1]), advantage)


def request_from_message(data: dict) -> RollRequest:
    """The request in a message from another app. Raises ValueError if it isn't a sound one: it comes over
    the network, so nothing about it is taken for granted."""
    try:
        parts = tuple((str(label)[:40], bonus) for label, bonus in data["parts"])
        request = RollRequest(str(data["name"])[:80], str(data["what"])[:80], data["sides"], parts, data["advantage"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"not a roll request: {exc}") from None
    whole = [request.sides, request.advantage, *(bonus for _, bonus in parts)]
    if any(isinstance(n, bool) or not isinstance(n, int) for n in whole):
        raise ValueError("not a roll request: its numbers must be whole")
    if request.sides not in DICE or request.advantage not in (-1, 0, 1) or len(parts) > 10 \
            or any(abs(bonus) > 1000 for _, bonus in parts):
        raise ValueError("not a roll request: a number is out of range")
    return request


def roll_silently(request: RollRequest) -> int:
    """For a CPU-run character: nobody's there to roll, so it comes straight off the RNG."""
    return _rng_roll(roulette_values(request.sides, request.bonus), request.advantage)


async def perform(request: RollRequest) -> int:
    """Have the person at this app roll it, through whichever roll prompt the front end set."""
    return await roll_for_person(request.sides, list(request.parts), f"{request.name} ({request.what})",
                                 advantage=request.advantage)


def passes(request: RollRequest, value: int, dc: int | None) -> bool | None:
    """Whether a result meets the DC (None without one). A natural 20 counts as 50 and a natural 1 as
    -20, so they're a sure pass and a sure fail at any normal DC."""
    return None if dc is None else value >= dc
