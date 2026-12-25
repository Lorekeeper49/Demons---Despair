"""
Shapeshift — a form a Skinwalker can take — and the pool of every one there is.

A Skinwalker that kills something gains that creature's shapeshift (see Battle._note_kill and
DemonCharacter.learn_shapeshift); in battle it can turn into any it has, once per turn, like an
Origin switching traversal form. A shapeshift is a whole body: its own attacks (which replace the
Skinwalker's own while it's in that shape), speed, way of moving, affinities and size (x by y by z).

Ready-made shapeshifts are JSON files, one per creature, in the project's shapeshifts/ folder (next
to forms/ and species/): the constructor arguments as keys. `aliases` are other names the same
creature goes by ("Bear" for "Brown Bear"), so a kill or an old save naming it that way still counts.
The species in core.species.UNSHAPESHIFTABLE_SPECIES never give a shapeshift, whatever the pool says.
"""
import json
from pathlib import Path

from core.attack_forms import MOVEMENTS, WALK, AttackForm, form_from_dict
from core.constants import ALL_ELEMENTS, ELEMENT_AFFINITIES
from core.species import UNSHAPESHIFTABLE_SPECIES
from core.paths import data_path

ANIMAL = "animal"
MYTHICAL = "mythical"
KINDS = (ANIMAL, MYTHICAL)


class Shapeshift:
    """`size` is {"x": tiles across, "y": tiles long, "z": meters tall}: x is across the way the body
    faces and y along it, so it turns with the body (see core.battle.Body); a plain number N means N
    by N by N. `speed_bonus` is added to the Skinwalker's own speed (it can be negative). `movement` is
    one of core.attack_forms.MOVEMENTS. `affinities` (element -> affinity; anything unlisted is
    normal) are taken on as a turn ends in this shape, like an Origin's traversal form. `needs_water`
    (a sea creature): it can only be taken on with its body on Water, and out of Water it's beached —
    it can't move until it changes form (core.battle's _in_water)."""

    def __init__(
        self,
        name: str,
        description: str,
        kind: str,
        attacks: list,
        *,
        size: int | dict = 1,
        speed_bonus: int = 0,
        movement: str = WALK,
        affinities: dict = None,
        aliases: list[str] = None,
        needs_water: bool = False,
    ):
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}, not {kind!r}")
        size = checked_size(size)
        if movement not in MOVEMENTS:
            raise ValueError(f"movement must be one of {MOVEMENTS}, not {movement!r}")
        if not isinstance(needs_water, bool):
            raise ValueError(f"needs_water must be true or false, not {needs_water!r}")
        if not attacks:
            raise ValueError("a shapeshift needs at least one attack")
        affinities = dict(affinities or {})
        for element, affinity in affinities.items():
            if element not in ALL_ELEMENTS or affinity not in ELEMENT_AFFINITIES:
                raise ValueError(f"bad affinity: {element!r}: {affinity!r}")
        self.name = name
        self.description = description
        self.kind = kind
        self.attacks: list[AttackForm] = [form_from_dict(a) if isinstance(a, dict) else a for a in attacks]
        if any(a.is_traversal for a in self.attacks):
            raise ValueError("a shapeshift's attacks can't be traversal forms")
        self.size = size
        self.speed_bonus = speed_bonus
        self.movement = movement
        self.affinities = affinities
        self.aliases = list(aliases or [])
        self.needs_water = needs_water

    @property
    def dimensions(self) -> tuple[int, int, int]:
        """(x, y, z)."""
        return self.size["x"], self.size["y"], self.size["z"]

    def __iter__(self):
        for key, value in vars(self).items():
            yield key, [dict(a) for a in value] if key == "attacks" else value


def checked_size(size) -> dict:
    """{"x", "y", "z"}, each a whole number of at least 1, from that or from a plain number."""
    if isinstance(size, int) and not isinstance(size, bool):
        size = {"x": size, "y": size, "z": size}
    if not isinstance(size, dict) or set(size) != {"x", "y", "z"}:
        raise ValueError(f'size must be {{"x": .., "y": .., "z": ..}} or a whole number, not {size!r}')
    for axis, value in size.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"size {axis} must be a whole number of at least 1, not {value!r}")
    return dict(size)


_SHAPESHIFTS_DIR = data_path("shapeshifts")


def load_shapeshift_pool(directory: Path = _SHAPESHIFTS_DIR) -> dict[str, Shapeshift]:
    """Every *.json under `directory`, by name. A bad file (invalid JSON, missing or unknown fields, a
    bad kind/size/movement/affinity or attack, a name or alias used twice) raises a ValueError naming
    the file."""
    directory = Path(directory)
    pool: dict[str, Shapeshift] = {}
    seen: dict[str, str] = {}
    for path in sorted(directory.rglob("*.json")):
        where = path.relative_to(directory).as_posix()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("expected a JSON object")
            shapeshift = Shapeshift(**data)
        except (ValueError, TypeError) as exc:  # json.JSONDecodeError is a ValueError
            raise ValueError(f"{where}: {exc}") from exc
        for name in (shapeshift.name, *shapeshift.aliases):
            if name.lower() in seen:
                raise ValueError(f"{where}: {name!r} is already taken ({seen[name.lower()]})")
            seen[name.lower()] = where
        pool[shapeshift.name] = shapeshift
    return pool


# Every shapeshift, by name.
SHAPESHIFT_POOL: dict[str, Shapeshift] = load_shapeshift_pool()


def canonical_shapeshift(name: str | None) -> str | None:
    """The SHAPESHIFT_POOL name that `name` refers to (its name or an alias, any case), or None — also
    None for any species in UNSHAPESHIFTABLE_SPECIES."""
    wanted = (name or "").strip().lower()
    if not wanted or wanted in {s.lower() for s in UNSHAPESHIFTABLE_SPECIES}:
        return None
    for shapeshift in SHAPESHIFT_POOL.values():
        if wanted == shapeshift.name.lower() or wanted in (a.lower() for a in shapeshift.aliases):
            return shapeshift.name
    return None


def with_article(name: str) -> str:
    """"a Wolf", "an Eagle"."""
    return f"{'an' if name[:1].lower() in 'aeiou' else 'a'} {name}"


def filter_shapeshifts(*, kind: str = None, size: tuple = None, movement: str = None) -> dict[str, Shapeshift]:
    """The SHAPESHIFT_POOL entries matching every filter given (one left as None doesn't limit
    anything): `kind` "animal" or "mythical", an exact `size` (x, y, z), a `movement`."""
    return {
        name: s for name, s in SHAPESHIFT_POOL.items()
        if (kind is None or s.kind == kind) and (size is None or s.dimensions == tuple(size))
        and (movement is None or s.movement == movement)
    }
