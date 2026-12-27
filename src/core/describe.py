"""Game things described in a line of plain text — shared by the desktop and mobile apps (no UI)."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.actions import Action


def traversal_effects(form) -> str:
    """What a traversal form does, in a few words: "+3 speed", "flies"..."""
    effects = []
    if form.speed_bonus:
        effects.append(f"{form.speed_bonus:+d} speed")
    if form.movement == "fly":
        effects.append("flies over terrain and void")
    elif form.movement == "burrow":
        effects.append("burrows under characters and hazards")
    if form.affinities:
        effects.append(", ".join(f"{affinity} to {element}" for element, affinity in form.affinities.items()))
    return "; ".join(effects) or "no effect on the map"


def form_tooltip(form) -> str:
    """One-line summary of a form for a chip's tooltip."""
    if form.is_traversal:
        return f"traversal form: {traversal_effects(form)}"
    summary = f"range {form.range}, +{form.bonus}, x{form.damage_multiplier}"
    if form.element:
        summary += f", always {form.element}"
    if form.melee_damage_multiplier != 1:
        summary += f", x{form.melee_damage_multiplier} up close"
    return summary


def demon_attack_text(form) -> str:
    """One of a demon type's attacks: "Hellbolt (light, 1 attack): range 10, x1.0 damage, x1.0 support"."""
    which = "light" if form.cost == 1 else "strong"
    return (f"{form.name} ({which}, {form.cost} attack{'s' if form.cost != 1 else ''}): range {form.range}"
            + (f", +{form.bonus}" if form.bonus else "")
            + f", x{form.damage_multiplier} damage, x{form.heal_multiplier} support")


def demon_type_summary(demon_type, sep: str = chr(10)) -> str:
    """A demon type's size, stats, two attacks and Actions, one per line (or joined by `sep`)."""
    st = demon_type.stats
    actions = ", ".join(a.name for a in demon_type.actions) or "none"
    stats = (f"{st['max_health']} health, {st['strength']} strength, {st['defense']} defense, {st['speed']} speed, "
             f"{st['technique']} technique, {st['support']} support, {st['attack_limit']} attack(s) per turn")
    lines = [f"size {size_text(demon_type)} (across x long x tall)", stats,
             *(demon_attack_text(f) for f in demon_type.forms), f"Actions: {actions}"]
    if st["known_elements"]:
        lines.append(f"Elements: {', '.join(st['known_elements'])}")
    if st["element_affinities"]:
        lines.append("Affinities: " + ", ".join(f"{e} {a}" for e, a in st["element_affinities"].items()))
    return sep.join(lines)


def size_text(shape) -> str:
    """ "2x3x1": tiles across, tiles long, meters tall."""
    return "x".join(str(n) for n in shape.dimensions)


def shapeshift_summary(shape) -> str:
    """A shapeshift in a line: size, speed, movement and attacks."""
    bits = [f"{shape.kind}", size_text(shape)]
    if shape.speed_bonus:
        bits.append(f"{shape.speed_bonus:+d} speed")
    if shape.movement == "fly":
        bits.append("flies")
    elif shape.movement == "burrow":
        bits.append("burrows")
    if getattr(shape, "needs_water", False):
        bits.append("needs water")
    bits.append("attacks: " + ", ".join(a.name + (f" ({a.element})" if a.element else "") for a in shape.attacks))
    return "; ".join(bits)


# What each affinity does to a hit of that element (see BATTLE_RULES.md's "Elements").
AFFINITY_EFFECTS = {
    "normal": "normal damage",
    "weak": "double damage",
    "resist": "half damage",
    "immune": "no damage",
    "absorb": "heals half instead",
    "reflect": "sent back at the attacker",
}

# The colour each affinity is shown in on both sheets (the phone turns them into Kivy colours).
AFFINITY_COLORS = {
    "normal": "#666666", "weak": "#dd4444", "resist": "#4488cc",
    "immune": "#aaaaaa", "absorb": "#66bb66", "reflect": "#aa66cc",
}


def affinity_rows(character) -> list[tuple[str, str]]:
    """(element, affinity) for every element, as the character takes hits outside battle: its own
    `element_affinities` (anything not listed is normal)."""
    from core.constants import ALL_ELEMENTS
    return [(element, character.affinity_to(element)) for element in ALL_ELEMENTS]


def affinity_note(character) -> str | None:
    """For a species whose affinities change in battle, what they change to."""
    species = character.species_data
    if species is None:
        return None
    if species.takes_active_element:
        return ("In battle, when your turn ends you take on the strengths and weaknesses of the last element you "
                "used that turn. These are yours until then.")
    if species.takes_traversal_affinities:
        return ("In battle, when your turn ends you take on the affinities of the traversal form you're in. "
                "These are yours until then.")
    if species.collects_shapeshifts:
        return ("In battle, when your turn ends in a shapeshift you take on that creature's affinities. "
                "These are your own body's.")
    return None


def ailments_text(ailments) -> str:
    """A character's ailments in battle, each with the turns it has left after the current one
    ("POISON (2), SLEEP (last turn), PRONE")."""
    return ", ".join(name if turns is None else f"{name} (last turn)" if turns == 0 else f"{name} ({turns})"
                     for name, turns in ailments)


def area_text(a: Action) -> str:
    """ "area: 3m around the user" — what an area Action covers (and, with no map, how many it picks)."""
    if a.area == "path":
        distance, direction = a.self_move
        return (f"area: {a.radius:g}m around the user as it rushes {distance} {direction} "
                f"(Strategy: up to {a.target_limit} target(s))")
    where = "the user" if a.area == "user" else "a spot in range"
    return f"area: {a.radius:g}m around {where} (Strategy: up to {a.target_limit} target(s))"


def action_badges(a: Action) -> list[str]:
    return [
        f"{a.hits} hit(s)", f"dmg ×{a.damage_multiplier}", f"heal ×{a.heal_multiplier}",
        f"{a.cost} AP", f"{a.attacks} attack(s)", *([f"{a.bonus:+d} to hit"] if a.bonus else []),
        *([area_text(a)] if a.area else [f"{a.targets} target(s)"]),
        *([] if a.area in ("user", "path") else [f"range {a.range}"]),
        *([f"elements: {', '.join(a.available_elements)}"] if a.available_elements else ["no element — can't be used"]),
        *([f"needs {a.requires_form}"] if a.requires_form else []),
        *([f"ends in {a.end_form}"] if a.end_form else []),
        *([f"inflicts: {', '.join(x[0] for x in a.inflict_ailments)}"] if a.inflict_ailments else []),
        *([f"cures: {', '.join(a.cure_ailments)}"] if a.cure_ailments else []),
        *([f"pushes self {a.self_move[0]} {a.self_move[1]}"] if a.self_move else []),
        *([f"pushes target {a.target_move[0]} {a.target_move[1]}"] if a.target_move else []),
    ]


def form_hit_badges(form, *, tactics: bool = True) -> list[str]:
    """What an attack form does when it hits, for a battle screen: its multipliers, to-hit bonus and
    range (the close-range multiplier only counts on a map)."""
    return [
        f"damage ×{form.damage_multiplier:g}",
        *([f"×{form.melee_damage_multiplier:g} more within 1 tile"] if form.melee_damage_multiplier != 1 and tactics else []),
        f"support ×{form.heal_multiplier:g}",
        f"{form.bonus:+d} to hit",
        *([f"always {form.element}"] if form.element else []),
        f"range {form.range}",
    ]


def action_hit_badges(action) -> list[str]:
    """What an Action does when it hits, for a battle screen: hits, multipliers, to-hit bonus,
    each ailment's chance and what it cures."""
    return [
        f"{action.hits} hit" + ("" if action.hits == 1 else "s"),
        f"damage ×{action.damage_multiplier:g}",
        f"support ×{action.heal_multiplier:g}",
        f"{action.bonus:+d} to hit",
        *([f"{ailment} {chance}%" for ailment, chance, _ in action.inflict_ailments]),
        *([f"cures {', '.join(action.cure_ailments)}"] if action.cure_ailments else []),
    ]


def attacks_text(count: int) -> str:
    """ "1 attack" / "3 attacks": how many of a turn's attacks something uses."""
    return f"{count} attack" + ("" if count == 1 else "s")


def action_reach_badges(action) -> list[str]:
    """Where an Action reaches and what it does to where people stand: its area or range, the form it
    needs or ends in, and its pushes — the battle screens' second line of badges for a picked one."""
    return [
        *([area_text(action)] if action.area else []),
        *([] if action.area in ("user", "path") else [f"range {action.range}"]),
        *([f"needs {action.requires_form}"] if action.requires_form else []),
        *([f"ends in {action.end_form}"] if action.end_form else []),
        *([f"pushes self {action.self_move[0]} {action.self_move[1]}"] if action.self_move else []),
        *([f"pushes target {action.target_move[0]} {action.target_move[1]}"] if action.target_move else []),
    ]


def attack_cost_note(current, cost: int) -> str:
    """What using something that costs `cost` attacks does to the rest of `current`'s turn."""
    left = current.attacks_remaining
    if cost > left:
        return f"Uses {attacks_text(cost)}, but you have {left} left this turn."
    if cost == left:
        return f"Uses {attacks_text(cost)}: your last, so it ends your turn."
    return f"Uses {attacks_text(cost)}: {attacks_text(left - cost)} left after it."
