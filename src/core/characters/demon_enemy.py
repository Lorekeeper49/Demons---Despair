"""DemonEnemy — an enemy character controlled by the DM."""
from core.characters.demon_character import DemonCharacter

ON_DEFEAT = ("explode", "knock_out")  # what an enemy does at 0 health — see Battle._fall


def check_on_defeat(value) -> str:
    if value not in ON_DEFEAT:
        raise ValueError(f"on_defeat must be one of {', '.join(ON_DEFEAT)}, not {value!r}")
    return value


class DemonEnemy(DemonCharacter):
    """A character fighting against the party, controlled by the DM. `veins_shown` says whether
    its health bar should be visible to the players during battle — purely cosmetic, the engine
    never reads it. `on_defeat` is what happens when it drops to 0 health on the enemies' side:
    "explode" (the default) or "knock_out" (it leaves the battle) — see Battle._fall. A CPUAlly
    inherits it but fights for the party, so it's knocked out like any party member instead."""
    _IS_ALLY = False
    _CONTROLLER = "dm"
    _ROLE = "Enemy"
    _STATE_DEFAULTS = {"veins_shown": True, "on_defeat": "explode"}

    def __init__(self, *args, veins_shown: bool = True, on_defeat: str = "explode", **kwargs) -> None:
        # Set before super().__init__, which registers and saves the character.
        object.__setattr__(self, "veins_shown", bool(veins_shown))
        object.__setattr__(self, "on_defeat", check_on_defeat(on_defeat))
        super().__init__(*args, **kwargs)

    def __setattr__(self, name, value):
        if name == "on_defeat":
            value = check_on_defeat(value)
        super().__setattr__(name, value)

    def _upgrade_legacy_state(self, state: dict) -> None:
        """An older DemonEnemy was always CPU-controlled (it had a CPU_diff); that's CPUEnemy now."""
        super()._upgrade_legacy_state(state)
        if type(self) is DemonEnemy and "CPU_diff" in state:
            # Imported here, not at the top: cpu_enemy imports this module.
            from core.characters.cpu_enemy import CPUEnemy
            object.__setattr__(self, "__class__", CPUEnemy)

    def _extra_export(self) -> dict:
        return {**super()._extra_export(), "veins_shown": self.veins_shown, "on_defeat": self.on_defeat}
