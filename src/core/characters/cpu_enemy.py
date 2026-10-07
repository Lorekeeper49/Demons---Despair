"""CPUEnemy — a DemonEnemy played by the battle AI."""
from core.characters.demon_enemy import DemonEnemy


class CPUEnemy(DemonEnemy):
    """A DemonEnemy whose turns are played automatically by core.battle's AI (and whose dice
    are rolled off the RNG). `CPU_diff` is its difficulty: a positive integer, roughly 1
    (near-random) to 5+ (targets weaknesses, finishes off low-health targets, guards when
    hurt) — see BATTLE_RULES.md's "AI (CPU-controlled combatants)" section."""
    _CONTROLLER = "cpu"
    _ROLE = "CPU enemy"
    _STATE_DEFAULTS = {"CPU_diff": 1}

    def __init__(self, *args, CPU_diff: int = 1, **kwargs) -> None:
        if isinstance(CPU_diff, bool) or not isinstance(CPU_diff, int) or CPU_diff < 1:
            raise ValueError("CPU_diff must be a positive integer")
        object.__setattr__(self, "CPU_diff", CPU_diff)
        super().__init__(*args, **kwargs)

    def _extra_export(self) -> dict:
        return {**super()._extra_export(), "CPU_diff": self.CPU_diff}
