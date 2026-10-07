"""
Species — see the lore files in the project's species/ folder (one markdown file per species)
and BATTLE_RULES.md's "Species" section. There are no classes in this game: what a character can
do is determined by its **primary species**. A character may also have a **secondary species**
(cross-species children exist and are common) but that is lineage only — it never grants or
removes abilities. A primary species that isn't registered here is just a plain creature (a wolf,
a goblin) with no species rules at all.

A "form" is an attack form (core.attack_forms.AttackForm); an "element" is one of constants.ALL_ELEMENTS.
They are separate things: each species can know only so many elements (`max_elements`), and uses
them to imbue its forms. Where a species' forms come from is its `form_pool`.

Everything marked PLACEHOLDER below is a stand-in for numbers/lists that haven't been decided yet —
edit the tables and everything built on them follows; nothing else hard-codes their contents.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from core.constants import ALL_ELEMENTS

# Every element a character can "know" — BASIC is always available and never counts.
KNOWABLE_ELEMENTS: tuple[str, ...] = tuple(e for e in ALL_ELEMENTS if e != "BASIC")

# ── Constant tables (a form is built from its entry: description, range, bonus, ...) ───────────

# Necrowitch weapons: they pull any physical weapon out of their back, but only the ones listed
# here. PLACEHOLDER balance — the names are the point, the numbers are a first guess.
WEAPONS: dict[str, dict] = {
    "Dagger":     dict(description="A short blade, quick and precise.",        range=1, bonus=2,  damage_multiplier=0.75),
    "Sword":      dict(description="The standard blade.",                      range=1, bonus=1,  damage_multiplier=1.0),
    "Greatsword": dict(description="A huge two-handed blade.",                 range=1, bonus=0,  damage_multiplier=1.5),
    "Axe":        dict(description="A heavy chopping weapon.",                 range=1, bonus=0,  damage_multiplier=1.25),
    "Battleaxe":  dict(description="A two-handed axe that hits hard.",         range=1, bonus=-1, damage_multiplier=1.75),
    "Mace":       dict(description="A flanged club.",                          range=1, bonus=0,  damage_multiplier=1.1),
    "Warhammer":  dict(description="A crushing hammer.",                       range=1, bonus=-1, damage_multiplier=1.6),
    "Spear":      dict(description="A long thrusting weapon.",                 range=2, bonus=0,  damage_multiplier=1.0),
    "Halberd":    dict(description="A spear with an axe blade.",               range=2, bonus=-1, damage_multiplier=1.4),
    "Whip":       dict(description="Long reach, light damage.",                range=3, bonus=1,  damage_multiplier=0.7),
    "Bow":        dict(description="A ranged weapon.",                         range=6, bonus=0,  damage_multiplier=1.0),
    "Crossbow":   dict(description="A slower, harder-hitting ranged weapon.",  range=5, bonus=1,  damage_multiplier=1.3),
}

# Origin forms: PLACEHOLDER list — what an Origin's forms of magic really are is still being worked out.
# Form types can either be TRAVERSAL or BATTLE
# TRAVERSAL forms (even in battle) are used to move around the world, not to fight.  BATTLE forms are used to fight.
ORIGIN_FORMS: dict[str, dict] = {
    "FLYING HUMAN": dict(type="TRAVERSAL", description="Use of which allows the origin to fly.", range=1, bonus=0, damage_multiplier=1.0),
    "Origin Form B": dict(type="TRAVERSAL", description="PLACEHOLDER — to be defined.", range=1, bonus=0, damage_multiplier=1.0),
    "Origin Form C": dict(type="TRAVERSAL", description="PLACEHOLDER — to be defined.", range=1, bonus=0, damage_multiplier=1.0),
}

# Shapeshifts a Skinwalker can collect, keyed by the species of the thing killed (a Skinwalker holds
# at most one form per species). PLACEHOLDER list — the entries and what a shapeshift does in battle
# are still being worked out; for now a Skinwalker only *records* which forms it has.
SHAPESHIFTS: dict[str, dict] = {
    "Wolf":    "PLACEHOLDER — to be defined.",
    "Bear":    "PLACEHOLDER — to be defined.",
    "Eagle":   "PLACEHOLDER — to be defined.",
    "Serpent": "PLACEHOLDER — to be defined.",
    "Boar":    "PLACEHOLDER — to be defined.",
    "Stag":    "PLACEHOLDER — to be defined.",
}

FORM_POOLS: dict[str, dict[str, dict]] = {"weapons": WEAPONS, "origin": ORIGIN_FORMS}

# Dragonborn take the strengths and weaknesses of whichever element they're currently using: while
# `element` is their active element, a hit of element X against them uses ELEMENT_CHART[element][X]
# (anything not listed is normal). PLACEHOLDER chart — a cycle (fire > ice > wind > ground >
# electric > water > fire: each resists itself and what it beats, and is weak to what beats it)
# plus light/dark opposed and psychic weak to dark. BASIC isn't an element a Dragonborn can take on.
ELEMENT_CHART: dict[str, dict[str, str]] = {
    "FIRE":     {"FIRE": "resist",     "ICE": "resist",    "WATER": "weak"},
    "ICE":      {"ICE": "resist",      "WIND": "resist",    "FIRE": "weak"},
    "WIND":     {"WIND": "resist",     "GROUND": "resist",  "ICE": "weak"},
    "GROUND":   {"GROUND": "resist",   "ELECTRIC": "resist", "WIND": "weak"},
    "ELECTRIC": {"ELECTRIC": "resist", "WATER": "resist",   "GROUND": "weak"},
    "WATER":    {"WATER": "resist",    "FIRE": "resist",    "ELECTRIC": "weak"},
    "LIGHT":    {"LIGHT": "resist",    "DARK": "weak"},
    "DARK":     {"DARK": "resist",     "LIGHT": "weak"},
    "PSYCHIC":  {"PSYCHIC": "resist",  "DARK": "weak"},
}

# Necrowitches: every 25 Strength allows one more weapon, up to 8.
NECROWITCH_STRENGTH_PER_WEAPON = 25
NECROWITCH_MAX_WEAPONS = 8

# PLACEHOLDER: how many elements a (non-Dragonborn) species may know. Dragonborn know all of them.
DEFAULT_MAX_ELEMENTS = 3

# What it costs (in action points) for a Puppeteer to take over a character, unless that character
# says otherwise (DemonCharacter.control_cost). PLACEHOLDER.
DEFAULT_CONTROL_COST = 3


@dataclass(frozen=True)
class Species:
    name: str                       # how a character's species is written: "Human"
    plural: str                     # also the name of its lore file: species/Humans.md
    max_elements: int               # most elements (excluding BASIC) a character of it can know
    innate_elements: tuple = ()     # elements it always knows
    form_pool: str | None = None    # which FORM_POOLS table its forms come from, if any
    strict_forms: bool = False      # every known form must come from that pool
    max_forms: Callable[[int], int] | None = None   # forms allowed, given the character's strength
    requires_secondary: bool = False
    takes_active_element: bool = False   # Dragonborn: affinities follow the element in use
    can_puppeteer: bool = False          # may take over opponents' turns (Battle.take_control)
    collects_shapeshifts: bool = False   # Skinwalker: killing something can grant its form
    summary: str = ""

    def lore(self) -> str:
        """The species' lore text, straight from its markdown file ("" if the file is missing)."""
        try:
            return (_LORE_DIR / f"{self.plural}.md").read_text(encoding="utf-8").strip()
        except OSError:
            return ""


_LORE_DIR = Path(__file__).parent.parent.parent / "species"

SPECIES: dict[str, Species] = {s.name: s for s in (
    Species(
        "Human", "Humans", DEFAULT_MAX_ELEMENTS, form_pool="weapons",
        summary="No innate magic, but learns weapon forms and elements.",
    ),
    Species(
        "Dragonborn", "Dragonborn", len(KNOWABLE_ELEMENTS), innate_elements=KNOWABLE_ELEMENTS,
        takes_active_element=True,
        summary="Knows every element, and takes on the strengths and weaknesses of the element in use.",
    ),
    Species(
        "Necrowitch", "Necrowitches", DEFAULT_MAX_ELEMENTS, form_pool="weapons", strict_forms=True,
        max_forms=lambda strength: min(NECROWITCH_MAX_WEAPONS, int(strength) // NECROWITCH_STRENGTH_PER_WEAPON),
        requires_secondary=True,
        summary="Pulls weapons from its back (one per 25 Strength, max 8); always cross-species.",
    ),
    Species(
        "Origin", "Origins", DEFAULT_MAX_ELEMENTS, form_pool="origin",
        summary="Switches between the forms of magic it has mastered.",
    ),
    Species(
        "Puppeteer", "Puppeteers", DEFAULT_MAX_ELEMENTS, can_puppeteer=True,
        summary="Can spend a full action to take over an opponent's turn.",
    ),
    Species(
        "Skinwalker", "Skinwalkers", DEFAULT_MAX_ELEMENTS, collects_shapeshifts=True,
        summary="Gains a shapeshift form (one per species) from what it kills.",
    ),
)}


def find_species(name: str | None) -> Species | None:
    """The registered Species that `name` refers to (its singular or plural name, any case), or
    None for anything else — an unregistered primary species is just a plain creature."""
    if not name:
        return None
    wanted = name.strip().lower()
    for species in SPECIES.values():
        if wanted in (species.name.lower(), species.plural.lower()):
            return species
    return None


def canonical_species_name(name: str | None) -> str:
    """The registered spelling of `name` if it is a registered species ("humans" -> "Human"),
    otherwise `name` unchanged (stripped)."""
    species = find_species(name)
    return species.name if species else (name or "").strip()


def canonical_shapeshift(name: str) -> str | None:
    """The SHAPESHIFTS key that `name` matches (any case), or None."""
    wanted = (name or "").strip().lower()
    return next((key for key in SHAPESHIFTS if key.lower() == wanted), None)
