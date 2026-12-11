"""Battles saved as JSON files (battles/ at the project root): who fights, where the enemies start, the
map and the party's start zone, so the same encounter can be set up again exactly — for playtesting, or
to send somewhere else. Loading one never touches the roster or characters.pkl: everyone in it is built
unregistered (core.characters.unregistered), from the character data in the file.

    {
      "name": "First Battle",
      "notes": "anything",                          (optional)
      "type": "TACTICS" | "STRATEGY",               (optional, TACTICS)
      "fallen_leave": true,                         (optional, false: see Battle's fallen_leave)
      "map": {"cells": [...], "ally_zone": [...]},  (TACTICS: a core.maps map, written out or as a path
                                                     to a map file relative to the project root)
      "allies":  [ <character> or {"character": <character>, "position": [row, col], "facing": "up"} ],
      "enemies": [ the same ]
    }

<character> is what DemonCharacter.to_dict() writes (the Export button's JSON). A position is the
top-left tile of the body; anyone without one is placed by core.battle_setup.new_battle's rules (enemies
down the right edge, DM-run party members into the start zone, players' characters left for them).

A demon's stats, size and Actions come from its type's file in demons/ when it's loaded, not from the
battle file, so rebalancing a demon type reaches every battle that uses it.
"""
from __future__ import annotations

import json
from pathlib import Path

from core.battle import Battle, BattleType
from core.battle_setup import new_battle
from core.maps import load_map, map_from_data
from core.paths import DATA_DIR

_KEYS = {"name", "notes", "type", "fallen_leave", "map", "allies", "enemies"}
_FACINGS = ("up", "down", "left", "right")


def load_battle_file(path, **options) -> Battle:
    """The battle a battle file describes, ready for its unplaced players to be placed and then
    start(). `options` as battle_from_data."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"{path.name}: {exc}") from exc
    return battle_from_data(data, path.name, **options)


def battle_from_data(data: dict, what: str = "battle", *, place_whole_party: bool = False) -> Battle:
    """`place_whole_party`: leave every party member the file doesn't place off the map (not just the
    players'), for whoever plays the party to place them all (Battle.unplaced, then place inside
    Battle.ally_zone) — e.g. a playtest where one person plays every ally."""
    from core.characters import character_from_dict, unregistered

    if not isinstance(data, dict):
        raise ValueError(f"{what}: a battle file is a JSON object")
    unknown = set(data) - _KEYS
    if unknown:
        raise ValueError(f"{what}: unknown keys {sorted(unknown)}")
    try:
        battle_type = BattleType[str(data.get("type", "TACTICS")).upper()]
    except KeyError:
        raise ValueError(f"{what}: 'type' is TACTICS or STRATEGY") from None
    grid, zone = None, frozenset()
    if battle_type is BattleType.TACTICS:
        if "map" not in data:
            raise ValueError(f"{what}: a TACTICS battle needs a 'map'")
        if isinstance(data["map"], str):
            grid, zone = load_map(DATA_DIR / data["map"])
        else:
            grid, zone = map_from_data(data["map"], f"{what}'s map")

    teams, placements = {}, {}
    with unregistered():
        for team in ("allies", "enemies"):
            entries = data.get(team)
            if not isinstance(entries, list) or not entries:
                raise ValueError(f"{what}: '{team}' must be a list of at least one character")
            teams[team] = []
            for i, entry in enumerate(entries):
                label = f"{what}: {team}[{i}]"
                if not isinstance(entry, dict):
                    raise ValueError(f"{label} isn't a character")
                spot = None
                if "character" in entry:
                    extra = set(entry) - {"character", "position", "facing"}
                    if extra:
                        raise ValueError(f"{label}: unknown keys {sorted(extra)}")
                    if "position" in entry:
                        spot = _position(entry["position"], entry.get("facing", "down"), label)
                    entry = entry["character"]
                try:
                    character = character_from_dict(entry)
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"{label}: {exc}") from exc
                teams[team].append(character)
                if spot is not None:
                    placements[(team, character)] = spot
    try:
        battle = new_battle(battle_type, teams["allies"], teams["enemies"], grid=grid,
                            fallen_leave=bool(data.get("fallen_leave", False)), placements=placements,
                            ally_zone=zone)
    except ValueError as exc:
        raise ValueError(f"{what}: {exc}") from exc
    if place_whole_party and battle_type is BattleType.TACTICS:
        for character in teams["allies"]:
            if ("allies", character) not in placements:
                battle.unplace(character)
    return battle


def _position(position, facing, label: str) -> tuple:
    if (not isinstance(position, list) or len(position) != 2
            or not all(isinstance(n, int) and not isinstance(n, bool) for n in position)):
        raise ValueError(f"{label}: 'position' is [row, col]")
    if facing not in _FACINGS:
        raise ValueError(f"{label}: 'facing' is one of {', '.join(_FACINGS)}")
    return tuple(position), facing
