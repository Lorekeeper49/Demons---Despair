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
    if hasattr(form, "type"):
        return f"{form.type.lower()} form"
    return f"range {form.range}, +{form.bonus}, x{form.damage_multiplier}"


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
