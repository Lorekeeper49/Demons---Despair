"""
AttackForm — a known weapon/attack form — and OriginForm, plus the pools of ready-made ones.

Ready-made forms are JSON files, one form per file, anywhere under the project's forms/ folder (next
to species/ and actions/; it's split into human/, origin/ and dragonborn/ only to keep it
readable): the form's constructor arguments as keys (name, description, range, bonus,
damage_multiplier, ...). A file with a `type` ("TRAVERSAL" or "BATTLE") is an OriginForm and goes in
ORIGIN_FORM_POOL; any other is an AttackForm and goes in ATTACK_FORM_POOL. `can_equip` (optional) is
the list of species that can equip the form; empty means every species can. Which pool a species
learns from is its `form_pool` in core/species.py ("weapons" = ATTACK_FORM_POOL, "origin" =
ORIGIN_FORM_POOL). A form's `innate_for` lists the species that don't learn it at all: every
character of those species simply always has it (a Human's weapons, the Origin attack, the Dragonborn
element forms), and "ALL" means everyone but a Demon does (Bare Hands) — see innate_forms().
Others may still learn it, if `can_equip` allows.

A character can also have forms of its own (DemonCharacter.add_custom_form): ones in no file, or its own
version of one that's built in.
"""
import json
import math
from pathlib import Path

from core.constants import ALL_ELEMENTS, ELEMENT_AFFINITIES
from core.species import can_equip_matches, find_species
from core.validation import check_cost, repaired_cost
from core.paths import data_path

# How a traversal form moves a character around the map (see core.battle.Battle.routes).
WALK = "walk"      # the normal rules
FLY = "fly"        # every tile costs 1, Dangerous tiles don't hurt, void can be flown over
BURROW = "burrow"  # under other characters, and Dangerous tiles don't hurt
MOVEMENTS = (WALK, FLY, BURROW)


class AttackForm:
    """A known weapon/attack form — see BATTLE_RULES.md. range == 1 means melee.

    `element`: a form that always hits with this element (a Dragonborn's), with no imbuing and no
    AP; None for an ordinary form. `melee_damage_multiplier`: extra damage multiplier for a use
    within 1 tile of the target (Tactics only). `innate_for`: see the module docstring."""

    def __init__(
        self,
        name: str,
        description: str,
        range: int = 1,
        bonus: int = 0,
        damage_multiplier: float = 1.0,
        heal_multiplier: float = 1.0,
        cost: int = 1,
        can_equip: list[str] = None,  # species that can equip this form; empty/None means every species can
        *,
        element: str = None,
        melee_damage_multiplier: float = 1.0,
        innate_for: list[str] = None,
    ):
        if element is not None and element not in ALL_ELEMENTS:
            raise ValueError(f"unknown element: {element!r}")
        self.name = name
        self.description = description
        self.range = range
        self.bonus = bonus
        self.damage_multiplier = damage_multiplier
        self.heal_multiplier = heal_multiplier
        self.cost = cost  # attacks-for-the-turn a single use spends; at least 1 (see the property)
        self.can_equip = list(can_equip or [])  # a copy: a shared list would be shared by every form
        self.element = element
        self.melee_damage_multiplier = melee_damage_multiplier
        self.innate_for = list(innate_for or [])

    @property
    def cost(self) -> int:
        return self.__dict__["cost"]

    @cost.setter
    def cost(self, value) -> None:
        """Attacks one use spends. Must be at least 1 — a free form, or one that gives attacks
        back, is a ValueError, now or on any later assignment."""
        self.__dict__["cost"] = check_cost(value, f"attack form {getattr(self, 'name', '?')!r}")

    def __setstate__(self, state: dict) -> None:
        """Loading an old save must never fail, so an invalid stored cost is raised to the
        minimum rather than rejected, and a field added since the save was written is defaulted."""
        state["cost"] = repaired_cost(state.get("cost", 1))
        state.setdefault("can_equip", [])
        state.setdefault("element", None)
        state.setdefault("melee_damage_multiplier", 1.0)
        if "innate" in state:  # briefly a yes/no that meant "for every species in can_equip"
            state["innate_for"] = list(state["can_equip"]) if state.pop("innate") else []
        state.setdefault("innate_for", [])
        self.__dict__.update(state)

    @property
    def is_melee(self) -> bool:
        return self.range == 1

    @property
    def is_traversal(self) -> bool:
        """Traversal forms (only OriginForms can be) are for getting around the map, never attacks."""
        return False

    def __iter__(self):
        yield from vars(self).items()


TRAVERSAL = "TRAVERSAL"
BATTLE = "BATTLE"


class OriginForm(AttackForm):
    """An Origin's form. TRAVERSAL forms are for getting around the map (never for attacking): one
    at a time, switched at most once per turn in battle. Each can move the character faster
    (`speed_bonus`) or differently (`movement`, one of MOVEMENTS), and an Origin takes on the
    `affinities` (element -> affinity, anything unlisted being normal) of the traversal form it's in
    when its turn ends. BATTLE forms are used like attack forms, and always cost one attack."""

    def __init__(self, name, type, description, range=1, bonus=0, damage_multiplier=1, heal_multiplier=1,
                 can_equip=None, *, element=None, melee_damage_multiplier=1.0, innate_for=None,
                 speed_bonus: int = 0, movement: str = WALK, affinities: dict = None):
        if type not in (TRAVERSAL, BATTLE):
            raise ValueError(f"an origin form's type must be {TRAVERSAL!r} or {BATTLE!r}, not {type!r}")
        if movement not in MOVEMENTS:
            raise ValueError(f"movement must be one of {MOVEMENTS}, not {movement!r}")
        affinities = dict(affinities or {})
        for element_name, affinity in affinities.items():
            if element_name not in ALL_ELEMENTS or affinity not in ELEMENT_AFFINITIES:
                raise ValueError(f"bad affinity: {element_name!r}: {affinity!r}")
        super().__init__(name, description, range, bonus, damage_multiplier, heal_multiplier, 1, can_equip,
                         element=element, melee_damage_multiplier=melee_damage_multiplier, innate_for=innate_for)
        self.type = type
        self.speed_bonus = speed_bonus
        self.movement = movement
        self.affinities = affinities

    def __setstate__(self, state: dict) -> None:
        super().__setstate__(state)
        self.__dict__.setdefault("speed_bonus", 0)
        self.__dict__.setdefault("movement", WALK)
        self.__dict__.setdefault("affinities", {})

    @property
    def is_traversal(self) -> bool:
        return self.type == TRAVERSAL

    def __iter__(self):
        # `cost` is always 1 and isn't a constructor argument, so it isn't exported.
        for key, value in super().__iter__():
            if key != "cost":
                yield key, value


def form_from_dict(data: dict) -> AttackForm:
    """A form from its fields: an OriginForm if they include a `type`, otherwise an AttackForm.
    (What `dict(form)` gives back, so exports round-trip.)"""
    data = dict(data)
    if "type" in data:
        data.pop("cost", None)  # an origin form always uses exactly one attack
        return OriginForm(**data)
    return AttackForm(**data)


# ── The pools, loaded from the forms/ folder ──────────────────────────────────────────────────────

_FORMS_DIR = data_path("forms")


def load_form_pools(directory: Path = _FORMS_DIR) -> tuple[dict[str, AttackForm], dict[str, OriginForm]]:
    """(attack forms, origin forms) from every *.json under `directory`, each by name. A bad file
    (not valid JSON, missing or unknown fields, a cost below 1, a bad type, a name used twice — across
    both kinds) raises a ValueError that names the file."""
    directory = Path(directory)
    attack: dict[str, AttackForm] = {}
    origin: dict[str, OriginForm] = {}
    seen: dict[str, str] = {}
    for path in sorted(directory.rglob("*.json")):
        where = path.relative_to(directory).as_posix()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("expected a JSON object")
            form = form_from_dict(data)
        except (ValueError, TypeError) as exc:  # json.JSONDecodeError is a ValueError
            raise ValueError(f"{where}: {exc}") from exc
        if form.name in seen:
            raise ValueError(f"{where}: there is already a form called {form.name!r} ({seen[form.name]})")
        seen[form.name] = where
        (origin if isinstance(form, OriginForm) else attack)[form.name] = form
    return attack, origin


# Ready-made forms by name.
ATTACK_FORM_POOL: dict[str, AttackForm] = {}
ORIGIN_FORM_POOL: dict[str, OriginForm] = {}
_attack_forms, _origin_forms = load_form_pools()
ATTACK_FORM_POOL.update(_attack_forms)
ORIGIN_FORM_POOL.update(_origin_forms)

# The pool a species' `form_pool` names.
FORM_POOLS: dict[str, dict[str, AttackForm]] = {"weapons": ATTACK_FORM_POOL, "origin": ORIGIN_FORM_POOL}


def available_forms(pool: str, species: str | None) -> dict[str, AttackForm]:
    """The forms in `pool` ("weapons" or "origin") that `species` can learn, by name — the ones it
    always has aren't learned, so they're left out (see innate_forms)."""
    return {
        name: form for name, form in FORM_POOLS[pool].items()
        if not is_innate_for(form, species) and EVERYONE not in form.innate_for and can_equip_matches(form.can_equip, [species] if species else [])
    }


EVERYONE = "ALL"  # in `innate_for`: every character but a Demon, whose attacks are only its type's


def is_innate_for(form: AttackForm, species: str | None) -> bool:
    if EVERYONE in form.innate_for:
        registered = find_species(species)
        return not (registered and registered.uses_demon_types)
    return bool(species) and can_equip_matches(form.innate_for, [species]) and bool(form.innate_for)


def innate_forms(species: str | None) -> list[AttackForm]:
    """Fresh copies of the forms every character of `species` always has: the forms, in either
    pool, whose `innate_for` names it, then the ones everyone has."""
    forms = [form for pool in (ATTACK_FORM_POOL, ORIGIN_FORM_POOL) for form in pool.values()
             if is_innate_for(form, species)]
    forms.sort(key=lambda form: EVERYONE in form.innate_for)
    return [form_from_dict(dict(form)) for form in forms]


def innate_form(name: str, species: str | None) -> AttackForm | None:
    """The ready-made form called `name` if every character of `species` has it built in, else None.
    By name, not by a character's own copy: an old save's copy may say otherwise."""
    form = ATTACK_FORM_POOL.get(name) or ORIGIN_FORM_POOL.get(name)
    return form if form is not None and is_innate_for(form, species) else None


# What makes two versions of a form play differently.
_PLAYS_AS = ("range", "bonus", "damage_multiplier", "heal_multiplier", "cost", "element", "melee_damage_multiplier")


def is_custom_form(form: AttackForm) -> bool:
    """Whether it's a character's own: in no file under forms/, or playing differently from the one there."""
    if isinstance(form, OriginForm):
        return False
    ready_made = ATTACK_FORM_POOL.get(form.name)
    return ready_made is None or any(getattr(form, f) != getattr(ready_made, f) for f in _PLAYS_AS)


_CUSTOM_FIELDS = {"name", "description", *_PLAYS_AS}


def custom_form_from_dict(data: dict) -> AttackForm:
    """A character's own attack form from its fields, checked: nobody's tests watch over these, and
    they're typed in or imported. can_equip and innate_for mean nothing on one, so they're dropped."""
    if not isinstance(data, dict):
        raise ValueError("a form must be a JSON object of an attack form's fields")
    if "type" in data:
        raise ValueError("a custom form can only be an attack form, not an Origin's (it has a type)")
    data = {key: value for key, value in data.items() if key not in ("can_equip", "innate_for")}
    unknown = sorted(set(data) - _CUSTOM_FIELDS)
    if unknown:
        raise ValueError(f"unknown field(s): {', '.join(unknown)}")
    name = str(data.get("name") or "").strip()
    if not name:
        raise ValueError("the form needs a name")
    data = {"description": "", **data, "name": name}
    for key, least in (("range", 1), ("bonus", None), ("cost", 1)):
        value = data.get(key, 1 if least else 0)
        if isinstance(value, float) and value.is_integer():
            value = data[key] = int(value)
        if isinstance(value, bool) or not isinstance(value, int) or (least is not None and value < least):
            raise ValueError(f"{name}: {key} must be a whole number" + (f" of {least} or more" if least else ""))
    for key in ("damage_multiplier", "heal_multiplier", "melee_damage_multiplier"):
        value = data.get(key, 1.0)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{name}: {key} must be a number")
    if data.get("melee_damage_multiplier", 1.0) < 0:
        raise ValueError(f"{name}: melee_damage_multiplier can't be negative")
    return AttackForm(**data)


def form_from_pool(pool: str, name: str) -> AttackForm:
    """A fresh copy of the form called `name` in `pool` ("weapons" or "origin")."""
    return form_from_dict(dict(FORM_POOLS[pool][name]))


def _filter(pool: dict[str, AttackForm], species, ranged, extra) -> dict[str, AttackForm]:
    return {
        name: form for name, form in pool.items()
        if (not species or can_equip_matches(form.can_equip, species))
        and (ranged is None or (form.range > 1) == ranged)
        and extra(form)
    }


def filter_attack_forms(
    *, species: list[str] = None, ranged: bool = None, multi_attack: bool = None, element: str = None,
) -> dict[str, AttackForm]:
    """The ATTACK_FORM_POOL entries matching every filter given (one left as None / empty doesn't
    limit anything). Returns a dict of forms by name.

    species       — equippable by at least one of these species (a form with no `can_equip` is
                    equippable by every species)
    ranged        — True: reaches past melee (range > 1); False: melee only
    multi_attack  — True: each use spends more than one attack; False: exactly one
    element       — always hits with this element (a Dragonborn form)
    """
    return _filter(ATTACK_FORM_POOL, species, ranged,
                   lambda f: (multi_attack is None or (f.cost > 1) == multi_attack)
                   and (element is None or f.element == element))


def filter_origin_forms(
    *, species: list[str] = None, form_type: str = None, ranged: bool = None, movement: str = None,
) -> dict[str, OriginForm]:
    """The ORIGIN_FORM_POOL entries matching every filter given. Returns a dict of forms by name.

    species    — equippable by at least one of these species (no `can_equip` = every species)
    form_type  — "TRAVERSAL" (for getting around the map) or "BATTLE" (used like an attack form)
    ranged     — True: range > 1; False: range 1 (only meaningful for BATTLE forms)
    movement   — "walk", "fly" or "burrow" (only meaningful for TRAVERSAL forms)
    """
    if form_type is not None and form_type not in (TRAVERSAL, BATTLE):
        raise ValueError(f"form_type must be {TRAVERSAL!r} or {BATTLE!r}, not {form_type!r}")
    if movement is not None and movement not in MOVEMENTS:
        raise ValueError(f"movement must be one of {MOVEMENTS}, not {movement!r}")
    return _filter(ORIGIN_FORM_POOL, species, ranged,
                   lambda f: (form_type is None or f.type == form_type)
                   and (movement is None or f.movement == movement))
