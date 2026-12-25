from __future__ import annotations

from enum import IntEnum
from typing import Iterator


class SquareType(IntEnum):
    """
    Terrain type for each cell in a Grid.

    To add a new type, append a value here — nothing else changes.

    0 is reserved for EMPTY (void / off-map) and is never rendered.
    All positive values are renderable terrain.
    """
    EMPTY     = 0   # void / off-map — cell exists in the array but isn't part of the map
    DEFAULT   = 1   # standard traversable terrain
    DIFFICULT = 2   # costs extra movement to enter
    DANGEROUS = 3   # deals damage on entry
    WATER     = 4   # sea creatures' shapeshifts (needs_water) need it


# What terrain does in battle (core.battle reads these). The numbers are placeholders: this is the
# one spot to change them. A type with no entry in TERRAIN_MOVE_COST can't be walked on (EMPTY).
TERRAIN_MOVE_COST: dict[SquareType, int] = {
    SquareType.DEFAULT: 1,
    SquareType.DIFFICULT: 2,
    SquareType.DANGEROUS: 1,
    SquareType.WATER: 1,      # PLACEHOLDER: costs what Default ground does
}
DANGEROUS_DAMAGE_FRACTION = 0.1      # of the victim's max health, per Dangerous tile entered
DANGEROUS_DAMAGE_ELEMENT = "BASIC"   # goes through affinities and Defense like any other damage

# Bodies, flight and sprinting (core.battle reads these too). The size of anyone not in a shapeshift,
# as (x, y, z): x tiles across, y tiles long (along the way it faces), z meters tall.
CHARACTER_SIZE = (1, 1, 1)
TAKEOFF_SPEED = 25          # a flyer needs this much speed to take off, or to be sprinting
SPRINT_AP_COST = 3
SPRINT_SPEED_MULTIPLIER = 2
MAX_ALTITUDE = 10           # PLACEHOLDER: how high (meters) anything can fly; None = no ceiling
FALL_DAMAGE_FRACTION = 0.05  # PLACEHOLDER: of max health, per meter fallen
FALL_DAMAGE_ELEMENT = "BASIC"


class Grid:
    """
    A 2D grid of SquareType cells backed by a list of rows.

    Quick-access patterns::

        grid[row][col]          # read via __getitem__
        grid.get(row, col)      # same, but bounds-checked
        grid.set(row, col, t)   # write a single cell

    Cells default to SquareType.DEFAULT on construction unless overridden.
    """

    def __init__(
        self, *,
        rows: int | None = None,
        cols: int | None = None,
        default: SquareType | int = 0,
        cells: list[list[SquareType | int]] | None = None,
    ) -> None:
        fill = SquareType(default)
        if cells is not None:
            self.rows = rows if rows is not None else len(cells)
            self.cols = cols if cols is not None else max((len(row) for row in cells), default=0)
            self._cells: list[list[SquareType]] = [
                [SquareType(v) for v in row] + [fill] * (self.cols - len(row))
                for row in cells
            ]
            if self.rows > len(cells):
                self._cells.extend([[fill] * self.cols for _ in range(self.rows - len(cells))])
        else:
            if rows is None or cols is None:
                raise ValueError("provide either 'cells' or both 'rows' and 'cols'")
            self.rows = rows
            self.cols = cols
            self._cells = [[fill] * cols for _ in range(rows)]

    # ── Single-cell access ────────────────────────────────────────────────────

    def get(self, row: int, col: int) -> SquareType:
        if not (0 <= row < self.rows and 0 <= col < self.cols):
            raise IndexError(f"({row}, {col}) out of bounds for {self}")
        return self._cells[row][col]

    def set(self, row: int, col: int, square_type: SquareType | int) -> None:
        if not (0 <= row < self.rows and 0 <= col < self.cols):
            raise IndexError(f"({row}, {col}) out of bounds for {self}")
        self._cells[row][col] = SquareType(square_type)

    def __getitem__(self, row: int) -> list[SquareType]:
        """Allow grid[row][col] read access."""
        return self._cells[row]

    # ── Bulk operations ───────────────────────────────────────────────────────

    def fill(self, square_type: SquareType | int) -> None:
        """Fill every cell with the same type."""
        t = SquareType(square_type)
        for row in self._cells:
            for i in range(self.cols):
                row[i] = t

    def fill_rect(
        self,
        r1: int, c1: int,
        r2: int, c2: int,
        square_type: SquareType | int,
    ) -> None:
        """Fill a rectangular region (bounds inclusive)."""
        t = SquareType(square_type)
        for r in range(r1, r2 + 1):
            for c in range(c1, c2 + 1):
                self._cells[r][c] = t

    # ── Iteration ─────────────────────────────────────────────────────────────

    def iter_cells(self) -> Iterator[tuple[int, int, SquareType]]:
        """Yield (row, col, type) for every cell."""
        for r, row in enumerate(self._cells):
            for c, t in enumerate(row):
                yield r, c, t

    def iter_rows(self) -> Iterator[tuple[int, list[SquareType]]]:
        """Yield (row_index, row) for each row."""
        yield from enumerate(self._cells)

    # ── Resize ────────────────────────────────────────────────────────────────

    def resize(
        self,
        rows: int,
        cols: int,
        fill: SquareType | int = SquareType.EMPTY,
    ) -> None:
        """
        Resize the grid in-place. New cells are filled with *fill*.
        Existing content within the new bounds is preserved.
        """
        t = SquareType(fill)

        # Adjust column count on existing rows
        for row in self._cells:
            if cols > len(row):
                row.extend([t] * (cols - len(row)))
            elif cols < len(row):
                del row[cols:]

        # Adjust row count
        if rows > self.rows:
            self._cells.extend([[t] * cols for _ in range(rows - self.rows)])
        elif rows < self.rows:
            del self._cells[rows:]

        self.rows = rows
        self.cols = cols

    # ── Serialisation ─────────────────────────────────────────────────────────

    def to_list(self) -> list[list[int]]:
        """Export as a plain int 2D list (JSON / pickle friendly)."""
        return [[int(t) for t in row] for row in self._cells]

    @classmethod
    def from_list(cls, data: list[list[int]]) -> Grid:
        """Reconstruct a Grid from a 2D int list (e.g. loaded from JSON)."""
        return cls(cells=data)

    # ── Dunder ────────────────────────────────────────────────────────────────

    def __repr__(self) -> str:
        return f"Grid({self.rows}×{self.cols})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Grid):
            return NotImplemented
        return self._cells == other._cells
