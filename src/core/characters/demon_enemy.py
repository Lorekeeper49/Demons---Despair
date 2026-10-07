"""DemonEnemy — an enemy character controlled by the DM."""
from core.characters.demon_character import DemonCharacter


class DemonEnemy(DemonCharacter):
    """A character fighting against the party, controlled by the DM. `veins_shown` says whether
    its health bar should be visible to the players during battle — purely cosmetic, the engine
    never reads it."""
    _IS_ALLY = False
    _CONTROLLER = "dm"
    _ROLE = "Enemy"
    _STATE_DEFAULTS = {"veins_shown": True}

    def __init__(self, *args, veins_shown: bool = True, **kwargs) -> None:
        # Set before super().__init__, which registers and saves the character.
        object.__setattr__(self, "veins_shown", bool(veins_shown))
        super().__init__(*args, **kwargs)

    def _upgrade_legacy_state(self, state: dict) -> None:
        """An older DemonEnemy was always CPU-controlled (it had a CPU_diff); that's CPUEnemy now."""
        super()._upgrade_legacy_state(state)
        if type(self) is DemonEnemy and "CPU_diff" in state:
            # Imported here, not at the top: cpu_enemy imports this module.
            from core.characters.cpu_enemy import CPUEnemy
            object.__setattr__(self, "__class__", CPUEnemy)

    def _extra_export(self) -> dict:
        return {**super()._extra_export(), "veins_shown": self.veins_shown}
