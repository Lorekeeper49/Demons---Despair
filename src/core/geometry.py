"""
Bodies on the battle map, in three dimensions — shared by core.battle and core.cpu, so it can't live
in either. See BATTLE_RULES.md's "Bodies, height and flight" section.
"""
from dataclasses import dataclass

Position = tuple[int, int]


@dataclass(frozen=True)
class Body:
    """Where a combatant's body is, in three dimensions: its top-left tile (`row`, `col`), how many
    rows and columns it covers, the altitude its feet are at (meters off the ground) and how tall it
    is. It covers the meters altitude .. altitude + height - 1."""
    row: int
    col: int
    rows: int = 1
    cols: int = 1
    altitude: int = 0
    height: int = 1

    @property
    def anchor(self) -> Position:
        return self.row, self.col

    @property
    def tiles(self) -> list[Position]:
        return [(self.row + dr, self.col + dc) for dr in range(self.rows) for dc in range(self.cols)]


def oriented(x: int, y: int, facing: str) -> tuple[int, int]:
    """(rows, cols) a body x across and y long covers facing that way: y runs the way it faces."""
    return (y, x) if facing in ("up", "down") else (x, y)


def gap(a_start: int, a_length: int, b_start: int, b_length: int) -> int:
    return max(0, b_start - (a_start + a_length - 1), a_start - (b_start + b_length - 1))


def body_distance(a: Body, b: Body) -> int:
    """Chebyshev distance between the nearest parts of two bodies, height included: 1 means touching
    (diagonals count, and so does one standing right under another), 0 overlapping."""
    return max(gap(a.row, a.rows, b.row, b.rows), gap(a.col, a.cols, b.col, b.cols),
               gap(a.altitude, a.height, b.altitude, b.height))
