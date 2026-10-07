import re
import random
import actions

from nicegui import ui, app, Client
from core.constants import ABILITY_SCORES, ALL_SKILLS, BATTLE_STATS, CHARACTER_SHEET_TABS, SKILL_ABILITIES
from core.species import (
    DEFAULT_CONTROL_COST, ELEMENT_CHART, FORM_POOLS, KNOWABLE_ELEMENTS, SHAPESHIFTS,
    Species, canonical_shapeshift, canonical_species_name, find_species,
)
from core.store import characters, save_characters
import asyncio

#TODO: move all the classes to separate files for each class, making a constant dict[str, cls] for their pools, then import them here
class AttackForm:
    """A known weapon/attack form — see BATTLE_RULES.md. range == 1 means melee."""

    def __init__(
        self,
        name: str,
        description: str,
        range: int = 1,
        bonus: int = 0,
        damage_multiplier: float = 1.0,
        heal_multiplier: float = 1.0,
        cost: int = 1,
    ):
        self.name = name
        self.description = description
        self.range = range
        self.bonus = bonus
        self.damage_multiplier = damage_multiplier
        self.heal_multiplier = heal_multiplier
        self.cost = cost  # attacks-for-the-turn a single use spends

    @property
    def is_melee(self) -> bool:
        return self.range == 1

    def __iter__(self):
        yield from vars(self).items()

class SoulAttachment:
    def __init__(
        self,
        name: str,
        description: str,
        can_be_on: list[str] = None,
        stat_buffs: dict = None,
        **stat_buff_kwargs,
    ):
        self.name = name
        self.description = description
        self.can_be_on = can_be_on or ["head", "chest", "arms", "legs", "feet", "hands"]
        # Buffs can be given as a `stat_buffs` dict (what __iter__ exports, so it round-trips)
        # or as plain keyword arguments, e.g. SoulAttachment("Ring", "...", strength=2).
        self.stat_buffs = {**(stat_buffs or {}), **stat_buff_kwargs}

    def __iter__(self):
        yield from vars(self).items()


class Item:
    """A consumable. See BATTLE_RULES.md — an item can cure ailments, inflict ailments,
    and/or buff or debuff a stat for a number of turns; any of these may be empty."""

    def __init__(
        self,
        name: str,
        description: str,
        value: int,
        cures: list[str] = None,
        inflicts: list[tuple] = None,          # [(ailment, turns), ...]
        stat_modifiers: list[tuple] = None,     # [(stat, amount, turns), ...]
    ):
        self.name = name
        self.description = description
        self.value = value
        self.cures = list(cures or [])
        self.inflicts = [tuple(i) for i in (inflicts or [])]
        self.stat_modifiers = [tuple(s) for s in (stat_modifiers or [])]

    def __iter__(self):
        yield from vars(self).items()

# This is the marker for where the classes end

def _stat_attr(stat: str) -> str:
    """The attribute that holds a stat's value. The `health` stat lives in `max_health`,
    because `health` itself is the character's current HP."""
    if stat not in ABILITY_SCORES and stat not in BATTLE_STATS:
        raise ValueError(f"unknown stat: {stat!r}")
    return "max_health" if stat == "health" else stat


def _normalize_skills(raw, *, strict: bool) -> dict:
    """Every character carries every skill (rank 0 = untrained), so a skill bonus can be
    computed for anyone. `raw` is skill -> rank multiplier, or (older saves) a bare list of
    proficient skill names, each meaning rank 1. "Arcana" is accepted as the old spelling of
    "Ethereal". An unknown skill name raises if `strict`, and is dropped otherwise (so an old
    save can still load)."""
    if raw is None:
        raw = {}
    elif not isinstance(raw, dict):
        raw = {skill: 1 for skill in raw}
    skills = {skill: 0 for skill in ALL_SKILLS}
    for skill, rank in raw.items():
        skill = "Ethereal" if skill == "Arcana" else skill
        if skill not in skills:
            if strict:
                raise ValueError(f"unknown skill: {skill!r}")
            continue
        skills[skill] = rank
    return skills


def _default_file_id(names: dict) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", names.get("English", "character").lower().replace(" ", "_"))


def _normalize_elements(elements) -> list[str]:
    """known_elements as a clean list: no duplicates, no BASIC (always available, never "known"),
    and every name a real element."""
    cleaned = [e for e in dict.fromkeys(elements or []) if e != "BASIC"]
    unknown = [e for e in cleaned if e not in KNOWABLE_ELEMENTS]
    if unknown:
        raise ValueError(f"unknown element(s): {', '.join(map(str, unknown))}")
    return cleaned


def form_from_pool(pool: str, name: str) -> "AttackForm":
    """A fresh AttackForm built from an entry of one of core.species.FORM_POOLS."""
    return AttackForm(name, **FORM_POOLS[pool][name])


def _base_state_defaults() -> dict:
    """What __setstate__ back-fills for a save written before a field existed. A function (not
    a constant) so each unpickled character gets its own fresh lists/sets."""
    return {
        "image": None, "icon": None, "theme_song": None,
        "vigor": 10, "vigor_exp": 0, "speed_exp": 0,
        "initiative_bonus": 0, "attack_limit": 1, "credits": 0,
        "known_forms": [], "known_elements": [], "element_affinities": {},
        "actions": [], "locker": [], "attachments": {}, "locked_tabs": [],
        "action_points": 0, "action_meter": 0.0, "attacks_remaining": 0, "guarding": False,
        "ailments": [], "stat_modifiers": [], "discovered_elements": set(), "taunted_by": None,
        "secondary_species": None, "shapeshift_forms": [], "control_cost": DEFAULT_CONTROL_COST,
        "active_element": None, "controlled_by": None,
    }


class DemonCharacter:
    """
    A character in the game — by itself, a **player-controlled member of the party**. The
    other four kinds are subclasses, and differ only in which side they fight for and who
    makes their decisions:

        class           side     decisions made by
        DemonCharacter  party    the player            (rolls its own dice in a dialog)
        DemonAlly       party    the DM                (DM rolls via the same dialog)
        DemonEnemy      enemy    the DM
        CPUEnemy        enemy    the CPU (core.battle's AI, at a difficulty `CPU_diff`)
        CPUAlly         party    the CPU               (a CPUEnemy that fights for the party)

    Ask a character which side it's on with `.ally` and who controls it with `.is_cpu` /
    `.controller` — never with isinstance(): CPUAlly really is a DemonEnemy (and a CPUEnemy)
    by inheritance, yet fights for the party.

    Stats come in two groups. The **ability scores** (vigor, dexterity, constitution,
    intelligence, wisdom, charisma — DnD's six, with Strength renamed Vigor) are for
    roleplay, and every one of the skills in constants.ALL_SKILLS is based on one of them.
    The **battle stats** (health, strength, defense, speed, technique, support) drive combat —
    see BATTLE_RULES.md. `health` the *stat* is stored as `max_health`; `health` the
    *attribute* is current HP, always kept within 0..max_health. Every stat has a matching
    `<stat>_exp` for `increase_stat`.

    There are no classes: what a character can do comes from its **primary species** (`species`,
    required — see core/species.py and BATTLE_RULES.md's "Species" section). `secondary_species`
    is optional lineage (cross-species children are common) and never changes abilities. A
    primary species that isn't registered is a plain creature with no species rules.

    Persistence: constructing a character registers it in core.store.characters and saves, and
    assigning any attribute saves (`__setattr__`) — so everything permanent (HP, stats, locker,
    credits, ...) autosaves just by being assigned. Battle-transient fields (action_points,
    action_meter, attacks_remaining, guarding, ailments, stat_modifiers, discovered_elements,
    taunted_by, active_element, controlled_by) are set with object.__setattr__ by core.battle to
    skip that save, and are left out of to_dict(). `__setstate__` upgrades older saves — see there.
    """

    _IS_ALLY = True
    _CONTROLLER = "player"                  # "player" | "dm" | "cpu"
    _ROLE = "Player character"              # human-readable, for UIs
    _STATE_DEFAULTS: dict = {}              # this class's own fields, for __setstate__ to back-fill

    def __init__(
        self,
        names: dict[str, str],
        species: str,
        background: str = "",
        appearance: str = "",
        *,
        secondary_species: str = None,
        # battle stats — `health` is the max-health stat; `current_health` defaults to full
        health: int,
        strength: int,
        defense: int,
        speed: float,
        technique: int,
        support: int,
        current_health: int = None,
        # ability scores (roleplay)
        vigor: int = 10,
        dexterity: int = 10,
        constitution: int = 10,
        intelligence: int = 10,
        wisdom: int = 10,
        charisma: int = 10,
        health_exp: int = 0,
        strength_exp: int = 0,
        defense_exp: int = 0,
        speed_exp: int = 0,
        technique_exp: int = 0,
        support_exp: int = 0,
        vigor_exp: int = 0,
        dexterity_exp: int = 0,
        constitution_exp: int = 0,
        intelligence_exp: int = 0,
        wisdom_exp: int = 0,
        charisma_exp: int = 0,
        # skills: skill -> rank multiplier (see _normalize_skills); `proficiency_bonus` is the
        # per-rank amount a skill bonus gets added
        proficencies: dict[str, float] = None,
        proficiency_bonus: int = 2,
        # battle configuration
        initiative_bonus: int = 0,
        attack_limit: int = 1,
        known_forms: list = None,
        known_elements: list = None,
        element_affinities: dict = None,
        actions: list = None,
        locker: list = None,
        attachments: dict = None,
        credits: int = 0,
        shapeshift_forms: list = None,          # Skinwalkers only: forms gained from kills
        control_cost: int | None = DEFAULT_CONTROL_COST,  # AP for a Puppeteer to take this over; None = can't be
        # presentation / identity
        image: str = None,
        icon: str = None,
        theme_song=None,
        file_id: str = None,
    ):
        # Use object.__setattr__ during __init__ to avoid triggering a save on every assignment
        def _set(name, value):
            object.__setattr__(self, name, value)

        if not (species or "").strip():
            raise ValueError("a primary species is required")
        primary_species = find_species(species)
        known_elements = _normalize_elements(known_elements)
        if primary_species and primary_species.innate_elements:
            # e.g. Dragonborn always know every element, whatever was passed in.
            known_elements = [e for e in KNOWABLE_ELEMENTS if e in primary_species.innate_elements or e in known_elements]

        _set("names", dict(names))
        _set("file_id", file_id or _default_file_id(names))
        _set("species", canonical_species_name(species))
        _set("secondary_species", canonical_species_name(secondary_species) or None)
        _set("background", background)
        _set("appearance", appearance)
        _set("image", image)
        _set("icon", icon)
        _set("theme_song", theme_song)

        _set("max_health", health)
        _set("health", health if current_health is None else current_health)  # clamped by the property
        for stat, value in (("strength", strength), ("defense", defense), ("speed", speed),
                            ("technique", technique), ("support", support),
                            ("vigor", vigor), ("dexterity", dexterity), ("constitution", constitution),
                            ("intelligence", intelligence), ("wisdom", wisdom), ("charisma", charisma)):
            _set(stat, value)
        for stat, value in (("health", health_exp), ("strength", strength_exp), ("defense", defense_exp),
                            ("speed", speed_exp), ("technique", technique_exp), ("support", support_exp),
                            ("vigor", vigor_exp), ("dexterity", dexterity_exp),
                            ("constitution", constitution_exp), ("intelligence", intelligence_exp),
                            ("wisdom", wisdom_exp), ("charisma", charisma_exp)):
            _set(f"{stat}_exp", value)

        _set("proficencies", _normalize_skills(proficencies, strict=True))
        _set("proficency_bonus", proficiency_bonus)

        _set("initiative_bonus", initiative_bonus)
        _set("attack_limit", attack_limit)
        _set("known_forms", [AttackForm(**f) if isinstance(f, dict) else f for f in (known_forms or [])])
        _set("known_elements", known_elements)
        _set("element_affinities", dict(element_affinities or {}))
        _set("actions", [Action(**a) if isinstance(a, dict) else a for a in (actions or [])])
        _set("locker", [Item(**i) if isinstance(i, dict) else i for i in (locker or [])])
        _set("attachments", {slot: SoulAttachment(**a) if isinstance(a, dict) else a
                             for slot, a in (attachments or {}).items()})
        _set("credits", credits)
        _set("control_cost", control_cost)
        forms = []
        for form in shapeshift_forms or []:
            key = canonical_shapeshift(form)
            if key is None:
                raise ValueError(f"unknown shapeshift: {form!r}")
            if key not in forms:
                forms.append(key)
        _set("shapeshift_forms", forms)

        # Battle-transient state — reset by core.battle.Battle at the start of each battle,
        # never exported (see to_dict).
        _set("action_points", 0)
        _set("action_meter", 0.0)
        _set("attacks_remaining", 0)
        _set("guarding", False)
        _set("ailments", [])          # [(name, turns_remaining), ...]
        _set("stat_modifiers", [])    # [(stat, amount, turns_remaining), ...]
        _set("discovered_elements", set())  # elements this character has been hit with, this battle
        _set("taunted_by", None)      # DemonCharacter this one is forced to target, while TAUNTED
        _set("active_element", None)  # Dragonborn: the element whose affinities they currently have
        _set("controlled_by", None)   # Puppeteer that has taken over this character's next turn

        _set("locked_tabs", [])       # sheet tabs the DM has locked, see set_tab_locked; saved but not exported

        self._check_species_rules()  # raises before the character is registered anywhere

        characters.append(self)
        save_characters()

    # ── Side & control ─────────────────────────────────────────────────────────

    @property
    def ally(self) -> bool:
        """True if this character fights for the party, False if against it. Fixed by the
        character's class — there is no setting for it."""
        return self._IS_ALLY

    @property
    def controller(self) -> str:
        """Who makes this character's decisions: "player", "dm" or "cpu"."""
        return self._CONTROLLER

    @property
    def role(self) -> str:
        """A human-readable name for this kind of character, e.g. "CPU enemy"."""
        return self._ROLE

    @property
    def is_cpu(self) -> bool:
        """Whether core.battle plays this character's turns automatically (and prompt_roll
        rolls its dice off the RNG instead of opening a dialog)."""
        return self._CONTROLLER == "cpu"

    # ── Current HP ─────────────────────────────────────────────────────────────

    @property
    def health(self) -> int:
        return self.__dict__["health"]

    @health.setter
    def health(self, value) -> None:
        self.__dict__["health"] = max(0, min(value, self.max_health))

    @property
    def evasion_class(self) -> int:
        """The number an attacker's d20 has to beat to hit this character: its (battle)
        Dexterity. Guarding's drop to 0 is applied by core.battle, not here."""
        return self.battle_stat("dexterity")

    def __setattr__(self, name, value):
        object.__setattr__(self, name, value)
        save_characters()

    # ── Persistence ────────────────────────────────────────────────────────────

    def __setstate__(self, state: dict) -> None:
        """
        Pickle restores an instance's __dict__ directly, bypassing __init__ entirely — so a
        save written by an older version of this class comes back without whatever fields were
        added since, and with whatever it used to have that's gone now. Bring it up to date
        here, using object.__setattr__ / the dict directly (never a save: this runs while
        core.store is mid-load).
        """
        object.__setattr__(self, "__dict__", state)

        # An older DemonEnemy was always CPU-controlled; that's CPUEnemy now.
        if type(self) is DemonEnemy and "CPU_diff" in state:
            object.__setattr__(self, "__class__", CPUEnemy)

        for klass in reversed(type(self).__mro__):
            for key, default in klass.__dict__.get("_STATE_DEFAULTS", {}).items():
                state.setdefault(key, default)
        for key, default in _base_state_defaults().items():
            state.setdefault(key, default)
        state.setdefault("file_id", _default_file_id(state.get("names", {})))

        state["species"] = canonical_species_name(state.get("species"))  # "humans" -> "Human"
        state["secondary_species"] = canonical_species_name(state.get("secondary_species")) or None
        state["proficencies"] = _normalize_skills(state.get("proficencies"), strict=False)
        state["health"] = max(0, min(state["health"], state["max_health"]))
        # Used to be stored fields; now derived (see the `ally` and `evasion_class` properties).
        state.pop("ally", None)
        state.pop("evasion_class", None)

    def to_dict(self) -> dict:
        """Everything permanent about this character, as plain JSON-able data; feed it back
        through character_from_dict() to get an equivalent character."""
        data = {
            "type": type(self).__name__,
            "names": dict(self.names), "file_id": self.file_id,
            "species": self.species, "secondary_species": self.secondary_species,
            "background": self.background, "appearance": self.appearance,
            "image": self.image, "icon": self.icon, "theme_song": self.theme_song,
            "health": self.max_health, "current_health": self.health,
            "proficencies": dict(self.proficencies), "proficiency_bonus": self.proficency_bonus,
            "initiative_bonus": self.initiative_bonus, "attack_limit": self.attack_limit,
            "known_forms": [dict(f) for f in self.known_forms],
            "known_elements": list(self.known_elements),
            "element_affinities": dict(self.element_affinities),
            "actions": [dict(a) for a in self.actions],
            "locker": [dict(i) for i in self.locker],
            "attachments": {slot: dict(a) for slot, a in self.attachments.items()},
            "credits": self.credits,
            "shapeshift_forms": list(self.shapeshift_forms), "control_cost": self.control_cost,
        }
        for stat in ABILITY_SCORES + BATTLE_STATS:
            if stat != "health":
                data[stat] = getattr(self, stat)
            data[f"{stat}_exp"] = getattr(self, f"{stat}_exp")
        data.update(self._extra_export())
        return data

    def _extra_export(self) -> dict:
        """What a subclass adds to to_dict() beyond the shared fields."""
        return {}

    def __iter__(self):
        yield from self.to_dict().items()

    # ── Species ────────────────────────────────────────────────────────────────

    @property
    def species_data(self) -> Species | None:
        """The registered Species this character's *primary* species is (None for a plain
        creature). Only the primary species gives abilities."""
        return find_species(self.species)

    @property
    def max_known_elements(self) -> int | None:
        """How many elements this character can know (None = no limit, for an unregistered species)."""
        species = self.species_data
        return species.max_elements if species else None

    @property
    def form_limit(self) -> int | None:
        """How many forms this character's species allows it, given its current Strength (None =
        no limit). Necrowitches: one weapon per 25 Strength, at most 8."""
        species = self.species_data
        return species.max_forms(self.strength) if species and species.max_forms else None

    def _check_species_rules(self) -> None:
        """Raise ValueError if this character breaks its species' rules. Only run on creation:
        an existing save is never rejected for them."""
        if self.secondary_species and self.secondary_species.lower() == self.species.lower():
            raise ValueError("the secondary species must differ from the primary species")
        species = self.species_data
        if species is None:
            return
        if species.requires_secondary and not self.secondary_species:
            raise ValueError(f"every {species.name} is cross-species: a secondary species is required")
        if len(self.known_elements) > species.max_elements:
            raise ValueError(f"a {species.name} can know at most {species.max_elements} element(s)")
        if species.strict_forms:
            pool = FORM_POOLS[species.form_pool]
            bad = [f.name for f in self.known_forms if f.name not in pool]
            if bad:
                raise ValueError(f"a {species.name}'s forms must come from the {species.form_pool} table: {', '.join(bad)}")
        limit = self.form_limit
        if limit is not None and len(self.known_forms) > limit:
            raise ValueError(f"a {species.name} with {self.strength} strength can have at most {limit} form(s)")
        if self.shapeshift_forms and not species.collects_shapeshifts:
            raise ValueError(f"only a Skinwalker can have shapeshift forms, not a {species.name}")

    def set_known_elements(self, elements) -> None:
        """Replace the elements this character knows, within what its species allows."""
        elements = _normalize_elements(elements)
        species = self.species_data
        if species and species.innate_elements and set(elements) != set(species.innate_elements):
            raise ValueError(f"a {species.name} always knows every element")
        if species and len(elements) > species.max_elements:
            raise ValueError(f"a {species.name} can know at most {species.max_elements} element(s)")
        self.known_elements = elements

    def learn_form(self, name: str) -> None:
        """Add a form from this character's species' form table (e.g. a Necrowitch's weapon).
        Does nothing if it already has it; raises if the species has no such table, the form isn't
        in it, or the species' form limit is already reached."""
        species = self.species_data
        if not (species and species.form_pool):
            raise ValueError("this character's species has no form table")
        if name not in FORM_POOLS[species.form_pool]:
            raise ValueError(f"{name!r} isn't in the {species.form_pool} table")
        if any(f.name == name for f in self.known_forms):
            return
        limit = self.form_limit
        if limit is not None and len(self.known_forms) >= limit:
            raise ValueError(f"a {species.name} with {self.strength} strength can have at most {limit} form(s)")
        self.known_forms = [*self.known_forms, form_from_pool(species.form_pool, name)]

    def forget_form(self, name: str) -> None:
        self.known_forms = [f for f in self.known_forms if f.name != name]

    def learn_shapeshift(self, species_name: str) -> bool:
        """Skinwalkers: gain the shapeshift form of `species_name` (a SHAPESHIFTS key, any case).
        A Skinwalker has at most one form per species, so a repeat does nothing — the first one
        stays. Returns whether a new form was gained (False too for anyone who isn't a
        Skinwalker, or a species with no entry in SHAPESHIFTS)."""
        species = self.species_data
        key = canonical_shapeshift(species_name)
        if not (species and species.collects_shapeshifts) or key is None or key in self.shapeshift_forms:
            return False
        self.shapeshift_forms = [*self.shapeshift_forms, key]
        return True

    def forget_shapeshift(self, species_name: str) -> None:
        self.shapeshift_forms = [f for f in self.shapeshift_forms if f.lower() != species_name.strip().lower()]

    def affinity_to(self, element: str) -> str:
        """How this character reacts to being hit by `element`: its own `element_affinities` —
        except a Dragonborn, who takes on the strengths and weaknesses of the element it's
        currently using (`active_element`, see core.species.ELEMENT_CHART) instead."""
        species = self.species_data
        if species and species.takes_active_element and self.active_element:
            return ELEMENT_CHART.get(self.active_element, {}).get(element, "normal")
        return self.element_affinities.get(element, "normal")

    # ── Sheet locks ────────────────────────────────────────────────────────────

    def set_tab_locked(self, tab: str, locked: bool = True) -> None:
        """Lock or unlock one tab (a constants.CHARACTER_SHEET_TABS name) of this character's
        sheet. Locking is the DM's power over the players, never the player's own: only DM-side
        code (the DM Operator screen, or a future network handler for the server's lock_tab /
        unlock_tab messages) should call this. The sheet itself only reads `locked_tabs`."""
        if tab not in CHARACTER_SHEET_TABS:
            raise ValueError(f"unknown sheet tab: {tab!r}")
        tabs = [t for t in self.locked_tabs if t != tab]
        if locked:
            tabs.append(tab)
        self.locked_tabs = tabs  # a fresh list, assigned normally -> saves

    # ── Stats ──────────────────────────────────────────────────────────────────

    def has_ailment(self, name: str) -> bool:
        return any(a[0] == name for a in self.ailments)

    def battle_stat(self, stat: str):
        """The stat's raw value plus any active stat_modifiers from items — what
        BATTLE_RULES.md calls e.g. "battle_strength" as opposed to the stat itself."""
        value = getattr(self, _stat_attr(stat))
        for mod_stat, amount, _turns in self.stat_modifiers:
            if mod_stat == stat:
                value += amount
        return value

    def increase_stat(self, stat: str, amount):
        """Add `amount` exp to a stat. Raising a stat by one costs (current value + 1) exp; any
        left over carries into the next level. Raising `health` also heals by the same amount,
        like any other increase to max health."""
        attr = _stat_attr(stat)
        value = getattr(self, attr)
        exp = getattr(self, f"{stat}_exp") + amount
        gained = 0
        while exp > value:
            exp -= value + 1
            value += 1
            gained += 1
        if gained:
            self.__setattr__(attr, value)
            if stat == "health":
                self.health += gained
        self.__setattr__(f"{stat}_exp", exp)

    def get_stat_bonus(self, stat: str) -> int:
        return (getattr(self, _stat_attr(stat)) - 10) // 2

    def get_skill_bonus(self, skill: str, stat: str = None) -> int:
        """A skill's bonus: its ability score's bonus plus proficiency_bonus per rank. The
        ability defaults to constants.SKILL_ABILITIES' pick for that skill."""
        if skill not in self.proficencies:
            raise ValueError(f"unknown skill: {skill!r}")
        return self.get_stat_bonus(stat or SKILL_ABILITIES[skill]) + self.proficency_bonus * self.proficencies[skill]

    def attach_attachment(self, attachment: SoulAttachment, slot: str):
        self.attachments[slot] = attachment
        for stat, bonus in attachment.stat_buffs.items():
            setattr(self, _stat_attr(stat), getattr(self, _stat_attr(stat)) + bonus)

    def detach_attachment(self, slot: str):
        attachment = self.attachments.pop(slot)
        for stat, bonus in attachment.stat_buffs.items():
            setattr(self, _stat_attr(stat), getattr(self, _stat_attr(stat)) - bonus)


class DemonAlly(DemonCharacter):
    """A character fighting for the party whose decisions the DM makes (an NPC companion)."""
    _CONTROLLER = "dm"
    _ROLE = "DM ally"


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

    def _extra_export(self) -> dict:
        return {**super()._extra_export(), "veins_shown": self.veins_shown}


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


class CPUAlly(CPUEnemy):
    """A CPUEnemy that fights for the party instead of against it."""
    _IS_ALLY = True
    _ROLE = "CPU ally"


CHARACTER_TYPES: dict[str, type] = {
    cls.__name__: cls for cls in (DemonCharacter, DemonAlly, DemonEnemy, CPUEnemy, CPUAlly)
}


def character_from_dict(data: dict) -> DemonCharacter:
    """Build (and register + save, like any new character) the character that to_dict()
    described. Data with no "type" is a plain DemonCharacter — or a CPUEnemy if it has a
    `CPU_diff`, which is how an older DemonEnemy export looks. An older export may also give
    max health as "max_health" with current HP as "health"."""
    data = dict(data)
    type_name = data.pop("type", None) or ("CPUEnemy" if "CPU_diff" in data else "DemonCharacter")
    if type_name not in CHARACTER_TYPES:
        raise ValueError(f"unknown character type: {type_name!r}")
    if not str(data.get("species") or "").strip():
        raise ValueError("a primary species is required")
    if "max_health" in data:
        data["current_health"] = data.get("health")
        data["health"] = data.pop("max_health")
    return CHARACTER_TYPES[type_name](**data)


# -- asynchronous tasks --

async def animate_roulette(label: ui.label, *all_choices, hold: float = 0.01, rand: bool = False) -> None:
    """
    Cycle through all_choices (in order, or randomly if rand) at `hold` seconds each,
    looping forever. Stop it with task.cancel() — asyncio.Task has no .throw(), so the
    caller is responsible for setting label.text to the final value itself afterward
    (see prompt_roll for the pattern).
    """
    if not all_choices:
        raise ValueError("all_choices must contain at least one item")
    i = random.randint(0, len(all_choices) - 1) if rand else 0
    while True:
        label.text = str(all_choices[i % len(all_choices)])
        await asyncio.sleep(hold)
        i = random.randint(0, len(all_choices) - 1) if rand else i + 1


def roulette_values(sides: int, bonus: int) -> list[int]:
    """
    The list of possible results prompt_roll() cycles through — see BATTLE_RULES.md.
    d20 is special-cased: the first/last entries become the fixed crit-fail/crit values
    -20 and 50 instead of the usual 1+bonus/sides+bonus.
    """
    if sides < 1:
        raise ValueError("sides must be at least 1")
    values = [i + bonus for i in range(1, sides + 1)]
    if sides == 20:
        values[0] = -20
        values[-1] = 50
    return values


async def _prompt_single_roll(sides: int, bonus: int, names: str, *, title_suffix: str = "") -> int:
    """One roulette dialog, stopped either by manual entry or 'Roll for me'. See prompt_roll."""
    values = roulette_values(sides, bonus)
    bonus_str = f" {bonus:+d}" if bonus else ""

    done = asyncio.Event()
    result: dict = {}

    with ui.dialog() as dialog, ui.card().style(
        "background: #111111; border: 1px solid #333; min-width: 280px; padding: 24px;"
        "align-items: center; display: flex; flex-direction: column;"
    ):
        ui.label(f"Rolling d{sides}{bonus_str} — {names}{title_suffix}").style(
            "color: #888; font-size: 12px; text-align: center;"
        )
        roulette_label = ui.label(str(values[0])).classes("cinzel").style(
            "color: #cc2222; font-size: 40px; font-weight: 900; margin: 8px 0;"
        )
        task = asyncio.create_task(animate_roulette(roulette_label, *values, hold=0.03, rand=True))

        def _stop(value: int) -> None:
            task.cancel()
            roulette_label.text = str(value)
            result["value"] = value
            done.set()
            dialog.close()

        manual_input = ui.number(
            label="Rolled physically?  Input natural", min=min(values), max=max(values), step=1
        ).style("width: 160px;").props("dense outlined dark")

        with ui.row().style("gap: 8px; margin-top: 8px;"):
            ui.button(
                "Use that roll",
                on_click=lambda: _stop(int(manual_input.value)) if manual_input.value is not None else None,
            ).classes("dnd-btn").style("font-size: 12px; padding: 4px 12px;")
            ui.button(
                "Roll for me", on_click=lambda: _stop(random.choice(values))
            ).classes("dnd-btn-ghost").style("font-size: 12px; padding: 4px 12px; color: #666;")

    dialog.open()
    await done.wait()
    return result["value"]


def _rng_roll(values: list[int], advantage: int) -> int:
    """Roll without a dialog — used for CPU-controlled characters, who have
    no human to sit through a physical-dice prompt. Same advantage/disadvantage rule as
    the interactive path: roll twice, keep the higher/lower."""
    if advantage == 0:
        return random.choice(values)
    a, b = random.choice(values), random.choice(values)
    return max(a, b) if advantage == 1 else min(a, b)


async def prompt_roll(sides: int, bonus: int, *characters: DemonCharacter, advantage: int = 0) -> list[int]:
    """
    Roll for each of the given characters and return one result per character, in the
    same order — see BATTLE_RULES.md. A character a person controls (a player's DemonCharacter,
    or a DM-controlled DemonAlly/DemonEnemy) gets an interactive roulette dialog (must be
    awaited from within a page that has a live client, since it opens a dialog on the current
    context); a CPU-controlled one (CPUEnemy/CPUAlly) skips the dialog entirely and rolls
    straight off the RNG instead — nobody's there to roll physical dice for it.

    Each interactive roll stops either when someone types in the natural number they
    rolled on a physical die, or via "Roll for me", which picks a random result from the
    roulette itself.

    `advantage`: 0 (default) rolls once per character. 1 rolls each character twice and
    keeps the higher result (advantage). -1 rolls each character twice and keeps the
    lower result (disadvantage). Any other value is invalid.
    """
    if not characters:
        raise ValueError("prompt_roll requires at least one character")
    if advantage not in (-1, 0, 1):
        raise ValueError("advantage must be -1, 0, or 1")

    results = []
    for character in characters:
        if character.is_cpu:
            results.append(_rng_roll(roulette_values(sides, bonus), advantage))
            continue

        name = character.names.get("English", next(iter(character.names.values()), "—"))
        if advantage == 0:
            results.append(await _prompt_single_roll(sides, bonus, name))
        else:
            label = "Advantage" if advantage == 1 else "Disadvantage"
            first = await _prompt_single_roll(sides, bonus, name, title_suffix=f" ({label}, roll 1 of 2)")
            second = await _prompt_single_roll(sides, bonus, name, title_suffix=f" ({label}, roll 2 of 2)")
            results.append(max(first, second) if advantage == 1 else min(first, second))
    return results


async def _animate_word(label: ui.label, base: str, *pool: str, base_wait_min=1.5, base_wait_max=5.0, random_wait_min=0.08, random_wait_max=0.18) -> None:
    """Randomly flicker a label between base and pool words."""
    if not pool:
        raise ValueError("pool must contain at least one word")
    while True:
        await asyncio.sleep(random.uniform(base_wait_min, base_wait_max))
        label.text = random.choice(pool)
        await asyncio.sleep(random.uniform(random_wait_min, random_wait_max))
        label.text = base