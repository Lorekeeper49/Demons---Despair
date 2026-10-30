"""
The CPU difficulty levels — plain data, read by knowledge.py and decide.py, in the same spirit as
core/ailments.py: tuning a level means editing this table. `CPU_diff` above MAX_CPU_LEVEL is allowed
and plays as MAX_CPU_LEVEL. See BATTLE_RULES.md's "AI (CPU-controlled combatants)" section.
"""
from dataclasses import dataclass

MAX_CPU_LEVEL = 10

# The level each thing starts at. Levels build on the ones below them, so a level has everything
# with a number at or under its own.
UNLOCKED_AT: dict[str, int] = {
    "terrain": 2,      # uses the map on purpose
    "affinities": 3,   # reads the elemental affinities it has seen
    "abilities": 4,    # species powers from the start; Actions and forms once seen used
    "teamwork": 4,     # shares what it has learned, focuses fire, heals teammates
    "inflicts": 5,     # which ailments each opponent has been seen inflicting
    "cures": 6,        # which ailments each opponent has been seen curing
    "stats": 7,        # approximate stats (including max health)
    "health": 8,       # approximate current health
    "analysis": 9,     # one combined threat score, team kills, combos
    "oracle": 10,      # spots setups, reserves AP, holds its counters until the party commits
}


@dataclass(frozen=True)
class CPULevel:
    number: int
    name: str
    summary: str                   # shown on the character sheet and in the creator
    noise: float = 0.0             # how far a decision's score can randomly drift, as a fraction of it
    estimate_error: float = 0.25   # how wrong an estimate starts out, at most (0.25 = ±25%)
    estimate_floor: float = 0.25   # how accurate watching can make it, at best; never exact
    refine_rate: float = 0.0       # how much each relevant thing it watches narrows the error
    kill_confidence: float = 0.8   # how sure it has to be of a kill to commit to it
    ap_reserve: int = 0            # AP it tries not to dip under unless that gets it a kill

    def knows(self, what: str) -> bool:
        return self.number >= UNLOCKED_AT[what]


CPU_LEVELS: dict[int, CPULevel] = {
    1: CPULevel(1, "Random",
                "Knows only the map. Picks anything legal at random: no targeting, no plan."),
    2: CPULevel(2, "Environment Exploiter", noise=0.15, summary=
                "Uses the map on purpose: avoids Dangerous tiles, takes cheap routes, pushes targets "
                "onto hazards, holds chokepoints, keeps ranged forms at range. Ignores the party itself."),
    3: CPULevel(3, "Affinity Reader", noise=0.12, summary=
                "Also learns elemental affinities by watching its own hits: goes for weaknesses, "
                "avoids resistances, and spends AP testing elements it hasn't tried."),
    4: CPULevel(4, "Ability Scout", noise=0.10, summary=
                "Also knows species powers and the Actions it has seen. Ranks threats, guards ahead "
                "of known burst, stays out of range of multi-target Actions. Works with its team."),
    5: CPULevel(5, "Ailment Analyst", noise=0.08, summary=
                "Also tracks who inflicts what: goes for inflicters first, cures teammates, uses "
                "buff items, and aims its own ailments at those who haven't shown a cure."),
    6: CPULevel(6, "Cure Tracker", noise=0.08, summary=
                "Also tracks exactly what the party can cure: picks ailments they can't remove, or "
                "baits a cure with a cheap one and then re-applies it."),
    7: CPULevel(7, "Stat Estimator", noise=0.06, summary=
                "Also estimates stats (never exactly): picks by expected damage per cost and commits "
                "to a kill it's about 80% sure of, which sometimes backfires."),
    8: CPULevel(8, "Health Estimator", noise=0.05, summary=
                "Also estimates current health: secures kills, avoids overkill, punishes after a "
                "heal. Its misjudgments are a tell you can read."),
    9: CPULevel(9, "Full Analyst", noise=0.03, estimate_floor=0.10, refine_rate=0.03, summary=
                "Combines everything into one threat score, narrows its estimates as it watches, "
                "plans team kills and sets up ailment combos. Still never exact."),
    10: CPULevel(10, "Adaptive Oracle", noise=0.02, estimate_floor=0.05, refine_rate=0.05, ap_reserve=6, summary=
                 "Narrows its estimates fastest, spots setups and pre-empts them, manages its AP, and "
                 "holds its counters until the party commits. Still never exact."),
}


def level_for(cpu_diff: int) -> CPULevel:
    """The level a CPU_diff plays at: anything above the top level plays as the top level."""
    return CPU_LEVELS[max(1, min(cpu_diff, MAX_CPU_LEVEL))]
