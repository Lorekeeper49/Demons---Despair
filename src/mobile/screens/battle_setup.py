"""Setting up a battle: Tactics (on a map) or Strategy (no map), the map's size and terrain, and who's on
each team — then Start. A test battle uses temporary copies (core.battle_setup.new_battle), so nothing
that happens in it is saved; any character can be on either team (or both). A real battle's teams are
fixed by each character's class."""
from __future__ import annotations

from kivy.graphics import Color, Line, Rectangle
from kivy.metrics import dp
from kivy.uix.widget import Widget

from core.battle import BattleType
from core.battle_setup import (
    MAX_GRID_SIZE, MIN_GRID_SIZE, TERRAIN_COLORS, TERRAIN_LABELS, display_name, new_battle, painted_grid,
)
from core.grid import SquareType
from core.store import characters
from mobile import theme
from mobile.screens.base import Page
from mobile.widgets import Btn, Chip, Column, Flow, Picker, Row, Text, heading, hint

SIZES = {n: str(n) for n in range(MIN_GRID_SIZE, MAX_GRID_SIZE + 1)}


class MapPainter(Widget):
    """The map as a grid of tiles; touching (or dragging over) a tile paints it with the brush."""

    def __init__(self, picks: dict, **kw):
        super().__init__(size_hint_y=None, **kw)
        self.picks = picks
        self.bind(width=self.redraw, pos=self.redraw)
        self.redraw()

    def tile_size(self) -> float:
        return min(dp(32), (self.width - dp(2)) / max(self.picks["cols"], 1))

    def redraw(self, *_):
        rows, cols, size = self.picks["rows"], self.picks["cols"], self.tile_size()
        self.height = rows * size + dp(2)
        self.canvas.clear()
        with self.canvas:
            for r in range(rows):
                for c in range(cols):
                    x, y = self.x + c * size, self.top - (r + 1) * size
                    Color(*theme.rgba(TERRAIN_COLORS[self.picks["terrain"].get((r, c), SquareType.DEFAULT)]))
                    Rectangle(pos=(x + 1, y + 1), size=(size - 2, size - 2))
                    Color(*theme.BORDER_LIGHT)
                    Line(rectangle=(x + 1, y + 1, size - 2, size - 2), width=1)

    def tile_at(self, touch) -> tuple[int, int] | None:
        size = self.tile_size()
        col, row = int((touch.x - self.x) // size), int((self.top - touch.y) // size)
        if 0 <= row < self.picks["rows"] and 0 <= col < self.picks["cols"]:
            return row, col
        return None

    def paint_at(self, touch) -> bool:
        tile = self.tile_at(touch)
        if tile is None:
            return False
        if self.picks["terrain"].get(tile, SquareType.DEFAULT) != self.picks["brush"]:
            self.picks["terrain"][tile] = self.picks["brush"]
            self.redraw()
        return True

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos) and self.paint_at(touch):
            touch.grab(self)
            return True
        return super().on_touch_down(touch)

    def on_touch_move(self, touch):
        if touch.grab_current is self:
            self.paint_at(touch)
            return True
        return super().on_touch_move(touch)

    def on_touch_up(self, touch):
        if touch.grab_current is self:
            touch.ungrab(self)
            return True
        return super().on_touch_up(touch)


class BattleSetupScreen(Page):
    test = False

    def __init__(self, **kw):
        super().__init__(**kw)
        self.reset()

    def reset(self) -> None:
        self.picks = {"type": BattleType.TACTICS, "allies": [], "enemies": [], "rows": 6, "cols": 6,
                      "terrain": {}, "brush": SquareType.DIFFICULT, "fallen_leave": False}

    def refresh(self) -> None:
        self.title_text = "TEST BATTLE" if self.test else "BATTLE"
        self.title_label.color = theme.GOLD if self.test else theme.RED
        # Forget picks of characters that are gone, and (for a real battle) on the wrong side.
        for group, side in (("allies", True), ("enemies", False)):
            self.picks[group] = [c for c in self.picks[group]
                                 if c in characters and not c.dead and (self.test or c.ally is side)]
        super().refresh()

    def build_body(self, body: Column) -> None:
        app = self.app
        if app.battle is not None:
            body.add_widget(hint("A battle is already going on."))
            body.add_widget(Btn("Back to the battle", lambda: app.go("battle")))
            return
        picks = self.picks
        body.add_widget(Text("New Test Battle" if self.test else "New Battle", color=theme.RED, size=theme.HEADING,
                             bold=True, font=theme.TITLE_FONT))
        if self.test:
            body.add_widget(hint("Pick any characters for either team — a character can even be on both. Everyone "
                                 "is a temporary copy, so nothing that happens in this battle is saved. A character "
                                 "on the other side than its own plays as that side's version of itself."))
        kinds = Row()
        for label, kind in (("Tactics (grid)", BattleType.TACTICS), ("Strategy (no grid)", BattleType.STRATEGY)):
            kinds.add_widget(Chip(label, active=picks["type"] is kind,
                                  on_press=lambda kind=kind: self.set_pick("type", kind)))
        body.add_widget(kinds)

        if picks["type"] is BattleType.TACTICS:
            size = Row()
            size.add_widget(Picker(SIZES, picks["rows"], lambda n: self.set_pick("rows", n), label="Rows"))
            size.add_widget(Picker(SIZES, picks["cols"], lambda n: self.set_pick("cols", n), label="Columns"))
            body.add_widget(size)
            body.add_widget(heading("Map"))
            body.add_widget(hint("Pick a brush, then tap or drag over tiles to paint them."))
            brushes = Flow()
            for terrain, label in TERRAIN_LABELS.items():
                brushes.add_widget(Chip(label, active=picks["brush"] == terrain,
                                        on_press=lambda terrain=terrain: self.set_pick("brush", terrain)))
            brushes.add_widget(Chip("Clear", active=False, on_press=self.clear_map))
            body.add_widget(brushes)
            body.add_widget(MapPainter(picks))

        body.add_widget(Chip("Fallen party leave till the end",
                             active=picks["fallen_leave"],
                             on_press=lambda: self.set_pick("fallen_leave", not picks["fallen_leave"])))

        for group, title, side in (("allies", "Allies", True), ("enemies", "Enemies", False)):
            body.add_widget(heading(title))
            # The dead can't fight (not even in a test battle).
            on_side = [c for c in characters if not c.dead and (self.test or c.ally is side)]
            if not on_side:
                body.add_widget(hint("No saved characters." if self.test
                                     else f"No saved {'party-side' if side else 'enemy'} characters."))
            chips = Flow()
            for c in on_side:
                label = display_name(c) if c.controller == "player" else f"{display_name(c)} ({c.role})"
                chips.add_widget(Chip(label, active=c in picks[group],
                                      on_press=lambda c=c, group=group: self.toggle(group, c)))
            body.add_widget(chips)

        body.add_widget(Btn("Start Test Battle" if self.test else "Start Battle", lambda: app.spawn(self.start())))

    def set_pick(self, key: str, value) -> None:
        self.picks[key] = value
        self.refresh()

    def clear_map(self) -> None:
        self.picks["terrain"].clear()
        self.refresh()

    def toggle(self, group: str, character) -> None:
        chosen = self.picks[group]
        chosen.remove(character) if character in chosen else chosen.append(character)
        self.refresh()

    async def start(self) -> None:
        app, picks = self.app, self.picks
        if app.battle is not None:
            return
        # In the roster's order, so who starts where doesn't depend on the order they were picked in.
        allies = [c for c in characters if c in picks["allies"]]
        enemies = [c for c in characters if c in picks["enemies"]]
        try:
            battle = new_battle(picks["type"], allies, enemies, test=self.test, fallen_leave=picks["fallen_leave"],
                                grid=painted_grid(picks["rows"], picks["cols"], picks["terrain"]))
            app.battle, app.battle_is_test = battle, self.test  # claimed now, so a second tap can't start another
            await battle.start()
        except ValueError as exc:
            app.battle = None
            app.notify(str(exc), "negative")
            return
        except BaseException:
            app.battle = None
            raise
        app.cpu_stalled = False
        self.reset()
        app.go("battle")
