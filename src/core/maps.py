"""Battle maps as JSON files, so a map painted once (or made by a script, like a circle) can be loaded
into any Tactics battle.

A map file is either a plain list of rows of tile numbers (core.grid.SquareType: 0 void, 1 Default,
2 Difficult, 3 Dangerous), or an object:

    {"cells": [[0, 1, 1, ...], ...], "ally_zone": [[row, col], ...]}

`ally_zone` (optional) is the DM's party start zone: the tiles the party may start the battle on
(see core.battle_setup.new_battle). Rows shorter than the longest are padded with void.
"""
from __future__ import annotations

import json
from pathlib import Path

from core.grid import Grid, SquareType

MIN_MAP_SIZE, MAX_MAP_SIZE = 2, 40


def map_from_data(data, what: str = "map") -> tuple[Grid, frozenset]:
    """(the Grid, the party start zone) from a map file's parsed JSON. Raises ValueError naming `what`."""
    zone_data = []
    if isinstance(data, dict):
        unknown = set(data) - {"cells", "ally_zone"}
        if unknown:
            raise ValueError(f"{what}: unknown keys {sorted(unknown)} (a map has 'cells' and 'ally_zone')")
        zone_data = data.get("ally_zone") or []
        data = data.get("cells")
    if not isinstance(data, list) or not data or not all(isinstance(row, list) for row in data):
        raise ValueError(f"{what}: 'cells' must be a list of rows, each a list of tile numbers")
    rows, cols = len(data), max(len(row) for row in data)
    for size, axis in ((rows, "rows"), (cols, "columns")):
        if not MIN_MAP_SIZE <= size <= MAX_MAP_SIZE:
            raise ValueError(f"{what}: {size} {axis}; a map has {MIN_MAP_SIZE} to {MAX_MAP_SIZE}")
    valid = {int(t) for t in SquareType}
    for r, row in enumerate(data):
        for c, value in enumerate(row):
            if isinstance(value, bool) or not isinstance(value, int) or value not in valid:
                raise ValueError(f"{what}: tile ({r}, {c}) is {value!r}; tiles are {sorted(valid)} "
                                 "(0 void, 1 Default, 2 Difficult, 3 Dangerous)")
    grid = Grid(cells=[row + [int(SquareType.EMPTY)] * (cols - len(row)) for row in data])
    zone = set()
    if not isinstance(zone_data, list):
        raise ValueError(f"{what}: 'ally_zone' must be a list of [row, col] tiles")
    for tile in zone_data:
        if (not isinstance(tile, list) or len(tile) != 2
                or not all(isinstance(n, int) and not isinstance(n, bool) for n in tile)):
            raise ValueError(f"{what}: 'ally_zone' tile {tile!r} isn't a [row, col] pair")
        r, c = tile
        if not (0 <= r < rows and 0 <= c < cols):
            raise ValueError(f"{what}: 'ally_zone' tile {tile} is off the map")
        zone.add((r, c))
    return grid, frozenset(zone)


def map_to_data(grid: Grid, ally_zone=()) -> dict:
    return {"cells": grid.to_list(), "ally_zone": [list(tile) for tile in sorted(ally_zone)]}


def load_map(path) -> tuple[Grid, frozenset]:
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"{path.name}: {exc}") from exc
    return map_from_data(data, path.name)


def save_map(path, grid: Grid, ally_zone=()) -> None:
    """Written one row per line, so the file still looks like the map."""
    data = map_to_data(grid, ally_zone)
    rows = ",\n".join("    " + json.dumps(row) for row in data["cells"])
    Path(path).write_text('{\n  "cells": [\n' + rows + '\n  ],\n  "ally_zone": '
                          + json.dumps(data["ally_zone"]) + "\n}\n", encoding="utf-8")
