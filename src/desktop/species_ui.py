"""
Small NiceGUI pieces shared by the character creator and the character sheet for the species
system (see core/species.py): the species selects, the lore block, and toggle chips.
"""
from __future__ import annotations

from nicegui import ui

from core.species import SPECIES, Species

OTHER = "__other__"   # a select's "type your own" choice: a plain creature with no species rules


def primary_options() -> dict[str, str]:
    return {**{name: name for name in SPECIES}, OTHER: "Other (a plain creature)"}


def secondary_options() -> dict[str, str]:
    return {"": "None", **{name: name for name in SPECIES}, OTHER: "Other…"}


def chip(label: str, *, active: bool, on_click, tooltip: str | None = None) -> ui.label:
    """A tap-to-toggle chip, styled like the element chips on the character sheet."""
    style = "padding: 4px 10px; font-size: 12px; cursor: pointer; border-radius: 6px;"
    style += (
        "background: #2a0000; border: 1px solid #cc2222; color: white;"
        if active else
        "background: #111111; border: 1px solid #333; color: #666;"
    )
    element = ui.label(label).style(style).on("click", on_click)
    if tooltip:
        element.tooltip(tooltip)
    return element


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
    bits.append("attacks: " + ", ".join(a.name + (f" ({a.element})" if a.element else "") for a in shape.attacks))
    return "; ".join(bits)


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


def small_heading(text: str) -> None:
    ui.label(text).style(
        "color: #555; font-size: 10px; font-weight: bold; font-family: 'Cinzel', serif; margin: 16px 0 2px;"
    )


def hint(text: str) -> None:
    ui.label(text).style("color: #555; font-size: 11px; font-style: italic; margin-bottom: 4px;")


def lore_block(species: Species | None) -> None:
    """The species' one-line summary and its lore text (from species/<Plural>.md)."""
    if species is None:
        return
    ui.label(species.summary).style("color: #4488cc; font-size: 11px; font-weight: bold;")
    lore = species.lore()
    if lore:
        ui.label(lore).style(
            "color: #777; font-size: 11px; white-space: pre-wrap; max-height: 160px; overflow-y: auto;"
            "border-left: 2px solid #2a2a2a; padding-left: 8px; margin: 4px 0 8px;"
        )
