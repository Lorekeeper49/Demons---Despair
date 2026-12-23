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
from typing import Callable

from core.constants import ALL_ELEMENTS
from core.paths import data_path

# Every element a character can "know" — BASIC is always available and never counts.
KNOWABLE_ELEMENTS: tuple[str, ...] = tuple(e for e in ALL_ELEMENTS if e != "BASIC")

# ── Constant tables ──────────────────────────────────────────────────────────────────────────────
# (Attack forms and origin forms aren't tables here: they're JSON files in the project's forms/
# folder, loaded by core/attack_forms.py into ATTACK_FORM_POOL and ORIGIN_FORM_POOL.)

# (Skinwalker shapeshifts aren't a table here either: they're JSON files in the project's
# shapeshifts/ folder, loaded by core/shapeshifts.py into SHAPESHIFT_POOL.)

# Species a Skinwalker can never take the form of, however it kills one (any case; checked by
# core.shapeshifts.canonical_shapeshift before the pool is). Starts with the game's own species — only
# animals and mythical creatures are shapeshifts — and is the place to add any in-universe species
# that should never give one.
UNSHAPESHIFTABLE_SPECIES: tuple[str, ...] = (
    "Human", "Dragonborn", "Necrowitch", "Origin", "Puppeteer", "Skinwalker", "Demon",
)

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

# The Charisma roll a Puppeteer has to meet to take over a character, unless that character says
# otherwise (DemonCharacter.puppet_difficulty). PLACEHOLDER (a medium difficulty).
DEFAULT_PUPPET_DIFFICULTY = 10


@dataclass(frozen=True)
class Species:
    name: str                       # how a character's species is written: "Human"
    plural: str                     # also the name of its lore file: species/Humans.md
    max_elements: int               # most elements (excluding BASIC) a character of it can know
    innate_elements: tuple = ()     # elements it always knows
    form_pool: str | None = None    # which pool its forms come from: "weapons" (ATTACK_FORM_POOL) or "origin" (ORIGIN_FORM_POOL)
    strict_forms: bool = False      # every known form must come from that pool
    max_forms: Callable[[int], int] | None = None   # forms allowed, given the character's strength
    requires_secondary: bool = False
    takes_active_element: bool = False   # Dragonborn: affinities follow the element used last in a turn
    takes_traversal_affinities: bool = False  # Origin: affinities follow the traversal form a turn ends in
    can_puppeteer: bool = False          # may take over opponents' turns (Battle.take_control)
    collects_shapeshifts: bool = False   # Skinwalker: killing something can grant its form
    cpu_only: bool = False               # Demon: only a CPU enemy or CPU ally can be one
    exclusive_actions: bool = False      # Demon: only Actions whose can_equip names it (never the shared ones)
    uses_demon_types: bool = False       # Demon: its two attacks come from its demon type (core/demons.py)
    summary: str = ""

    def intro(self) -> str:
        """The summary to show above lore(): "" when the lore opens with that same text (it would be
        on screen twice)."""
        def opening(text: str) -> str:
            return " ".join(text.split())[:80]
        return "" if self.summary and opening(self.lore()) == opening(self.summary) else self.summary

    def lore(self) -> str:
        """The species' lore text, straight from its markdown file ("" if the file is missing)."""
        try:
            return (_LORE_DIR / f"{self.plural}.md").read_text(encoding="utf-8").strip()
        except OSError:
            return ""


_LORE_DIR = data_path("species")

SPECIES: dict[str, Species] = {s.name: s for s in (
    Species(
        "Human", "Humans", DEFAULT_MAX_ELEMENTS, form_pool="weapons",
        summary="""The general and most prominent species needed to be taught how to fight, humans are popular species and tend to not learn the dangers of the world around them.  Around 40% of them don't even learn that magic exists until they are old enough to fight using it, and 50% know about it their whole lives though 30% (15% of the whole population) of that 50% are told bad things about it, mainly by conspiracy theorists.  They've mostly been gaslighted, but if done right, their minds can be corrected.
They don't possess magic, but can learn any form of magic that isn't directed acquired via inheritance (the form that is being used in this story in particular is the only one player characters purely of this species will be allowed to use).  They are not strong at all and really should be extinct, but they have been saved multiple times and will never be able to pay back such a debt, so they are still thriving to this day.""",
    ),
    Species(
        "Dragonborn", "Dragonborn", len(KNOWABLE_ELEMENTS), innate_elements=KNOWABLE_ELEMENTS,
        takes_active_element=True,
        summary="""Born from the extinct species of dragon, dragonborn are few and far between and because of this, they are treated like they must be protected at all costs even though they can perfectly handle themselves on their own.  
Dragonborn possess magic of all elemental kinds and take the strength and weakness properties of the element they're currently using.  With this in mind, their power is very strong but also very weak at the same time.
They are very delicate creatures but are quickly growing in population.  Maybe we'll see them become a much more prominent species in the near future.

Do be aware, pure dragonborn have been dying out and it's mainly a mixed species, some believe that pure dragonborn don't exist anymore.  Just like the breeds of many animals out there.  Because of this, the main way to tell if someone is dragonborn is to look at their skin for dragon scales, that will be a definitive sign of their species.  It may be difficult to find the scales, a cause of the common cross species reproduction.  But rest assured, they still possess all abilities they're supposed to.""",
    ),
    Species(
        "Necrowitch", "Necrowitches", DEFAULT_MAX_ELEMENTS, form_pool="weapons", strict_forms=True,
        max_forms=lambda strength: min(NECROWITCH_MAX_WEAPONS, int(strength) // NECROWITCH_STRENGTH_PER_WEAPON),
        requires_secondary=True,
        summary="""The most feared species for no good reason, necrowitches are the rulers and protectors of the whole planet, they are literally the government incarnate.  It is the main reason why people fear them because of conspiracy theories and I don't think I need to say anything else beyond that.
Necrowitches don't possess magic, they teach it (don't ask how they can).  The main way they fight is to pull weapons out of their skin attached clothes and use those as a means to attack (one per 25 Strength, max 8).  They possess any and all physical weapons known to mankind, including, but not limited to, swords, axes, bows, spears, and many more.  They don't have magic related to death.  Really, the only reason they have their name is because they are an undead species.  One that can reproduce.
Necrowitches tend to not where actual clothes, they have black volcanic rocks all over their torso and upper legs, replacing the flesh in those areas.  Not only that, all the weapons that are available for use protrude out the back of their clothes waiting to be pulled out for fighting.  No matter what, they are always ready.
One last detail to mention, for reasons that are not understood to this day, necrowitches can not give birth to males (they would be "necrowizards" anyway), for this reason, every single necrowitch is female and cross species since they have to breed with a male from another species.  This issue is still being studied and is a complaint among many of the population.
These women are fierce, but they mean well.""",
    ),
    Species(
        "Origin", "Origins", DEFAULT_MAX_ELEMENTS, form_pool="origin", takes_traversal_affinities=True,
        summary="""Named after the magic they possess, origins come from the layer of origin.  Origin itself is a type of magic, it was given that name because it was the first instance of magic ever recorded in history and it is believed that every other type of magic came from that.  
They possess the ability to switch between any and all forms of magic that exist and that they have mastered.  They must have mastered the form in question before being able to use it properly (part of the reason why I don't let you use every single one of them in this besides balancing reasons).  They are the strongest species in the world, but it takes a lot of work to reach that strength.   There is no recorded case in history of one having mastered every single type of magic to this day.  Who knows if that will ever happen!
Origins look like humans, but their main difference is the skin color being able to be any plain color on the spectrum.  That skin color is determined at childbirth and can not be changed unless done through medical procedures voluntarily.  This defining feature however has left them divided rather than assorted.""",
    ),
    Species(
        "Puppeteer", "Puppeteers", DEFAULT_MAX_ELEMENTS, form_pool="weapons", can_puppeteer=True,
        summary="""Considered to be one of the creepiest species around, puppeteers have no discernable form unless they're born as a cross-species.  Seriously, pure born puppeteers are just black smoky figures with glowing eyes.  That's one of the two reason why people are scared of them, the other reason less so but it refers to their powers.
Puppeteers have this unique ability to take control of anything that even remotely looks like a living thing (minus plants).  They can take control of anything from dolls, figurines to full on adult animals, some can even take control of giant humanoid statues, but that takes a lot of concentration and tends to take a lot out of puppeteers doing it solo, it's a lot easier to do it if there's a whole group them working together.
Puppeteers like working together to control things that take the figure of a living things, and sometimes they use it as a sort of mind control to manipulate people into doing things they want them to do.
Most are criminals, some are good chaos controllers.""",
    ),
    Species(
        "Skinwalker", "Skinwalkers", DEFAULT_MAX_ELEMENTS, collects_shapeshifts=True,
        summary="Mostly dangerous but somewhat friendly, skinwalkers are an interesting bunch that often don't know they are one until they kill something.  See, killing something is very rewarding for a skinwalker because it then grants them the ability to shapeshift into that thing that they killed, no matter what it is, this grants them incredible fighting and movement capabilities and allows them to be pretty much anything they want.  There is one rule with the forms however, each skinwalker can only have one form of each species, if they try to have multiple forms of the same species, it simply won't work and the previous form won't even get replaced either, they just the first one they killed in a very visible cage on their chest.  Yes, all the forms a skinwalker has can be viewed by looking at their chest where you see all the forms rummaging around like prisoners trapped inside cages they can never leave.",
    ),
    Species(
        "Demon", "Demons", DEFAULT_MAX_ELEMENTS, cpu_only=True, exclusive_actions=True, uses_demon_types=True,
        summary="PLACEHOLDER. Demons are only ever CPU enemies or CPU allies. Each is one of the demon "
                "types (the demons/ folder), which gives it exactly two attacks: a light one that uses one "
                "attack and a strong one that uses two, plus its size, stats, skills, elements and Actions "
                "(Demon-only ones, which no other species can learn). Demons don't level up.",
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


def can_equip_matches(can_equip: list[str], species: list[str]) -> bool:
    """Whether something with this `can_equip` list (an Action, an attack form...) can be equipped
    by at least one of `species` — names in any spelling ("humans" matches "Human"). An empty
    `can_equip` means every species can."""
    if not can_equip:
        return True
    allowed = {canonical_species_name(s).lower() for s in can_equip}
    return any(canonical_species_name(s).lower() in allowed for s in species)
