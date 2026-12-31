"""The party's d20 bonus: one number the DM sets (the DM Operator screen) that every party member adds
to every d20 they roll, on top of the roll's own bonus: d20 + its bonus + this. It's permanent until
the DM changes it, so it lives in party.json in the saves folder (core/saves.py; never in the
repo). Enemies never get it. See BATTLE_RULES.md's "Rolling"."""
import json

from core.saves import save_file

_PARTY_FILE = save_file("party.json")

_state: dict = {"d20_bonus": 0}

try:
    with open(_PARTY_FILE, "r", encoding="utf-8") as _f:
        _loaded = json.load(_f)
    if isinstance(_loaded.get("d20_bonus"), int) and not isinstance(_loaded.get("d20_bonus"), bool):
        _state["d20_bonus"] = _loaded["d20_bonus"]
except Exception:
    pass  # no file yet (or a broken one): no bonus


def party_d20_bonus() -> int:
    """The bonus every party member adds to every d20."""
    return _state["d20_bonus"]


def set_party_d20_bonus(value: int) -> None:
    """Change it (and save it). Any whole number; a negative one is a penalty."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"the party's d20 bonus must be a whole number, not {value!r}")
    _state["d20_bonus"] = value
    _PARTY_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(_PARTY_FILE, "w", encoding="utf-8") as f:
        json.dump(_state, f, indent=2)


def d20_bonus_for(character) -> int:
    """What `character` adds to a d20 it rolls on top of the roll's own bonus: the party's bonus for a
    party member (anyone with .ally), nothing for anyone else."""
    return _state["d20_bonus"] if character.ally else 0
