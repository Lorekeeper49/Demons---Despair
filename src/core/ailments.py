"""
Status ailment rules — see BATTLE_RULES.md's "Ailments" section and "Technical moves"
section for the actual ruleset this implements; this module is just the lookup table
core.battle.Battle reads from.

Every field defaults to "this ailment doesn't do that." An ailment can combine any number
of these; nothing here assumes only one is active on a character at a time.
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class AilmentRule:
    # Hit resolution
    always_crit: bool = False          # every hit landed on the afflicted is a critical
    unmissable: bool = False           # evasion is ignored when targeting the afflicted (a
                                        # natural 1 on the attacker's d20 still misses, though)

    # Technical moves — see BATTLE_RULES.md. At most one of these three is meaningful per
    # ailment; _check_technical tries them in this order.
    technical_on_nat20: bool = False               # GROWING_WEAKNESS
    technical_elements: frozenset[str] = field(default_factory=frozenset)         # hit uses one of these elements
    technical_except_elements: frozenset[str] = field(default_factory=frozenset)  # hit uses any element NOT in this set
    technical_on_forced_movement: bool = False      # LOCKED — an action with target_move set

    # Overtime — fires once per matching turn-end until the ailment expires or is cured.
    overtime: str | None = None        # "own_turn_end" or "anyone_turn_end"
    overtime_kind: str | None = None   # "damage" or "heal"
    overtime_element: str = "BASIC"    # only meaningful when overtime_kind == "damage"

    # Turn-taking
    stuns: bool = False                 # afflicted's turn is skipped entirely (no move, no act)
    blocks: frozenset[str] = field(default_factory=frozenset)
    # blocks may contain any of: "attack", "use_action", "guard", "use_item", "move", "imbue"

    # Misc single-ailment specials
    wake_chance_on_hit: float | None = None     # SLEEP — chance a landed hit removes it
    melee_transfer_chance: float | None = None  # PARALYSIS — chance a melee hit against the
                                                 # afflicted transfers it to the attacker instead
    forces_target: bool = False                 # TAUNTED — afflicted must target character.taunted_by
    support_heal_amplify: float | None = None   # REGENERATION — multiplies heals landing on the afflicted
    damage_amplify: float | None = None         # ENRAGED — multiplies the afflicted's own outgoing damage


AILMENT_RULES: dict[str, AilmentRule] = {
    "GROWING_WEAKNESS": AilmentRule(
        always_crit=True,
        technical_on_nat20=True,
    ),
    "BURN": AilmentRule(
        overtime="own_turn_end", overtime_kind="damage", overtime_element="FIRE",
        technical_elements=frozenset({"WIND"}),
    ),
    "POISON": AilmentRule(
        overtime="own_turn_end", overtime_kind="damage", overtime_element="BASIC",
    ),
    "PARALYSIS": AilmentRule(
        stuns=True, unmissable=True,
        technical_elements=frozenset({"GROUND"}),
        melee_transfer_chance=0.5,
    ),
    "FROZEN": AilmentRule(
        stuns=True,
        technical_except_elements=frozenset({"ICE", "WATER", "LIGHT", "DARK"}),
    ),
    "SLEEP": AilmentRule(
        stuns=True,
        overtime="anyone_turn_end", overtime_kind="heal",
        wake_chance_on_hit=0.9,
    ),
    "PRONE": AilmentRule(
        blocks=frozenset({"attack", "use_action", "guard"}),
    ),
    "LOCKED": AilmentRule(
        blocks=frozenset({"move"}),
        technical_on_forced_movement=True,
    ),
    "TAUNTED": AilmentRule(
        forces_target=True,
        technical_elements=frozenset({"PSYCHIC"}),
    ),
    "FORGETFULNESS": AilmentRule(
        blocks=frozenset({"use_action", "imbue"}),
        technical_elements=frozenset({"PSYCHIC"}),
    ),
    "REGENERATION": AilmentRule(
        overtime="own_turn_end", overtime_kind="heal",
        support_heal_amplify=1.25,
    ),
    "ENRAGED": AilmentRule(
        blocks=frozenset({"guard", "use_item"}),
        damage_amplify=1.25,
        technical_elements=frozenset({"PSYCHIC"}),
    ),
}

ALL_AILMENTS = list(AILMENT_RULES.keys())
