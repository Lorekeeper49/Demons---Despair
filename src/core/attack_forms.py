"""AttackForm — a known weapon/attack form — and the pool of ready-made ones."""
from core.species import FORM_POOLS, ORIGIN_FORMS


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

    @property
    def is_traversal(self) -> bool:
        """Traversal forms (only OriginForms can be) are for getting around the map, never attacks."""
        return False

    def __iter__(self):
        yield from vars(self).items()


def form_from_pool(pool: str, name: str) -> "AttackForm":
    """A fresh form (an AttackForm, or an OriginForm for the origin pool) built from an entry of
    one of core.species.FORM_POOLS."""
    return form_from_dict({"name": name, **FORM_POOLS[pool][name]})


def form_from_dict(data: dict) -> AttackForm:
    """A form from its fields: an OriginForm if they include a `type`, otherwise an AttackForm.
    (What `dict(form)` gives back, so exports round-trip.)"""
    data = dict(data)
    if "type" in data:
        data.pop("cost", None)  # an origin form always uses exactly one attack
        return OriginForm(**data)
    return AttackForm(**data)


# Ready-made attack forms by name. Empty for now. (The per-species weapon/origin tables a species
# draws its forms from are in core/species.py's FORM_POOLS.)
ATTACK_FORM_POOL: dict[str, AttackForm] = {}

TRAVERSAL = "TRAVERSAL"
BATTLE = "BATTLE"


class OriginForm(AttackForm):
    def __init__(self, name, type, description, range = 1, bonus = 0, damage_multiplier = 1, heal_multiplier = 1):
        if type not in (TRAVERSAL, BATTLE):
            raise ValueError(f"an origin form's type must be {TRAVERSAL!r} or {BATTLE!r}, not {type!r}")
        super().__init__(name, description, range, bonus, damage_multiplier, heal_multiplier, 1)
        self.type = type

    @property
    def is_traversal(self) -> bool:
        return self.type == TRAVERSAL

    def __iter__(self):
        # `cost` is always 1 and isn't a constructor argument, so it isn't exported.
        for key, value in super().__iter__():
            if key != "cost":
                yield key, value

# Ready-made origin forms by name.
# Origin forms are weird compared to attack forms. Traversal forms can be changed between once per turn in battle, which are used for traversing the map.  Battle forms are used like attack forms, but all use one attack.
# Built from the ORIGIN_FORMS table in core/species.py (name -> fields, including `type`).
ORIGIN_FORM_POOL: dict[str, OriginForm] = {
    name: form_from_dict({"name": name, **params}) for name, params in ORIGIN_FORMS.items()
}
