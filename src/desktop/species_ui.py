"""
Small NiceGUI pieces shared by the character creator and the character sheet for the species
system (see core/species.py): the species selects, the lore block, and toggle chips.
"""
from __future__ import annotations

from nicegui import ui

from core.describe import form_tooltip, shapeshift_summary, size_text, traversal_effects  # noqa: F401 (re-exported)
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


def rank_options(current=0) -> dict:
    """The skill-rank dropdown's choices (value -> label): -1 to 2 with half proficiency, plus the
    current rank if it's something else (a 3 from an imported character)."""
    from core.validation import SKILL_RANK_NAMES, skill_rank_text
    options = {rank: f"{skill_rank_text(rank)} {name}" for rank, name in SKILL_RANK_NAMES.items()}
    if current not in options:
        options[current] = skill_rank_text(current)
    return options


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
    lore = species.lore()
    if species.intro():
        ui.label(species.intro()).style("color: #4488cc; font-size: 11px; font-weight: bold;")
    if lore:
        ui.label(lore).style(
            "color: #777; font-size: 11px; white-space: pre-wrap; max-height: 160px; overflow-y: auto;"
            "border-left: 2px solid #2a2a2a; padding-left: 8px; margin: 4px 0 8px;"
        )
