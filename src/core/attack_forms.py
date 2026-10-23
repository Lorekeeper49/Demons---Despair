"""
AttackForm — a known weapon/attack form — and OriginForm, plus the pools of ready-made ones.

Ready-made forms are JSON files, one form per file, in the project's forms/ folder (next to
species/ and actions/): the form's constructor arguments as keys (name, description, range, bonus,
damage_multiplier, ...). A file with a `type` ("TRAVERSAL" or "BATTLE") is an OriginForm and goes in
ORIGIN_FORM_POOL; any other is an AttackForm and goes in ATTACK_FORM_POOL. `can_equip` (optional) is
the list of species that can equip the form; empty means every species can. Which pool a species
draws from is its `form_pool` in core/species.py ("weapons" = ATTACK_FORM_POOL, "origin" =
ORIGIN_FORM_POOL).
"""
import json
from pathlib import Path

from core.species import can_equip_matches
from core.validation import check_cost, repaired_cost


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
        can_equip: list[str] = None,  # species that can equip this form; empty/None means every species can
    ):
        self.name = name
        self.description = description
        self.range = range
        self.bonus = bonus
        self.damage_multiplier = damage_multiplier
        self.heal_multiplier = heal_multiplier
        self.cost = cost  # attacks-for-the-turn a single use spends; at least 1 (see the property)
        self.can_equip = list(can_equip or [])  # a copy: a shared list would be shared by every form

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
    # Origin forms are weird compared to attack forms. Traversal forms can be changed between once per
    # turn in battle, which are used for traversing the map (even in battle they're not for fighting).
    # Battle forms are used like attack forms, but all use one attack.
    def __init__(self, name, type, description, range = 1, bonus = 0, damage_multiplier = 1, heal_multiplier = 1,
                 can_equip = None):
        if type not in (TRAVERSAL, BATTLE):
            raise ValueError(f"an origin form's type must be {TRAVERSAL!r} or {BATTLE!r}, not {type!r}")
        super().__init__(name, description, range, bonus, damage_multiplier, heal_multiplier, 1, can_equip)
        self.type = type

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

_FORMS_DIR = Path(__file__).parent.parent.parent / "forms"


def load_form_pools(directory: Path = _FORMS_DIR) -> tuple[dict[str, AttackForm], dict[str, OriginForm]]:
    """(attack forms, origin forms) from every *.json in `directory`, each by name. A bad file (not
    valid JSON, missing fields, a cost below 1, a bad type, a name used twice — across both kinds)
    raises a ValueError that names the file."""
    attack: dict[str, AttackForm] = {}
    origin: dict[str, OriginForm] = {}
    seen: dict[str, str] = {}
    for path in sorted(Path(directory).glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("expected a JSON object")
            form = form_from_dict(data)
        except (ValueError, TypeError) as exc:  # json.JSONDecodeError is a ValueError
            raise ValueError(f"{path.name}: {exc}") from exc
        if form.name in seen:
            raise ValueError(f"{path.name}: there is already a form called {form.name!r} ({seen[form.name]})")
        seen[form.name] = path.name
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
    """The forms in `pool` ("weapons" or "origin") that `species` can equip, by name."""
    return {
        name: form for name, form in FORM_POOLS[pool].items()
        if can_equip_matches(form.can_equip, [species] if species else [])
    }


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
    *, species: list[str] = None, ranged: bool = None, multi_attack: bool = None,
) -> dict[str, AttackForm]:
    """The ATTACK_FORM_POOL entries matching every filter given (one left as None / empty doesn't
    limit anything). Returns a dict of forms by name.

    species       — equippable by at least one of these species (a form with no `can_equip` is
                    equippable by every species)
    ranged        — True: reaches past melee (range > 1); False: melee only
    multi_attack  — True: each use spends more than one attack; False: exactly one
    """
    return _filter(ATTACK_FORM_POOL, species, ranged,
                   lambda f: multi_attack is None or (f.cost > 1) == multi_attack)


def filter_origin_forms(
    *, species: list[str] = None, form_type: str = None, ranged: bool = None,
) -> dict[str, OriginForm]:
    """The ORIGIN_FORM_POOL entries matching every filter given. Returns a dict of forms by name.

    species    — equippable by at least one of these species (no `can_equip` = every species)
    form_type  — "TRAVERSAL" (for getting around the map) or "BATTLE" (used like an attack form)
    ranged     — True: range > 1; False: range 1 (only meaningful for BATTLE forms)
    """
    if form_type is not None and form_type not in (TRAVERSAL, BATTLE):
        raise ValueError(f"form_type must be {TRAVERSAL!r} or {BATTLE!r}, not {form_type!r}")
    return _filter(ORIGIN_FORM_POOL, species, ranged, lambda f: form_type is None or f.type == form_type)
