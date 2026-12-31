"""
DemonCharacter — the base character class (a player-controlled member of the party). The other
four kinds (DemonAlly, DemonEnemy, CPUEnemy, CPUAlly) are subclasses in their own modules here;
core/characters/__init__.py has the CHARACTER_TYPES pool and character_from_dict().
"""
import copy
import math
from contextvars import ContextVar
import re
import uuid

from core.actions import ACTION_POOL, Action, action_from_dict, check_action_details
from core.attack_forms import (
    ORIGIN_FORM_POOL, AttackForm, OriginForm, available_forms, custom_form_from_dict, form_from_dict, form_from_pool,
    innate_form, innate_forms, is_custom_form,
)
from core.demons import DEFAULT_DEMON_TYPE, EXP_FIELDS, STAT_FIELDS, DemonType, find_demon_type
from core.constants import ABILITY_SCORES, ALL_SKILLS, BATTLE_STATS, CHARACTER_SHEET_TABS, SKILL_ABILITIES
from core.items import Item
from core.soul_attachments import SoulAttachment
from core.species import (
    DEFAULT_CONTROL_COST, DEFAULT_PUPPET_DIFFICULTY, ELEMENT_CHART, KNOWABLE_ELEMENTS,
    Species, can_equip_matches, canonical_species_name, find_species,
)
from core.shapeshifts import SHAPESHIFT_POOL, Shapeshift, canonical_shapeshift
from core.store import characters, save_characters
from core.validation import check_difficulty, check_skill_rank


def _stat_attr(stat: str) -> str:
    """The attribute that holds a stat's value. The `health` stat lives in `max_health`,
    because `health` itself is the character's current HP."""
    if stat not in ABILITY_SCORES and stat not in BATTLE_STATS:
        raise ValueError(f"unknown stat: {stat!r}")
    return "max_health" if stat == "health" else stat


def _normalize_skills(raw, *, strict: bool) -> dict:
    """Every character carries every skill (rank -1 = incompetent, 0 = untrained, 0.5 = half
    proficiency, 1 = proficient, 2 = expertise), so a skill bonus can be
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
        if strict:
            rank = check_skill_rank(rank, f"{skill}'s rank")
        skills[skill] = rank
    return skills


def _normalize_skill_bonuses(raw, *, strict: bool) -> dict:
    """skill -> custom bonus (a whole number, 0 = none), for every skill: a flat extra on top of the
    ability bonus and proficiency (a feat, a magic item, the DM's say-so). Missing skills get 0;
    "Arcana" means "Ethereal". An unknown skill or a non-whole number raises if `strict` and is
    dropped otherwise (so an old or hand-edited save still loads)."""
    bonuses = {skill: 0 for skill in ALL_SKILLS}
    for skill, bonus in (raw or {}).items():
        skill = "Ethereal" if skill == "Arcana" else skill
        if skill not in bonuses or isinstance(bonus, bool) or not isinstance(bonus, int):
            if strict:
                raise ValueError(f"bad skill bonus: {skill!r}: {bonus!r}")
            continue
        bonuses[skill] = bonus
    return bonuses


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


def _with_innate_forms(forms: list, species: str | None) -> list:
    """`forms` plus any of `species`' innate forms it's missing (Bare Hands, a Human's weapons, an
    Origin's attack...): every character of that species always has them, old saves included. Its own
    version of one stays as it is. A Demon's aren't stored: see DemonCharacter.attack_forms."""
    registered = find_species(species)
    if registered and registered.uses_demon_types:
        return forms
    names = {f.name for f in forms}
    return [*forms, *(f for f in innate_forms(species) if f.name not in names)]


def _type_actions(demon_type: DemonType) -> list[Action]:
    """A demon's own copies of its type's Actions."""
    return [copy.deepcopy(a) for a in demon_type.actions]


def _type_fields(demon_type: DemonType) -> dict:
    """Everything a demon's type decides about it, as DemonCharacter fields (its own copies): its
    stats (core.demons.STAT_FIELDS), no exp (demons don't level up) and its Actions."""
    return {**copy.deepcopy(demon_type.stats), **{field: 0 for field in EXP_FIELDS},
            "actions": _type_actions(demon_type)}


# False inside core.characters.unregistered(): a new character isn't added to the roster or saved.
_REGISTER: ContextVar[bool] = ContextVar("register_new_characters", default=True)


def _base_state_defaults() -> dict:
    """What __setstate__ back-fills for a save written before a field existed. A function (not
    a constant) so each unpickled character gets its own fresh lists/sets."""
    return {
        "image": None, "icon": None, "theme_song": None,
        "vigor": 10, "vigor_exp": 0, "speed_exp": 0,
        "initiative_bonus": 0, "attack_limit": 1, "credits": 0,
        "known_forms": [], "known_elements": [], "element_affinities": {},
        "actions": [], "locker": [], "attachments": {}, "locked_tabs": [], "actions_locked": False,
        "action_points": 0, "action_meter": 0.0, "attacks_remaining": 0, "guarding": False,
        "ailments": [], "stat_modifiers": [], "discovered_elements": set(), "taunted_by": None,
        "secondary_species": None, "shapeshift_forms": [], "control_cost": DEFAULT_CONTROL_COST, "puppet_difficulty": DEFAULT_PUPPET_DIFFICULTY, "traversal_form": None, "shapeshift": None,
        "active_element": None, "affinity_form": None, "controlled_by": None, "dead": False,
        "demon_type": None,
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
    taunted_by, active_element, affinity_form, controlled_by) are set with object.__setattr__ by core.battle to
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
        # skill -> a custom flat bonus on top of that (0 = none), see _normalize_skill_bonuses
        skill_bonuses: dict[str, int] = None,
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
        traversal_form: str = None,             # name of the known TRAVERSAL form the character is in, if any
        shapeshift_forms: list = None,          # Skinwalkers only: forms gained from kills
        shapeshift: str = None,                 # Skinwalkers only: the one of those it's in, if any
        demon_type: str = None,                 # Demons only: its core.demons type (default DEFAULT_DEMON_TYPE)
        dead: bool = False,                     # died in a real battle (its death gauge ran out): for good
        puppet_difficulty: int = DEFAULT_PUPPET_DIFFICULTY,  # the Charisma roll a Puppeteer must meet to take this over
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
        # Tells it apart from every other character, whatever they're called; saved, but an export is a new one.
        _set("uid", uuid.uuid4().hex)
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
        _set("skill_bonuses", _normalize_skill_bonuses(skill_bonuses, strict=True))

        _set("initiative_bonus", initiative_bonus)
        _set("attack_limit", attack_limit)
        _set("known_forms", _with_innate_forms(
            [form_from_dict(f) if isinstance(f, dict) else f for f in (known_forms or [])], canonical_species_name(species),
        ))
        _set("traversal_form", traversal_form)
        _set("known_elements", known_elements)
        _set("element_affinities", dict(element_affinities or {}))
        _set("actions", [Action(**a) if isinstance(a, dict) else a for a in (actions or [])])
        _set("locker", [Item(**i) if isinstance(i, dict) else i for i in (locker or [])])
        _set("attachments", {slot: SoulAttachment(**a) if isinstance(a, dict) else a
                             for slot, a in (attachments or {}).items()})
        _set("credits", credits)
        _set("control_cost", control_cost)
        _set("puppet_difficulty", check_difficulty(puppet_difficulty, f"character {names.get('English', '?')!r}", "puppet_difficulty"))
        forms = []
        for form in shapeshift_forms or []:
            key = canonical_shapeshift(form)
            if key is None:
                raise ValueError(f"unknown shapeshift: {form!r}")
            if key not in forms:
                forms.append(key)
        _set("shapeshift_forms", forms)
        _set("shapeshift", canonical_shapeshift(shapeshift) if shapeshift else None)
        if primary_species and primary_species.uses_demon_types and not demon_type:
            demon_type = DEFAULT_DEMON_TYPE
        known_type = find_demon_type(demon_type)
        _set("demon_type", known_type.name if known_type else demon_type)  # an unknown one is refused below
        if known_type is not None and primary_species and primary_species.uses_demon_types:
            # A Demon's stats and Actions are its type's, whatever was passed.
            for field, value in _type_fields(known_type).items():
                _set(field, value)
            _set("health", self.max_health)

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
        _set("affinity_form", None)   # Origin: the traversal form whose affinities they currently have
        _set("controlled_by", None)   # Puppeteer that has taken over this character's next turn

        _set("locked_tabs", [])       # sheet tabs the DM has locked, see set_tab_locked; saved but not exported
        _set("actions_locked", False)  # the DM has locked adding/editing/removing Actions on the sheet (same)
        # Died in a real battle — set by Battle.aftermath, never undone: a dead character can't fight.
        _set("dead", bool(dead))

        self._check_species_rules()  # raises before the character is registered anywhere

        if _REGISTER.get():  # see core.characters.unregistered()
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
        if ((name in STAT_FIELDS or name in EXP_FIELDS) and self.__dict__.get("demon_type")
                and self.current_demon_type is not None):
            raise ValueError(f"a {self.species}'s {name} is its demon type's ({self.demon_type}): "
                             f"change it in that type's file in demons/")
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
        self._upgrade_legacy_state(state)  # a subclass may re-class an old save, before defaults are filled

        for klass in reversed(type(self).__mro__):
            for key, default in klass.__dict__.get("_STATE_DEFAULTS", {}).items():
                state.setdefault(key, default)
        for key, default in _base_state_defaults().items():
            state.setdefault(key, default)
        state.setdefault("file_id", _default_file_id(state.get("names", {})))
        state.setdefault("uid", uuid.uuid4().hex)

        state["species"] = canonical_species_name(state.get("species"))  # "humans" -> "Human"
        state["secondary_species"] = canonical_species_name(state.get("secondary_species")) or None
        state["proficencies"] = _normalize_skills(state.get("proficencies"), strict=False)
        state["skill_bonuses"] = _normalize_skill_bonuses(state.get("skill_bonuses"), strict=False)
        state["known_forms"] = _with_innate_forms(state["known_forms"], state["species"])
        # An old name for a shapeshift ("Bear") becomes the pool's name for it ("Brown Bear"). A name
        # the pool doesn't know is kept as it is, unusable but not lost.
        shapes = []
        for name in state["shapeshift_forms"]:
            name = canonical_shapeshift(name) or name
            if name not in shapes:
                shapes.append(name)
        state["shapeshift_forms"] = shapes
        if state["shapeshift"] is not None:
            state["shapeshift"] = canonical_shapeshift(state["shapeshift"]) or state["shapeshift"]
        if state["demon_type"] is not None:  # a type that's gone from demons/ is kept, unusable but not lost
            known_type = find_demon_type(state["demon_type"])
            state["demon_type"] = known_type.name if known_type else state["demon_type"]
            if known_type is not None:  # its stats and Actions are its type's as the demons/ folder has them now
                state.update(_type_fields(known_type))  # (its current health is kept, within the new max)
        state["health"] = max(0, min(state["health"], state["max_health"]))
        # Used to be stored fields; now derived (see the `ally` and `evasion_class` properties).
        state.pop("ally", None)
        state.pop("evasion_class", None)

    def _upgrade_legacy_state(self, state: dict) -> None:
        """Hook for __setstate__: a subclass whose old saves need more than back-filled defaults
        (e.g. DemonEnemy, whose old saves are now CPUEnemy) overrides this. Runs first."""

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
            "skill_bonuses": {skill: bonus for skill, bonus in self.skill_bonuses.items() if bonus},
            "initiative_bonus": self.initiative_bonus, "attack_limit": self.attack_limit,
            "known_forms": [dict(f) for f in self.known_forms],
            "known_elements": list(self.known_elements),
            "element_affinities": dict(self.element_affinities),
            "actions": [dict(a) for a in self.actions],
            "locker": [dict(i) for i in self.locker],
            "attachments": {slot: dict(a) for slot, a in self.attachments.items()},
            "credits": self.credits,
            "shapeshift_forms": list(self.shapeshift_forms), "control_cost": self.control_cost,
            "puppet_difficulty": self.puppet_difficulty,
            "traversal_form": self.traversal_form, "shapeshift": self.shapeshift,
            "demon_type": self.demon_type, "dead": self.dead,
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

    @property
    def forms_toward_limit(self) -> int:
        """How many of its forms count toward form_limit: all but the ones built into its species."""
        return sum(innate_form(f.name, self.species) is None for f in self.known_forms)

    def _names_species(self, can_equip: list[str]) -> bool:
        """Whether `can_equip` names this character's species itself (an empty list names no one)."""
        return bool(can_equip) and can_equip_matches(can_equip, [self.species])

    def _check_species_rules(self) -> None:
        """Raise ValueError if this character breaks its species' rules. Only run on creation:
        an existing save is never rejected for them."""
        if self.secondary_species and self.secondary_species.lower() == self.species.lower():
            raise ValueError("the secondary species must differ from the primary species")
        species = self.species_data
        if self.demon_type is not None and not (species and species.uses_demon_types):
            raise ValueError("only a Demon has a demon type")
        if species is None:
            return
        if species.requires_secondary and not self.secondary_species:
            raise ValueError(f"every {species.name} is cross-species: a secondary species is required")
        if len(self.known_elements) > species.max_elements:
            raise ValueError(f"a {species.name} can know at most {species.max_elements} element(s)")
        if species.strict_forms:
            # Weapons, ready-made or its own; not an Origin's forms or what another species has built in.
            bad = [f.name for f in self.known_forms if isinstance(f, OriginForm)
                   or (f.innate_for and innate_form(f.name, species.name) is None)]
            if bad:
                raise ValueError(f"a {species.name}'s forms must be {species.form_pool}: {', '.join(bad)}")
        limit = self.form_limit
        if limit is not None and self.forms_toward_limit > limit:
            raise ValueError(f"a {species.name} with {self.strength} strength can have at most {limit} form(s)")
        if self.traversal_form is not None and not any(f.name == self.traversal_form for f in self.traversal_forms):
            raise ValueError(f"{self.traversal_form!r} isn't one of this character's traversal forms")
        if self.shapeshift is not None and self.shapeshift not in self.shapeshift_forms:
            raise ValueError(f"{self.shapeshift!r} isn't one of this character's shapeshift forms")
        if self.shapeshift_forms and not species.collects_shapeshifts:
            raise ValueError(f"only a Skinwalker can have shapeshift forms, not a {species.name}")
        if species.cpu_only and not self.is_cpu:
            raise ValueError(f"a {species.name} can only be a CPU enemy or a CPU ally")
        if species.uses_demon_types:
            if self.current_demon_type is None:
                raise ValueError(f"there's no demon type called {self.demon_type!r}")
            if self.known_forms:
                raise ValueError(f"a {species.name}'s only attacks are its demon type's: it can't know "
                                 f"{', '.join(f.name for f in self.known_forms)}")
        if species.exclusive_actions and not species.uses_demon_types:
            bad = [a.name for a in self.actions if not self._names_species(a.can_equip)]
            if bad:
                raise ValueError(f"a {species.name} can only use {species.name} Actions, not {', '.join(bad)}")

    def set_known_elements(self, elements) -> None:
        """Replace the elements this character knows, within what its species allows (a demon's are
        its type's: refused)."""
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
        if name not in available_forms(species.form_pool, species.name):
            raise ValueError(f"{name!r} isn't in the {species.form_pool} table")
        if any(f.name == name for f in self.known_forms):
            return
        self._check_room_for_a_form()
        self.known_forms = [*self.known_forms, form_from_pool(species.form_pool, name)]

    def _check_room_for_a_form(self) -> None:
        limit = self.form_limit
        if limit is not None and self.forms_toward_limit >= limit:
            raise ValueError(f"a {self.species} with {self.strength} strength can have at most {limit} form(s)")

    def add_custom_form(self, data: dict, *, replacing: str = None) -> AttackForm:
        """Give this character an attack form of its own, from its dictionary (the fields of a file in
        forms/): a weapon the story gave it. Named like one it has built in, it's this character's version
        of that one (a sword that hits harder). `replacing` names one of its custom forms to swap for this
        one (editing it), in the same place. Refused for a Demon, for a name it already has a form of its
        own by, and for anything custom_form_from_dict catches."""
        species = self.species_data
        if species and species.uses_demon_types:
            raise ValueError(f"a {species.name}'s attacks are its demon type's: change them in its file in demons/")
        form = custom_form_from_dict(data)
        mine = {f.name: f for f in self.known_forms}
        if replacing is not None and not (replacing in mine and is_custom_form(mine[replacing])):
            raise ValueError(f"this character has no custom form called {replacing!r}")
        taken = mine.get(form.name)
        built_in = innate_form(form.name, self.species)
        if isinstance(taken, OriginForm) or (taken is not None and form.name != replacing
                                             and (built_in is None or is_custom_form(taken))):
            raise ValueError(f"this character already has a form called {form.name!r}")
        if built_in is None and (replacing is None or innate_form(replacing, self.species) is not None):
            self._check_room_for_a_form()
        place = replacing or form.name  # (whose place it takes, if anyone's)
        forms = [form if f.name == place else f for f in self.known_forms if f.name == place or f.name != form.name]
        if place not in mine:
            forms.append(form)
        # (renaming its version of a built-in one brings the built-in one back)
        self.known_forms = _with_innate_forms(forms, self.species)
        return form

    def forget_form(self, name: str) -> None:
        """Remove a form. A species' innate forms (core.attack_forms.innate_forms) can't be removed;
        this character's own version of one goes back to the ordinary one."""
        built_in = innate_form(name, self.species)
        if built_in is not None:
            if not any(f.name == name and is_custom_form(f) for f in self.known_forms):
                raise ValueError(f"every {self.species} has {name!r}; it can't be forgotten")
            self.known_forms = [form_from_dict(dict(built_in)) if f.name == name else f for f in self.known_forms]
            return
        self.known_forms = [f for f in self.known_forms if f.name != name]
        if self.traversal_form == name:
            self.traversal_form = None  # can't stay in a form it no longer has

    def equippable_actions(self) -> dict[str, Action]:
        """The ACTION_POOL Actions this character's species can equip (an empty can_equip = anyone,
        except a species with `exclusive_actions`, which only gets the ones naming it). None for a
        Demon: its Actions are its demon type's (core.demons), not learned."""
        species = self.species_data
        if species and species.uses_demon_types:
            return {}
        if species and species.exclusive_actions:
            return {name: action for name, action in ACTION_POOL.items() if self._names_species(action.can_equip)}
        return {name: action for name, action in ACTION_POOL.items()
                if can_equip_matches(action.can_equip, [self.species])}

    def learn_action(self, name: str) -> None:
        """Add a copy of a ready-made Action (core.actions.ACTION_POOL) its species can equip. Does
        nothing if it already has one by that name; raises if there's no such Action or the species
        can't equip it."""
        self._refuse_if_demon()
        if name not in ACTION_POOL:
            raise ValueError(f"there's no action called {name!r}")
        if name not in self.equippable_actions():
            raise ValueError(f"a {self.species} can't equip {name!r}")
        if any(a.name == name for a in self.actions):
            return
        self.actions = [*self.actions, copy.deepcopy(ACTION_POOL[name])]

    def forget_action(self, name: str) -> None:
        self._refuse_if_demon()
        self.actions = [a for a in self.actions if a.name != name]

    @staticmethod
    def is_custom_action(action: Action) -> bool:
        """Whether it's one of a character's own Actions (made in the Action creator or imported from a
        JSON file) rather than a copy of a ready-made one in actions/."""
        return action.name not in ACTION_POOL

    def possible_form_names(self) -> list[str]:
        """Every form an Action's requires_form/end_form could name for this species: an Origin's
        traversal forms, a Dragonborn's element forms, every shapeshift for a Skinwalker; none for
        anyone else."""
        species = self.species_data
        if species is None:
            return []
        if species.takes_traversal_affinities:
            return [f.name for f in ORIGIN_FORM_POOL.values() if f.is_traversal]
        if species.takes_active_element:
            return [f.name for f in innate_forms(species.name) if f.element]
        if species.collects_shapeshifts:
            return list(SHAPESHIFT_POOL)
        return []

    def add_custom_action(self, data: dict, *, replacing: str = None) -> Action:
        """Give this character an Action of its own, from its dictionary (the same fields as a file in
        actions/; the dictionary is copied in, like an Action written out in a demon type's file). A
        left-out can_equip is this character's species. Refused for a Demon (its Actions are its
        type's), for one its species couldn't equip, for a name already in actions/ or already on this
        character, and for anything core.actions.check_action_details or a form check catches.
        `replacing` names one of its custom Actions to swap for this one (editing it), in the same place."""
        self._refuse_if_demon()
        if not isinstance(data, dict):
            raise ValueError("an Action must be a JSON object of an Action's fields")
        data = {**data, "can_equip": data.get("can_equip") or [self.species]}
        action = action_from_dict(data)
        action.name = str(action.name).strip()
        check_action_details(action)
        if not can_equip_matches(action.can_equip, [self.species]) or (
                self.species_data and self.species_data.exclusive_actions
                and not self._names_species(action.can_equip)):
            raise ValueError(f"a {self.species} can't use {action.name!r}: its can_equip is "
                             f"{', '.join(action.can_equip)}")
        forms = self.possible_form_names()
        for label in ("requires_form", "end_form"):
            form = getattr(action, label)
            if form is None:
                continue
            if self.species_data and self.species_data.collects_shapeshifts:
                form = canonical_shapeshift(form) or form
                setattr(action, label, form)
            if form not in forms:
                raise ValueError(f"{label} {form!r} isn't a form a {self.species} can be in"
                                 if forms else f"a {self.species} has no forms, so it can't have a {label}")
        if action.name in ACTION_POOL:
            raise ValueError(f"there's already a ready-made Action called {action.name!r}: learn that one "
                             f"from the list, or give yours another name")
        if replacing is not None and not any(a.name == replacing and self.is_custom_action(a) for a in self.actions):
            raise ValueError(f"this character has no custom Action called {replacing!r}")
        if any(a.name == action.name and a.name != replacing for a in self.actions):
            raise ValueError(f"this character already has an Action called {action.name!r}")
        if replacing is None:
            self.actions = [*self.actions, action]
        else:
            self.actions = [action if a.name == replacing else a for a in self.actions]
        return action

    def _refuse_if_demon(self) -> None:
        species = self.species_data
        if species and species.uses_demon_types:
            raise ValueError(f"a {species.name}'s Actions are its demon type's: change them in its file in demons/")

    @property
    def attack_forms(self) -> list:
        """What it can attack with right now: a Demon has only its demon type's light and strong
        attacks; a Skinwalker in a shapeshift has that creature's attacks instead of its own; otherwise the known forms, except TRAVERSAL ones."""
        species = self.species_data
        if species and species.uses_demon_types:
            demon = self.current_demon_type
            return demon.forms if demon is not None else []
        current = self.current_shapeshift
        if current is not None:
            return list(current.attacks)
        return [f for f in self.known_forms if not f.is_traversal]

    @property
    def current_demon_type(self) -> DemonType | None:
        """A Demon's type (core.demons.DEMON_TYPES); None for anyone else, or a type that's gone from
        the demons/ folder."""
        return find_demon_type(self.demon_type) if self.demon_type else None

    def set_demon_type(self, name: str) -> None:
        """Make a Demon another demon type (which changes its two attacks)."""
        species = self.species_data
        if not (species and species.uses_demon_types):
            raise ValueError("only a Demon has a demon type")
        demon = find_demon_type(name)
        if demon is None:
            raise ValueError(f"there's no demon type called {name!r}")
        for field, value in _type_fields(demon).items():
            object.__setattr__(self, field, value)
        object.__setattr__(self, "health", self.max_health)  # a fresh body
        self.demon_type = demon.name  # (saves)

    @property
    def current_shapeshift(self) -> Shapeshift | None:
        """The shapeshift a Skinwalker is in (None in its own body, or if that shape isn't in the pool
        any more)."""
        return SHAPESHIFT_POOL.get(self.shapeshift) if self.shapeshift else None

    def set_shapeshift(self, name: str | None) -> None:
        """Put a Skinwalker in one of its shapeshift forms, or (None) back in its own body. This only
        sets the state; in battle, switching is limited to once per turn and goes through
        core.battle.Battle.switch_shapeshift."""
        key = canonical_shapeshift(name) if name is not None else None
        if name is not None and key not in self.shapeshift_forms:
            raise ValueError(f"{name!r} isn't one of this character's shapeshift forms")
        self.shapeshift = key

    @property
    def traversal_forms(self) -> list:
        """The known TRAVERSAL forms (Origins): the ones for getting around the map."""
        return [f for f in self.known_forms if f.is_traversal]

    def set_traversal_form(self, name: str | None) -> None:
        """Put the character in one of its known traversal forms, or (None) in none of them. This
        only sets the state; in battle, switching is limited to once per turn and goes through
        core.battle.Battle.switch_traversal_form."""
        if name is not None and not any(f.name == name for f in self.traversal_forms):
            raise ValueError(f"{name!r} isn't one of this character's traversal forms")
        self.traversal_form = name

    def learn_shapeshift(self, species_name: str) -> bool:
        """Skinwalkers: gain the shapeshift form of `species_name` (a SHAPESHIFT_POOL name or alias,
        any case). A Skinwalker has at most one form per species, so a repeat does nothing — the
        first one stays. Returns whether a new form was gained (False too for anyone who isn't a
        Skinwalker, or a species that has no shapeshift or is in UNSHAPESHIFTABLE_SPECIES)."""
        species = self.species_data
        key = canonical_shapeshift(species_name)
        if not (species and species.collects_shapeshifts) or key is None or key in self.shapeshift_forms:
            return False
        self.shapeshift_forms = [*self.shapeshift_forms, key]
        return True

    def forget_shapeshift(self, species_name: str) -> None:
        key = canonical_shapeshift(species_name) or species_name.strip()
        self.shapeshift_forms = [f for f in self.shapeshift_forms if f.lower() != key.lower()]
        if self.shapeshift is not None and self.shapeshift.lower() == key.lower():
            self.shapeshift = None  # can't stay in a shape it no longer has

    def affinity_to(self, element: str) -> str:
        """How this character reacts to being hit by `element`: its own `element_affinities` —
        except a Dragonborn, who takes on the strengths and weaknesses of the element it last used
        in a turn (`active_element`, see core.species.ELEMENT_CHART), and an Origin, who takes on
        the `affinities` of the traversal form it was in when its last turn ended (`affinity_form`),
        and a Skinwalker those of the shapeshift it was in (`affinity_form` too). All are set by core.battle as turns end; outside battle (or before any) it's their own."""
        species = self.species_data
        if species and species.takes_active_element and self.active_element:
            return ELEMENT_CHART.get(self.active_element, {}).get(element, "normal")
        if species and species.takes_traversal_affinities and self.affinity_form:
            form = next((f for f in self.traversal_forms if f.name == self.affinity_form), None)
            if form is not None:
                return form.affinities.get(element, "normal")
        if species and species.collects_shapeshifts and self.affinity_form:
            shape = SHAPESHIFT_POOL.get(self.affinity_form)
            if shape is not None:
                return shape.affinities.get(element, "normal")
        return self.element_affinities.get(element, "normal")

    # ── Sheet locks ────────────────────────────────────────────────────────────

    def set_tab_locked(self, tab: str, locked: bool = True) -> None:
        """Lock or unlock one tab (a constants.CHARACTER_SHEET_TABS name) of this character's
        sheet. Locking is the DM's power over the players, never the player's own: only DM-side
        code (the DM Operator screen) should call this; at a table it reaches the player's own app
        through core/table_party.py. The sheet itself only reads `locked_tabs`."""
        if tab not in CHARACTER_SHEET_TABS:
            raise ValueError(f"unknown sheet tab: {tab!r}")
        tabs = [t for t in self.locked_tabs if t != tab]
        if locked:
            tabs.append(tab)
        self.locked_tabs = tabs  # a fresh list, assigned normally -> saves

    def set_actions_locked(self, locked: bool = True) -> None:
        """Lock or unlock changing this character's Actions from its own sheet (adding, creating,
        importing, editing, removing): the player still sees them. Like set_tab_locked, the DM's
        power only: called from the DM Operator screen, whose own Actions editor ignores the lock
        (the DM can always give or take an Action). The sheet only reads `actions_locked`."""
        self.actions_locked = bool(locked)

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
        like any other increase to max health. A demon gets none: its stats are its type's, and it
        doesn't level up."""
        if self.current_demon_type is not None:
            return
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

    def exp_needed(self, stat: str) -> int:
        """The exp that raises `stat` by one: its current value + 1 (increase_stat's rule)."""
        return getattr(self, _stat_attr(stat)) + 1

    def award_exp(self, stat: str, amount: int) -> int:
        """Add exp the DM awarded (the sheet's Experience tab): `amount` is a whole number of 1 or
        more, `stat` a battle stat or ability score. Goes through increase_stat, so it levels the
        stat up as many times as it pays for. Returns how many points the stat went up. Refused for a
        demon, which doesn't level up."""
        if self.current_demon_type is not None:
            raise ValueError("a demon doesn't level up: its stats are its type's")
        if stat not in BATTLE_STATS and stat not in ABILITY_SCORES:
            raise ValueError(f"unknown stat: {stat!r}")
        if isinstance(amount, bool) or not isinstance(amount, int) or amount < 1:
            raise ValueError(f"exp must be a whole number of 1 or more, not {amount!r}")
        before = getattr(self, _stat_attr(stat))
        self.increase_stat(stat, amount)
        return getattr(self, _stat_attr(stat)) - before

    def exp_snapshot(self, stat: str) -> tuple:
        """What award_exp can change on `stat` (its value, its exp, current health), for restore_exp
        to put back: the Experience tab's undo."""
        return stat, getattr(self, _stat_attr(stat)), getattr(self, f"{stat}_exp"), self.health

    def restore_exp(self, snapshot: tuple) -> None:
        """Put back an exp_snapshot (each assignment saves, like any edit)."""
        stat, value, exp, health = snapshot
        setattr(self, _stat_attr(stat), value)
        setattr(self, f"{stat}_exp", exp)
        if stat == "health":
            self.health = health

    def get_stat_bonus(self, stat: str) -> int:
        return (getattr(self, _stat_attr(stat)) - 10) // 2

    def get_skill_bonus(self, skill: str, stat: str = None) -> int:
        """A skill's bonus: its ability score's bonus, plus proficiency_bonus per rank (rounded down,
        so half proficiency on +3 adds 1), plus its custom bonus (skill_bonuses). The ability defaults
        to constants.SKILL_ABILITIES' pick for that skill."""
        if skill not in self.proficencies:
            raise ValueError(f"unknown skill: {skill!r}")
        return (self.get_stat_bonus(stat or SKILL_ABILITIES[skill])
                + math.floor(self.proficency_bonus * self.proficencies[skill]) + self.skill_bonuses.get(skill, 0))

    def attach_attachment(self, attachment: SoulAttachment, slot: str):
        self.attachments[slot] = attachment
        for stat, bonus in attachment.stat_buffs.items():
            setattr(self, _stat_attr(stat), getattr(self, _stat_attr(stat)) + bonus)

    def detach_attachment(self, slot: str):
        attachment = self.attachments.pop(slot)
        for stat, bonus in attachment.stat_buffs.items():
            setattr(self, _stat_attr(stat), getattr(self, _stat_attr(stat)) - bonus)
