"""A battle in progress — the phone version of desktop/pages/battle.py, laid out the same way over the same
core.battle.Battle: the turn header and turn order, everyone's card (tap one for its affinities), the map,
what the CPU just did, then one button per kind of thing to do — Attack / Action / Item / Take control /
Guard — each opening its own panel, the traversal / shapeshift / movement panels, and the log.

The map (Tactics) always shows where the person whose turn it is can move: tap a lit tile to go there,
free until they act (Battle.reposition — the move counts when they attack, use an Action or end the
turn), and tap the dashed tile to go back. Tapping someone picks them as the target of the Attack or
Action being set up (before either is open, it starts an attack on them); a long press on anyone shows
their affinities, as hovering does on the desktop. An area Action is aimed by "Aim on the map", then a
tap. What a hit, heal, ailment or miss did floats over whoever it happened to for a few seconds.

CPU turns are played by one asyncio loop (DemonsApp.cpu_loop), one visible step at a time, waiting as long
as the enemy speed says (or for Next) while the controls stay hidden; it pauses when this screen isn't
showing and picks up when it is again. A person's dice — including a counter during a CPU's turn — come
up in the roll popup (mobile/roll_popup).

`TableBattleScreen` is the same screen over the DM's battle, at a table (core/table_battle.py): it opens by
itself, has the controls on this player's own turns only, and lets them place their characters at the start."""
from __future__ import annotations

import asyncio
import time

from kivy.clock import Clock
from kivy.core.text import Label as CoreLabel
from kivy.graphics import Color, Ellipse, Line, Rectangle, RoundedRectangle
from kivy.metrics import dp, sp
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.widget import Widget
from kivy.utils import escape_markup

from core.attack_forms import FLY
from core.battle import Battle, BattleType
from core.battle_setup import (
    AFFINITY_COLORS, ENEMY_SPEEDS, FACING_ARROWS, MAX_QUIET_CPU_TURNS, NO_ELEMENT, TERRAIN_COLORS,
    action_messages, affinities, area_summary, display_name, enemy_speed, enemy_step_delay, first_elements,
    health_text, hit_messages, picked_targets, placement_message, places_themselves, refusal_message, settled,
    step_report, take_popups, target_limit, toggle_target, turn_pick_for,
)
from core.cpu.levels import level_for
from core.describe import (
    action_hit_badges, action_reach_badges, ailments_text, area_text, attack_cost_note, attacks_text,
    form_hit_badges, shapeshift_summary, traversal_effects,
)
from core.grid import MAX_ALTITUDE, SPRINT_AP_COST, SPRINT_SPEED_MULTIPLIER, TAKEOFF_SPEED
from core.i18n import options, save_options
from core.shapeshifts import SHAPESHIFT_POOL, with_article
from mobile import theme
from mobile.screens.base import Page
from mobile.widgets import (
    Bar, Btn, CardButton, Chip, Column, Flow, Picker, Row, Tag, Text, card, heading, hint, paint,
)

LOG_LINES = 30
LONG_PRESS = 0.45   # seconds held on the map before it shows who's there instead of tapping
WAIT_TICK = 0.1     # how often a CPU wait looks at Next and the speed setting
POPUP_DELAY = 0.15  # after a redraw, before the pop-ups go up
POPUP_RISE, POPUP_SECONDS = 2.4, 3.1  # how long one rises, and how long it stays (fading for the last 0.4 s)


class _ScreenGone(Exception):
    """The battle screen isn't showing, or it's a different battle now: the CPU loop stops at this step."""


def _glyph(text: str, size: float, color, *, font: str | None = None):
    """A text texture to draw on a canvas."""
    label = CoreLabel(text=text, font_size=size, color=color, bold=True, **({"font_name": font} if font else {}))
    label.refresh()
    return label.texture


def _hex(color: str) -> str:
    return color.lstrip("#")


def _side_color(character) -> str:
    return "77dd77" if character.ally else "ff8888"


class TapCard(ButtonBehavior, Column):
    """A card that does something when tapped (everyone's card: shows their affinities)."""


class Board(Widget):
    """The battle map: terrain, everyone's body (a big one covers all its tiles; a flyer is drawn
    nudged up-right with its height), which way they face, picked targets (gold), the movement ring
    (blue) with where the move started (dashed), and an area Action's circle (gold)."""

    def __init__(self, screen: "BattleScreen", *, interactive: bool, **kw):
        super().__init__(size_hint_y=None, **kw)
        self.screen = screen
        self.interactive = interactive
        self.bind(width=self.redraw, pos=self.redraw)

    @property
    def battle(self) -> Battle:
        return self.screen.battle

    def tile_size(self) -> float:
        return min(dp(44), self.width / max(self.battle.grid.cols, 1))

    def redraw(self, *_):
        battle = self.battle if self.screen.app else None
        if battle is None or battle.grid is None:
            return
        grid, size = battle.grid, self.tile_size()
        self.height = grid.rows * size
        placing = not battle.started  # (a player's, before the DM's battle starts: TableBattleScreen)
        zone = battle.ally_zone if placing and battle.ally_zone else ()
        current = None if placing else battle.current.character
        pick = self.screen.pick if self.interactive and not placing else None
        aiming = bool(pick and pick["aiming"] and pick["action"] is not None)
        ring = set(battle.reposition_routes(current)) if self.interactive and not aiming and not placing else set()
        start = battle.move_start(current) if self.interactive and not placing else None
        targets = set(map(id, picked_targets(battle, pick))) if pick else set()
        in_area = set() if placing else self.screen.area_preview(battle)
        self.canvas.clear()
        with self.canvas:
            for r in range(grid.rows):
                for c in range(grid.cols):
                    x, y = self.x + c * size, self.top - (r + 1) * size
                    Color(*theme.rgba(TERRAIN_COLORS.get(grid.get(r, c), "#1a1a1a")))
                    Rectangle(pos=(x + 1, y + 1), size=(size - 2, size - 2))
                    if (r, c) in ring:
                        Color(*theme.rgba("#468cdc", 0.32))
                        Rectangle(pos=(x + 1, y + 1), size=(size - 2, size - 2))
                    if (r, c) in zone:
                        Color(*theme.rgba("#3c9d3c"))
                        Line(rectangle=(x + 2, y + 2, size - 4, size - 4), width=dp(1))
                    if (r, c) in in_area:
                        Color(*theme.rgba("#ddaa44", 0.25))
                        Rectangle(pos=(x + 1, y + 1), size=(size - 2, size - 2))
                        Color(*theme.rgba("#ddaa44"))
                        Line(rectangle=(x + 1, y + 1, size - 2, size - 2), width=dp(1))
                    if (r, c) == start:
                        Color(*theme.SKY)
                        Line(rectangle=(x + 2, y + 2, size - 4, size - 4), dash_length=dp(4), dash_offset=dp(3))
            for combatant in sorted((c for c in battle.combatants if c.position is not None and battle.in_fight(c.character)),
                                    key=lambda c: c.altitude):
                self._draw_body(battle, combatant, size, targeted=id(combatant.character) in targets)

    def _box(self, battle: Battle, character, size: float):
        """Where `character`'s token is drawn: (x, y, width, height, top), in this widget's coordinates."""
        body = battle.body_of(character)
        nudge = dp(5) if body.altitude else 0
        x = self.x + body.col * size + dp(4) + nudge
        top = self.top - body.row * size - dp(4) + nudge
        w, h = body.cols * size - dp(8), body.rows * size - dp(8)
        return x, top - h, w, h, top

    def _draw_body(self, battle: Battle, combatant, size: float, *, targeted: bool) -> None:
        character = combatant.character
        body = battle.body_of(character)
        x, y, w, h, top = self._box(battle, character, size)
        round_ = (body.rows, body.cols) == (1, 1)
        knocked_out = battle.is_knocked_out(character)  # still there, still targetable: drawn dark
        Color(*(theme.rgba("#2a4a2a") if knocked_out else theme.rgba("#3c9d3c") if character.ally else theme.RED))
        if round_:
            Ellipse(pos=(x, y), size=(w, h))
        else:
            RoundedRectangle(pos=(x, y), size=(w, h), radius=[dp(8)])
        edge = None
        if targeted:
            edge = (theme.rgba("#ffd54a"), dp(2.5))
        elif battle.started and character is battle.current.character:
            edge = (theme.TEXT, dp(1.5))
        if edge is not None:
            Color(*edge[0])
            if round_:
                Line(ellipse=(x, y, w, h), width=edge[1])
            else:
                Line(rounded_rectangle=(x, y, w, h, dp(8)), width=edge[1])
        letter = _glyph(display_name(character)[:1].upper(), sp(12 + 3 * (min(body.rows, body.cols) - 1)), theme.TEXT)
        Color(1, 1, 1, 1)
        Rectangle(texture=letter, pos=(x + (w - letter.width) / 2, y + (h - letter.height) / 2), size=letter.size)
        arrow = _glyph(FACING_ARROWS[combatant.facing], sp(9), theme.rgba("#cccccc"), font=theme.SYMBOL_FONT)
        ax, ay = {"up": (x + (w - arrow.width) / 2, top - arrow.height / 2),
                  "down": (x + (w - arrow.width) / 2, y - arrow.height / 2),
                  "left": (x - arrow.width / 2, y + (h - arrow.height) / 2),
                  "right": (x + w - arrow.width / 2, y + (h - arrow.height) / 2)}[combatant.facing]
        Rectangle(texture=arrow, pos=(ax, ay), size=arrow.size)
        if body.altitude:
            up = _glyph(f"↑{body.altitude}", sp(9), theme.SKY, font=theme.SYMBOL_FONT)
            Rectangle(texture=up, pos=(x + w - up.width / 2, y - up.height / 2), size=up.size)

    def token_top(self, character) -> tuple[float, float] | None:
        """The middle of the top of `character`'s token, in window coordinates (None if it's not on the map)."""
        battle = self.battle
        if battle is None or battle._combatant_for(character).position is None or not battle.in_fight(character):
            return None
        x, _y, w, _h, top = self._box(battle, character, self.tile_size())
        return self.to_window(x + w / 2, top)

    def tile_at(self, pos) -> tuple[int, int] | None:
        size = self.tile_size()
        col, row = int((pos[0] - self.x) // size), int((self.top - pos[1]) // size)
        grid = self.battle.grid
        return (row, col) if 0 <= row < grid.rows and 0 <= col < grid.cols else None

    # A tap does what clicking does on the desktop; holding shows who's there. Taps are handled when the
    # finger comes up, so a long press can be told apart (and a drag is the scroll view's, not ours).
    def on_touch_down(self, touch):
        if not self.collide_point(*touch.pos) or self.battle is None:
            return super().on_touch_down(touch)
        tile = self.tile_at(touch.pos)
        if tile is None:
            return super().on_touch_down(touch)
        touch.grab(self)
        touch.ud["board_tile"] = tile
        touch.ud["board_hold"] = Clock.schedule_once(lambda *_: self._held(touch, tile), LONG_PRESS)
        return True

    def _held(self, touch, tile) -> None:
        touch.ud["board_held"] = True
        self.screen.show_info_at(tile)

    def on_touch_up(self, touch):
        if touch.grab_current is not self:
            return super().on_touch_up(touch)
        touch.ungrab(self)
        hold = touch.ud.pop("board_hold", None)
        if hold is not None:
            hold.cancel()
        tile = touch.ud.pop("board_tile", None)
        if tile is not None and self.interactive and not touch.ud.get("board_held"):
            self.screen.tap_tile(tile)
        return True


class BattleScreen(Page):
    title_text = "BATTLE"

    def __init__(self, **kw):
        super().__init__(**kw)
        self.busy = False          # an action is waiting on dice: don't start another
        self.pick: dict | None = None  # what the person whose turn it is is setting up (core.battle_setup)
        self.cpu_next = False      # Next was tapped: the CPU's wait is over
        self.board: Board | None = None
        self.cards: dict = {}      # id(character) -> their card, for pop-ups when there's no map
        self.popups_shown: list[str] = []  # every pop-up's text (the walkthrough checks them)
        self._shown_battle = None
        self._held_offset = None

    # ── Screen ───────────────────────────────────────────────────────────────────

    @property
    def battle(self) -> Battle | None:
        return self.app.battle

    @property
    def is_test(self) -> bool:
        return self.app.battle_is_test

    def refresh(self) -> None:
        """Rebuild, keeping the same distance scrolled from the top (the screen's length changes as
        panels open and close; a new battle starts at the top)."""
        battle = self.battle
        self.title_text = "TEST BATTLE" if self.is_test else "BATTLE"
        self.title_label.color = theme.GOLD if self.is_test else theme.RED
        scrollable = self.body.height - self.scroll.height
        offset = (1 - self.scroll.scroll_y) * scrollable if scrollable > 0 and self._shown_battle is battle else 0
        self._shown_battle = battle
        super().refresh()
        self._keep_offset(offset)

    def _keep_offset(self, offset: float) -> None:
        if self._held_offset is not None:
            apply, release = self._held_offset
            self.body.unbind(height=apply)
            release.cancel()

        def apply(*_):
            scrollable = self.body.height - self.scroll.height
            self.scroll.scroll_y = 1 if scrollable <= 0 else max(0.0, min(1.0, 1 - offset / scrollable))

        def stop(*_):
            self.body.unbind(height=apply)
            self._held_offset = None

        apply()
        self.body.bind(height=apply)  # the new body's height settles over the next frames
        self._held_offset = (apply, Clock.schedule_once(stop, 0.4))

    def on_enter(self, *_):
        self.refresh()  # also restarts a CPU loop paused by leaving

    def build_body(self, body: Column) -> None:
        app, battle = self.app, self.battle
        self.board, self.cards = None, {}
        if battle is None:
            body.add_widget(hint("No battle in progress."))
            return
        view = battle.players_view  # the DM's battle, on a player's phone
        if self.is_test:
            body.add_widget(Text("Test battle — everyone here is a temporary copy; nothing that happens is saved "
                                 "to your characters.", color=theme.GOLD, size=theme.SMALL, italic=True))
        if battle.is_over():
            winner = "Party" if battle.winner() == "allies" else "Enemies"
            body.add_widget(Text(f"{winner} win!", color=theme.RED, size=theme.HEADING, bold=True,
                                 font=theme.TITLE_FONT))
            body.add_widget(hint(battle.waiting_for) if view else Btn("End Battle", self.end_battle))
            self.log_panel(body, battle)
            self.show_popups(battle)
            return

        current = battle.current.character
        cpu_acting, watching = False, view and not battle.my_turn
        if not view:
            if not battle.current_is_ai:
                app.cpu_stalled = False
            cpu_acting = watching = battle.current_is_ai and not app.cpu_stalled
            if cpu_acting:
                self.ensure_cpu_loop()

        self.header(body, battle, current, cpu_acting, watching)
        self.turn_order(body, battle)
        cards = Flow(spacing=dp(6))
        for combatant in battle.combatants:
            cards.add_widget(self.combatant_card(battle, combatant.character, combatant.character is current))
        body.add_widget(cards)
        if battle.battle_type is BattleType.TACTICS:
            self.pick = turn_pick_for(self.pick, current) if not watching else self.pick
            self.map_panel(body, battle, current, interactive=not watching)
        self.report_panel(body, battle, cpu_acting=cpu_acting)
        if watching:
            self.log_panel(body, battle)  # the controls come back when it's a person's turn here
            self.show_popups(battle)
            return

        # Anyone still in the fight, knocked-out party members included (to heal them up, or finish them).
        others = [c.character for c in battle.combatants if c.character is not current and battle.in_fight(c.character)]
        self.pick = turn_pick_for(self.pick, current)
        self.turn_controls(body, battle, current, others)
        if current.traversal_forms:
            self.traversal_panel(body, battle, current)
        species = current.species_data
        if species and species.collects_shapeshifts and current.shapeshift_forms:
            self.shapeshift_panel(body, battle, current)
        if battle.battle_type is BattleType.TACTICS:
            self.movement_panel(body, battle, current)
        self.log_panel(body, battle)
        self.show_popups(battle)

    def header(self, body: Column, battle: Battle, current, cpu_acting: bool, watching: bool) -> None:
        name = escape_markup(display_name(current))
        body.add_widget(Text(f"[color=888888]Round {battle.round}[/color]   [b]{name}'s turn[/b]", color=theme.RED,
                             size=theme.BODY + 2, markup=True, font=theme.TITLE_FONT))
        puppeteer = battle.controller_of(current)
        facts = []
        if puppeteer is not None:
            facts.append(f"[color=aa66cc]controlled by {escape_markup(display_name(puppeteer))}[/color]")
        if not battle.players_view or current.ally or battle.my_turn:
            facts += [f"Attacks: {current.attacks_remaining}", f"AP: {current.action_points}",
                      f"[color=666666]Meter: {current.action_meter:.0f}%[/color]"]
        if battle.battle_type is BattleType.TACTICS:
            altitude = battle.altitude_of(current)
            facts.append(f"[color=66aadd]Altitude: {altitude} m[/color]" if altitude else "[color=666666]On the ground[/color]")
            if battle._combatant_for(current).sprinting:
                facts.append("[color=ddaa44][b]Sprinting[/b][/color]")
        body.add_widget(Text("   ".join(facts), color=theme.rgba("#aaaaaa"), size=theme.SMALL + 1, markup=True))
        if cpu_acting:
            level = level_for((puppeteer or current).CPU_diff)
            body.add_widget(Text(f"CPU acting — level {level.number}, {level.name}…", color=theme.AMBER,
                                 size=theme.SMALL + 1, bold=True))
            return
        if watching:
            body.add_widget(Text(battle.waiting_for, color=theme.AMBER, size=theme.SMALL + 1, bold=True))
            return
        buttons = Row()
        if self.app.cpu_stalled and not battle.players_view:
            buttons.add_widget(Btn("End Battle", self.end_battle, primary=False))
        buttons.add_widget(Btn("End Turn", lambda: self.run(self.end_turn(battle))))
        body.add_widget(buttons)

    def turn_order(self, body: Column, battle: Battle) -> None:
        """Who goes when: from the current turn round to it again, with where the next round starts.
        Anyone at 0 health is left out (their turns are skipped)."""
        order = battle.turn_order
        if not order:
            return
        parts, shown = [], 0
        for step in range(len(order)):
            index = (battle.turn_index + step) % len(order)
            character = order[index].character
            if character.health <= 0:
                continue
            if step and index == 0:
                parts.append(f"[color=555555]| Round {battle.round + 1}[/color]")
            elif shown:
                parts.append(f"[color=555555][font={theme.SYMBOL_FONT}]›[/font][/color]")
            name = escape_markup(display_name(character))
            parts.append(f"[color={_side_color(character)}]" + (f"[b][u]{name}[/u][/b]" if step == 0 else name) + "[/color]")
            shown += 1
        body.add_widget(Text("[b][color=888888]Turn order:[/color][/b]  " + " ".join(parts), size=theme.SMALL + 1,
                             markup=True))

    def combatant_card(self, battle: Battle, c, is_current: bool) -> Column:
        alive = c.health > 0
        standing = battle.standing_of(c)
        status = {"knocked_out": "  (knocked out)", "out": "  (out)", "dead": "  (dead)"}.get(standing, "")
        entry = paint(TapCard(padding=dp(8), spacing=dp(2)), theme.CARD, radius=dp(8),
                      border=theme.RED if is_current else theme.BORDER_LIGHT)
        entry.bind(on_release=lambda *_: self.show_info([c]))
        entry.size_hint_x = None
        entry.width = dp(150)
        entry.opacity = 1.0 if alive else 0.6 if standing == "knocked_out" else 0.35
        marks = (" [color=4488cc](guarding)[/color]" if c.guarding else "") + \
                (" [color=aa66cc](controlled)[/color]" if c.controlled_by is not None else "")
        entry.add_widget(Text(f"{escape_markup(display_name(c))}{status}{marks}",
                              color=theme.ALLY if c.ally else theme.ENEMY, size=theme.SMALL + 1, bold=True,
                              markup=True))
        entry.add_widget(Bar((max(0, c.health) / c.max_health) if c.max_health else 0))
        entry.add_widget(Text(health_text(battle, c), color=theme.DIM, size=theme.SMALL))
        if standing == "knocked_out" and battle.death_gauge_of(c) is not None:
            entry.add_widget(Text(f"death gauge {battle.death_gauge_of(c):.0f}/{c.max_health / 2:.0f}",
                                  color=theme.rgba("#cc4444"), size=theme.SMALL))
        if c.current_shapeshift is not None:
            entry.add_widget(Text(f"as {with_article(c.shapeshift)}", color=theme.rgba("#aa8844"), size=theme.SMALL))
        if battle.battle_type is BattleType.TACTICS and battle.altitude_of(c):
            entry.add_widget(Text(f"{battle.altitude_of(c)} m up", color=theme.SKY, size=theme.SMALL))
        if c.ailments:
            entry.add_widget(Text(ailments_text(c.ailments), color=theme.AMBER, size=theme.SMALL))
        self.cards[id(c)] = entry
        return entry

    def character_card(self, battle: Battle, current, target, *, reach: float | None = None,
                       picked: bool = False) -> Column:
        """Someone in full: health, ailments, distance (and whether `reach` gets there), affinities —
        a picked target, someone an area Action catches, or who a long press found."""
        box = card(padding=dp(8), spacing=dp(3), border=theme.rgba("#ffd54a", 0.4) if picked else theme.BORDER_LIGHT)
        facts = [f"[b][color={_side_color(target)}]{escape_markup(display_name(target))}[/color][/b]"]
        if target.guarding:
            facts.append("[color=4488cc]guarding[/color]")
        if battle.battle_type is BattleType.TACTICS and reach is not None and target is not current:
            distance = battle.distance(current, target)
            if distance is not None:
                facts.append(f"[color=888888]{distance}m away[/color]" if distance <= reach
                             else f"[color=ff6666]{distance}m away, out of range ({reach:g}m)[/color]")
        if battle.battle_type is BattleType.TACTICS and battle.altitude_of(target):
            facts.append(f"[color=66aadd]{battle.altitude_of(target)} m up[/color]")
        box.add_widget(Text("   ".join(facts), size=theme.BODY, markup=True))
        box.add_widget(Bar((max(0, target.health) / target.max_health) if target.max_health else 0))
        box.add_widget(Text(health_text(battle, target)
                            + (f" · {ailments_text(target.ailments)}" if target.ailments else ""),
                            color=theme.DIM, size=theme.SMALL))
        tags = Flow(spacing=dp(4))
        for element, affinity in affinities(battle, target):
            tags.add_widget(Tag(f"{element.title()} {affinity}", theme.rgba(AFFINITY_COLORS.get(affinity, "#888888"))))
        box.add_widget(tags)
        return box

    # ── Map ──────────────────────────────────────────────────────────────────────

    def map_panel(self, body: Column, battle: Battle, current, *, interactive: bool) -> None:
        body.add_widget(heading("Map"))
        if interactive:
            pick = self.pick
            aiming = pick["aiming"] and pick["action"] is not None
            left = battle.movement_remaining(current)
            start = battle.move_start(current)
            if aiming:
                text = f"Tap a tile to aim {pick['action'].name} (up to {pick['action'].range} away)."
            elif start is not None:
                text = (f"Moved, not counted yet: it counts when you attack, use an Action or end your turn. "
                        f"Tap the dashed tile to go back. ({left:.0f}m of movement)")
            elif battle.reposition_routes(current):
                text = f"Tap a lit tile to move ({left:.0f}m of movement). It counts when you act."
            else:
                text = "No movement left this turn." if not left else "Nowhere to move."
            body.add_widget(Text(text, color=theme.rgba("#ddaa44") if aiming or start is not None else theme.DIM,
                                 size=theme.SMALL))
            body.add_widget(hint("Tap someone to pick them as your target; hold on anyone to see their affinities."))
        else:
            body.add_widget(hint("Hold on anyone to see their affinities."))
        self.board = Board(self, interactive=interactive)
        body.add_widget(self.board)

    def area_preview(self, battle: Battle) -> set:
        """The tiles the Action being set up would cover (none if it isn't an area one, or isn't aimed yet)."""
        pick, current = self.pick, battle.current.character
        if pick is None or pick["user"] is not current or pick["mode"] != "action":
            return set()
        action = pick["action"]
        if action is None or not action.area:
            return set()
        return battle.area_tiles(current, action, pick["center"])

    def covering(self, battle: Battle, tile) -> list:
        """Everyone whose body covers `tile`, the highest first."""
        found = [c for c in battle.combatants if c.position is not None and battle.in_fight(c.character)
                 and tile in battle.tiles_of(c.character)]
        return [c.character for c in sorted(found, key=lambda c: c.altitude, reverse=True)]

    def tap_tile(self, tile) -> None:
        """A tap on the map: aim the area Action being aimed, pick (or unpick) whoever's there, or move there."""
        battle = self.battle
        if self.busy or battle is None or battle.is_over():
            return
        if not battle.my_turn if battle.players_view else battle.current_is_ai and not self.app.cpu_stalled:
            return
        current = battle.current.character
        pick = self.pick = turn_pick_for(self.pick, current)
        if pick["aiming"] and pick["action"] is not None:
            pick.update(center=tile, aiming=False)
            self.refresh()
            return
        someone = next((c for c in self.covering(battle, tile) if c is not current), None)
        if someone is not None:
            refused = toggle_target(battle, pick, someone)
            if refused:
                self.app.notify(refused, "info")
            self.refresh()
            return
        if tile in battle.reposition_routes(current) or tile == battle.move_start(current):
            self.run(self.outcome(battle.reposition(current, tile)))

    def show_info_at(self, tile) -> None:
        battle = self.battle
        if battle is not None:
            found = self.covering(battle, tile)
            if found:
                self.show_info(found)

    def show_info(self, characters: list) -> None:
        """A pop-up card for each of `characters` (tap anywhere to close it): what hovering shows on the desktop."""
        battle = self.battle
        if battle is None:
            return
        current = battle.current.character if battle.started else None
        view = ModalView(size_hint=(0.92, None), background_color=(0, 0, 0, 0), overlay_color=(0, 0, 0, 0.55))
        stack = Column(spacing=dp(6))
        for character in characters:
            reach = None
            if self.pick and self.pick["user"] is current and character is not current:
                if self.pick["mode"] == "attack" and self.pick["form"] is not None:
                    reach = self.pick["form"].range
                elif self.pick["mode"] == "action" and self.pick["action"] is not None:
                    reach = self.pick["action"].reach
            stack.add_widget(self.character_card(battle, current, character, reach=reach))
        view.add_widget(stack)
        stack.bind(height=lambda *_: setattr(view, "height", stack.height))
        view.open()

    # ── Hit pop-ups ──────────────────────────────────────────────────────────────

    def show_popups(self, battle: Battle) -> None:
        items = take_popups(battle)
        if items:
            Clock.schedule_once(lambda *_: self._float_popups(items), POPUP_DELAY)

    def _anchor(self, character):
        """Where a pop-up over `character` starts, in window coordinates: over their token, or their card."""
        if self.board is not None and self.board.parent is not None:
            spot = self.board.token_top(character)
            if spot is not None:
                return spot
        entry = self.cards.get(id(character))
        if entry is not None and entry.parent is not None:
            return entry.to_window(entry.center_x, entry.top)
        return None

    def _float_popups(self, items: list[dict]) -> None:
        """Float each over whoever it happened to, for a few seconds; several on one come one after another."""
        root = self.app.root
        seen: dict = {}
        for item in items:
            n = seen[id(item["who"])] = seen.get(id(item["who"]), 0) + 1
            Clock.schedule_once(lambda _dt, item=item: self._float_one(root, item), (n - 1) * 0.5)

    def _float_one(self, root, item: dict) -> None:
        """One pop-up: it rises and fades over POPUP_SECONDS, following its token every frame (the screen
        redraws, lays itself out again and scrolls under it)."""
        spot = self._anchor(item["who"])
        if spot is None or root is None:
            return
        label = Label(text=item["text"], color=theme.rgba(item["color"]), bold=True, font_size=sp(17),
                      outline_width=2, outline_color=(0, 0, 0, 1), size_hint=(None, None))
        label.texture_update()
        label.size = label.texture_size
        root.add_widget(label)
        self.popups_shown.append(item["text"])
        started, where = time.monotonic(), [spot]

        def follow(_dt) -> bool:
            elapsed = time.monotonic() - started
            if elapsed >= POPUP_SECONDS:
                root.remove_widget(label)
                return False
            where[0] = self._anchor(item["who"]) or where[0]
            rise = min(1.0, elapsed / POPUP_RISE)
            label.center_x = where[0][0]
            label.y = where[0][1] + dp(2) + dp(40) * (1 - (1 - rise) ** 2)
            label.opacity = 1 - max(0.0, elapsed - (POPUP_SECONDS - 0.4)) / 0.4
            return True

        follow(0)
        Clock.schedule_interval(follow, 0)

    # ── What the CPU just did ────────────────────────────────────────────────────

    def report_panel(self, body: Column, battle: Battle, *, cpu_acting: bool) -> None:
        """What the CPU just did, in plain sight until anything else happens, with Next (on to the next
        thing it does without waiting) and the enemy speed while it's acting."""
        who, lines = None, []
        report = getattr(self.app, "cpu_report", None)
        if battle.players_view:
            who, lines = battle.report or (None, [])
        elif report is not None:
            reported, name, said, length = report
            if reported is battle and length == len(battle.log):
                who, lines = name, said
        if not lines and not cpu_acting:
            return
        box = card(padding=dp(10), spacing=dp(4), color=theme.rgba("#1c1412"), border=theme.AMBER)
        if cpu_acting:
            row = Row()
            row.add_widget(Btn("Next", lambda: setattr(self, "cpu_next", True), width=dp(90)))

            def set_speed(value) -> None:
                options["enemy_speed"] = value
                save_options()

            row.add_widget(Picker({key: label for key, (label, _) in ENEMY_SPEEDS.items()}, enemy_speed(), set_speed,
                                  label="Speed"))
            box.add_widget(row)
        if lines:
            box.add_widget(Text(f"{escape_markup(who)} just acted", color=theme.AMBER, size=theme.SMALL + 1, bold=True,
                                markup=True))
            for line in lines:
                box.add_widget(Text(line, size=theme.BODY))
        body.add_widget(box)

    # ── The person's turn ────────────────────────────────────────────────────────

    def turn_controls(self, body: Column, battle: Battle, current, others: list) -> None:
        """A button for each kind of thing they can do, then that one's panel."""
        pick = self.pick

        def choose(mode: str) -> None:
            pick.update(mode=None if pick["mode"] == mode else mode, aiming=False)
            self.refresh()

        modes = []
        if others and current.attack_forms:
            modes.append(("attack", "Attack"))
        if others and current.actions:
            modes.append(("action", "Action"))
        if current.locker:
            modes.append(("item", "Item"))
        if current.species_data and current.species_data.can_puppeteer:
            modes.append(("control", "Take control"))
        body.add_widget(heading("Your turn"))
        row = Flow()
        for mode, label in modes:
            row.add_widget(Chip(label, active=pick["mode"] == mode, tall=True, on_press=lambda m=mode: choose(m)))
        row.add_widget(Btn("Guard", lambda: self.run(self.guard(battle, current)), primary=False, color=theme.BLUE,
                           width=dp(90)))
        body.add_widget(row)
        if not others:
            body.add_widget(hint("No valid targets remain."))

        mode = pick["mode"]
        if mode == "attack" and others and current.attack_forms:
            self.attack_panel(body, battle, current, others)
        elif mode == "action" and others and current.actions:
            self.action_panel(body, battle, current, others)
        elif mode == "item" and current.locker:
            self.item_panel(body, battle, current, others)
        elif mode == "control":
            self.control_panel(body, battle, current)

    def target_section(self, body: Column, battle: Battle, current, others: list, reach: float) -> None:
        """Pick targets from a list or by tapping them on the map; each picked one's card underneath."""
        pick = self.pick
        limit = target_limit(battle, pick)
        targets = picked_targets(battle, pick)[:limit]
        pick["targets"] = targets
        body.add_widget(heading("Targets" if limit > 1 else "Target"))
        if limit == 1:
            def set_target(value) -> None:
                pick["targets"] = [] if value is None else [value]
                self.refresh()

            body.add_widget(Picker({None: "— pick a target —", **{c: display_name(c) for c in others}},
                                   targets[0] if targets else None, set_target, label="Target"))
        else:
            body.add_widget(hint(f"Up to {limit}:"))
            chips = Flow()
            for c in others:
                def toggle(c=c) -> None:
                    refused = toggle_target(battle, pick, c)
                    if refused:
                        self.app.notify(refused, "info")
                    self.refresh()

                chips.add_widget(Chip(display_name(c), active=c in targets, on_press=toggle))
            body.add_widget(chips)
        if battle.battle_type is BattleType.TACTICS:
            body.add_widget(hint("…or tap " + ("them" if limit > 1 else "one") + " on the map."))
        for target in targets:
            body.add_widget(self.character_card(battle, current, target, reach=reach, picked=True))

    def attack_panel(self, body: Column, battle: Battle, current, others: list) -> None:
        pick = self.pick
        if pick["form"] not in current.attack_forms:
            pick["form"] = current.attack_forms[0]
        form = pick["form"]
        body.add_widget(heading("Attack with"))
        forms = Flow()
        for option in current.attack_forms:
            forms.add_widget(Chip(option.name + (f" ({option.element})" if option.element else "")
                                  + f" · {attacks_text(option.cost)}", active=option is form,
                                  on_press=lambda o=option: (pick.update(form=o), self.refresh())))
        body.add_widget(forms)
        # A form with an element of its own (a Dragonborn's) is never imbued.
        if current.known_elements and form.element is None:
            body.add_widget(Picker({NO_ELEMENT: NO_ELEMENT, **{e: e for e in current.known_elements}}, pick["element"],
                                   lambda value: pick.__setitem__("element", value), label="Element (imbuing: 3 AP)"))
        body.add_widget(Text("   ".join(form_hit_badges(form, tactics=battle.battle_type is BattleType.TACTICS)),
                             color=theme.rgba("#aaaaaa"), size=theme.SMALL))
        body.add_widget(Text(attack_cost_note(current, form.cost), size=theme.SMALL,
                             color=theme.rgba("#ddaa44") if form.cost >= current.attacks_remaining else theme.DIM))
        self.target_section(body, battle, current, others, form.range)
        body.add_widget(Btn("Attack", lambda: self.run(self.do_attack(battle, current))))

    async def do_attack(self, battle: Battle, user) -> None:
        pick = self.pick
        targets = picked_targets(battle, pick)
        if not targets:
            self.app.notify("Pick a target first: from the list, or tap them on the map.", "negative")
            return
        form = pick["form"]
        element = None if pick["element"] == NO_ELEMENT or form.element else pick["element"]
        result = await battle.attack(user, targets[0], form, element=element)
        self.app.notify_all(hit_messages("Attack", result))

    def action_panel(self, body: Column, battle: Battle, current, others: list) -> None:
        """The list of Actions until one's picked; then that one, its elements and its targets (or, for an
        area one on the map, where it's aimed). ← Actions shows the list again."""
        pick = self.pick
        action = pick["action"]
        if action is not None and action not in current.actions:
            action = pick["action"] = None
        on_map = battle.battle_type is BattleType.TACTICS

        if action is None:
            body.add_widget(heading("Pick an Action"))

            def choose(chosen) -> None:
                pick.update(action=chosen, elements=first_elements(chosen), center=None, aiming=False)
                self.refresh()

            for option in current.actions:
                affordable = option.cost <= current.action_points and option.attacks <= current.attacks_remaining
                where = area_text(option) if option.area else f"range {option.range}"
                body.add_widget(CardButton(
                    f"{escape_markup(option.name)}   [color=aaaaaa]{option.cost} AP · {attacks_text(option.attacks)}[/color]\n"
                    f"[color=999999]{escape_markup(' · '.join(action_hit_badges(option)))}[/color]\n"
                    f"[color=777777]{escape_markup(', '.join(option.available_elements) + ' · ' + where)}[/color]",
                    lambda o=option: choose(o), dim=not affordable))
            return

        top = Row()
        top.add_widget(Btn("← Actions", lambda: (pick.update(action=None, aiming=False), self.refresh()),
                           primary=False, width=dp(120), font_name=theme.SYMBOL_FONT))
        title = Text(action.name, size=theme.BODY + 1, bold=True, font=theme.TITLE_FONT)
        title.size_hint_y = 1
        top.add_widget(title)
        body.add_widget(top)
        cost = Text("", color=theme.rgba("#aaaaaa"), size=theme.SMALL + 1)

        def show_cost() -> None:
            total = battle.action_cost(action, elements=pick["elements"])
            extra = total - action.cost
            cost.text = (f"{total} AP" + (f" (+{extra} for elements)" if extra else "")
                         + f" · {attacks_text(action.attacks)}")

        show_cost()
        body.add_widget(cost)
        body.add_widget(Text("   ".join(action_hit_badges(action)), color=theme.rgba("#aaaaaa"), size=theme.SMALL))
        body.add_widget(Text("   ".join(action_reach_badges(action)), color=theme.rgba("#777777"), size=theme.SMALL))
        if action.description:
            body.add_widget(Text(action.description, color=theme.rgba("#777777"), size=theme.SMALL))
        body.add_widget(Text(attack_cost_note(current, action.attacks), size=theme.SMALL,
                             color=theme.rgba("#ddaa44") if action.attacks >= current.attacks_remaining else theme.DIM))

        # Every Action has an element (never BASIC). A multi-hit one with several can have a different one
        # per hit: the first is free, each other different one costs 1 more AP.
        def set_element(hit, value) -> None:
            elements = pick["elements"]
            pick["elements"] = [value] * len(elements) if hit is None else [
                value if i == hit else e for i, e in enumerate(elements)]
            show_cost()

        per_hit = action.hits > 1 and len(action.available_elements) > 1
        for hit in (range(action.hits) if per_hit else [None]):
            body.add_widget(Picker({e: e for e in action.available_elements}, pick["elements"][hit or 0],
                                   lambda value, hit=hit: set_element(hit, value),
                                   label=f"Hit {hit + 1}" if per_hit else "Element"))

        if action.area and on_map:
            body.add_widget(heading("Aim"))
            if action.area == "target":
                body.add_widget(Btn("Cancel aiming" if pick["aiming"] else ("Re-aim" if pick["center"] else "Aim on the map"),
                                    lambda: (pick.update(aiming=not pick["aiming"]), self.refresh()),
                                    primary=pick["aiming"]))
            if action.area == "target" and pick["center"] is None:
                body.add_widget(Text("Not aimed yet: tap Aim on the map, then a tile.", color=theme.rgba("#ddaa44"),
                                     size=theme.SMALL))
            else:
                body.add_widget(Text(area_summary(battle, current, action, pick["center"]),
                                     color=theme.rgba("#ddaa44"), size=theme.SMALL))
                for target in battle.area_targets(current, action, pick["center"]):
                    body.add_widget(self.character_card(battle, current, target))
        else:
            self.target_section(body, battle, current, others, action.reach)
        body.add_widget(Btn("Use Action", lambda: self.run(self.do_action(battle, current))))

    async def do_action(self, battle: Battle, user) -> None:
        pick = self.pick
        action = pick["action"]
        on_map = bool(action.area) and battle.battle_type is BattleType.TACTICS
        targets = [] if on_map else picked_targets(battle, pick)
        if not on_map and not targets:
            self.app.notify("Pick at least one target: from the list, or tap them on the map.", "negative")
            return
        if on_map and action.area == "target" and pick["center"] is None:
            self.app.notify("Aim it first: tap Aim on the map, then a tile.", "negative")
            return
        outcome = await battle.use_action(user, targets, action, elements=pick["elements"], center=pick["center"])
        self.app.notify_all(action_messages(action, outcome))
        if outcome.success:
            pick.update(action=None, center=None, aiming=False)  # back to the list for the next one

    def item_panel(self, body: Column, battle: Battle, current, others: list) -> None:
        body.add_widget(heading("Items"))
        item = Picker({i: i.name for i in current.locker}, current.locker[0])
        target = Picker({c: ("Yourself" if c is current else display_name(c)) for c in [current, *others]}, current,
                        label="On")
        body.add_widget(item)
        body.add_widget(target)

        async def use() -> None:
            outcome = await settled(battle.use_item(current, target.value, item.value))
            self.app.notify_all([(f"Used {item.value.name}.", "positive")] if outcome.success
                                else [refusal_message(outcome.reason)])

        body.add_widget(Btn("Use Item", lambda: self.run(use())))

    def control_panel(self, body: Column, battle: Battle, current) -> None:
        body.add_widget(heading("Take control"))
        targets = battle.control_targets(current)
        if not targets:
            body.add_widget(hint("Nothing here can be taken over."))
            return
        target = Picker({c: f"{display_name(c)} ({c.control_cost} AP, difficulty {c.puppet_difficulty:g})"
                         for c in targets}, targets[0])
        body.add_widget(target)

        async def take() -> None:
            outcome = await battle.take_control(current, target.value)
            who, whom = display_name(current), display_name(target.value)
            if outcome.success:
                roll = f"(Charisma {outcome.roll} vs {outcome.difficulty:g})"
                self.app.notify(f"{who} takes control of {whom} {roll}." if outcome.controlled
                                else f"{who} fails to take control of {whom} {roll}.",
                                "info" if outcome.controlled else "warning")
            else:
                self.app.notify(*refusal_message(outcome.reason))

        body.add_widget(Btn("Take control", lambda: self.run(take())))
        body.add_widget(hint("A full action: it ends your turn, and you roll Charisma against the difficulty — if "
                             "you succeed, you play that character's next turn."))

    def traversal_panel(self, body: Column, battle: Battle, current) -> None:
        body.add_widget(heading("Traversal form"))
        available = battle.can_switch_traversal_form(current)
        none = "— none —"
        choice = Picker({none: none, **{f.name: f"{f.name} ({traversal_effects(f)})" for f in current.traversal_forms}},
                        current.traversal_form or none)
        body.add_widget(choice)

        async def switch() -> None:
            name = None if choice.value == none else choice.value
            outcome = await settled(battle.switch_traversal_form(current, name))
            who = display_name(current)
            done = f"{who} switches to {name}." if name else f"{who} leaves their traversal form."
            self.app.notify_all([(done, "info")]
                                if outcome.success else [refusal_message(outcome.reason)])

        body.add_widget(Btn("Switch", lambda: self.run(switch())).set_enabled(available))
        body.add_widget(hint(("Once per turn; costs nothing and doesn't end your turn. " if available
                              else "Already switched this turn. ")
                             + "You take on the affinities of the form you're in when your turn ends."))

    def shapeshift_panel(self, body: Column, battle: Battle, current) -> None:
        body.add_widget(heading("Shapeshift"))
        available = battle.can_switch_shapeshift(current)
        own = "— own body —"
        choice = Picker({own: own, **{name: f"{name} ({shapeshift_summary(SHAPESHIFT_POOL[name])})"
                                      for name in current.shapeshift_forms if name in SHAPESHIFT_POOL}},
                        current.shapeshift or own)
        body.add_widget(choice)

        async def shift() -> None:
            name = None if choice.value == own else choice.value
            outcome = await settled(battle.switch_shapeshift(current, name))
            who = display_name(current)
            self.app.notify_all([(f"{who} turns into {with_article(name)}." if name
                                  else f"{who} returns to their own body.", "info")]
                                if outcome.success else [refusal_message(outcome.reason)])

        body.add_widget(Btn("Shapeshift", lambda: self.run(shift())).set_enabled(available))
        if battle.is_beached(current):
            body.add_widget(Text("Beached: out of the water, you can't move until you change form.",
                                 color=theme.rgba("#e57373"), size=theme.SMALL + 1, bold=True))
        body.add_widget(hint(("Once per turn; costs nothing and doesn't end your turn. A bigger body needs room "
                              "around you. " if available else "Already switched this turn. ")
                             + "You take on the shape's affinities when your turn ends."))

    def movement_panel(self, body: Column, battle: Battle, current) -> None:
        """Sprinting, and for a flyer, going up and down. Moving itself is on the map."""
        body.add_widget(heading("Movement"))
        sprint = Btn(f"Sprint ({SPRINT_AP_COST} AP)", lambda: self.run(self.outcome(battle.sprint(current))), primary=False)
        body.add_widget(sprint.set_enabled(battle.sprint_refusal(current) is None))
        body.add_widget(hint(f"Speed ×{SPRINT_SPEED_MULTIPLIER} for the rest of the turn, and you can take off however "
                             "slow you are. You can't guard after sprinting."))
        if battle.movement_mode(current) != FLY:
            return
        heights = {n: f"{n} m" for n in range(0, MAX_ALTITUDE + 1)}
        row = Row()
        altitude = Picker(heights, battle.altitude_of(current), label="Altitude")
        row.add_widget(altitude)
        row.add_widget(Btn("Fly", lambda: self.run(self.outcome(battle.change_altitude(current, altitude.value))),
                           width=dp(90)))
        body.add_widget(row)
        can_now = ""
        if not battle.altitude_of(current) and battle.can_take_off(current):
            can_now = " You can take off now."
        body.add_widget(hint(f"Each meter up or down costs 1 movement. Taking off needs {TAKEOFF_SPEED} speed "
                             f"(yours: {battle.base_speed_of(current)}) or a sprint.{can_now}"))

    def log_panel(self, body: Column, battle: Battle) -> None:
        body.add_widget(heading("Log"))
        log = card(padding=dp(8), spacing=dp(2))
        for entry in reversed(battle.log[-LOG_LINES:]):
            log.add_widget(Text(entry, color=theme.DIM, size=theme.SMALL))
        body.add_widget(log)

    # ── Doing things ─────────────────────────────────────────────────────────────

    def run(self, coroutine) -> None:
        """Run one thing the player does (it may wait on dice); ignore taps until it's done."""
        if self.busy:
            coroutine.close()
            return
        self.busy = True

        async def go() -> None:
            try:
                await coroutine
            finally:
                self.busy = False
                if self.manager is not None and self.manager.current == self.name:
                    self.refresh()

        self.app.spawn(go())

    async def outcome(self, outcome) -> None:
        outcome = await settled(outcome)
        if not outcome.success:
            self.app.notify(*refusal_message(outcome.reason))

    async def guard(self, battle: Battle, current) -> None:
        outcome = await settled(battle.guard(current))
        self.app.notify(f"{display_name(current)} guards." if outcome.success
                        else f"Can't guard ({outcome.reason.replace('_', ' ')}).",
                        "info" if outcome.success else "negative")

    async def end_turn(self, battle: Battle) -> None:
        await self.outcome(battle.pass_turn(battle.current.character))
        if not battle.players_view:
            self.app.cpu_stalled = False

    def end_battle(self) -> None:
        app = self.app
        if app.battle is not None and not app.battle_is_test:
            app.battle.aftermath()  # the dead stay dead; those who left come back (real battles only)
        if app.cpu_loop is not None:
            app.cpu_loop.cancel()
            app.cpu_loop = None
        app.battle, app.battle_is_test, app.cpu_stalled = None, False, False
        app.cpu_report, app.cpu_waiting = None, False
        self.pick = None
        app.back()

    # ── The CPU loop ─────────────────────────────────────────────────────────────

    def ensure_cpu_loop(self) -> None:
        app = self.app
        if app.cpu_loop is None or app.cpu_loop.done():
            app.cpu_loop = asyncio.ensure_future(self.run_cpu_turns(app.battle))

    def showing(self, battle: Battle) -> bool:
        return self.app.battle is battle and self.manager is not None and self.manager.current == self.name

    def redraw_for(self, battle: Battle) -> None:
        if not self.showing(battle):
            raise _ScreenGone
        self.refresh()

    async def wait_for_next_step(self, battle: Battle) -> None:
        """Wait as long as the enemy speed says, or until Next is tapped (the setting is read all along, so
        changing it counts at once). No waiting once it's a person's turn. Leaving the screen stops the loop
        here with app.cpu_waiting still on, so coming back waits again before anything else happens."""
        app = self.app
        app.cpu_waiting, self.cpu_next = True, False
        started = time.monotonic()
        while battle.current_is_ai and not battle.is_over() and not self.cpu_next:
            delay = enemy_step_delay()
            if delay is not None and time.monotonic() - started >= delay:
                break
            await asyncio.sleep(WAIT_TICK)
            if not self.showing(battle):
                raise _ScreenGone
        app.cpu_waiting = self.cpu_next = False

    async def run_cpu_turns(self, battle: Battle) -> None:
        """Play out however many CPU turns come up in a row, redrawing and waiting after each thing they
        do, until it's a person's turn (or they've stalled: nobody's health changing for a long while)."""
        app = self.app

        def total_health() -> float:
            return sum(c.character.health for c in battle.combatants)

        mark, actor = len(battle.log), battle.current.character

        async def after_step() -> None:
            nonlocal mark, actor
            app.cpu_report = (battle, display_name(actor), step_report(battle, mark), len(battle.log))
            mark, actor = len(battle.log), battle.current.character
            self.redraw_for(battle)
            await self.wait_for_next_step(battle)

        try:
            if app.cpu_waiting:
                await self.wait_for_next_step(battle)  # the screen was left during a wait
            quiet_turns, health = 0, total_health()
            while battle.current_is_ai and not battle.is_over():
                await battle.take_ai_turn(after_step)
                quiet_turns = 0 if total_health() != health else quiet_turns + 1
                health = total_health()
                if quiet_turns >= MAX_QUIET_CPU_TURNS and battle.current_is_ai:
                    app.cpu_stalled = True
                    app.notify("The CPU combatants have stalled — they can't hurt each other. Use End Turn to "
                               "step through, or end the battle.", "warning")
                    break
            app.cpu_loop = None
            self.redraw_for(battle)
        except _ScreenGone:
            pass
        finally:
            if app.cpu_loop is asyncio.current_task():
                app.cpu_loop = None


class TableBattleScreen(BattleScreen):
    """The DM's battle, on a player's phone (app.joined, a core.table_battle.PlayerBattle)."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.facing = "down"  # which way the character being placed looks

    @property
    def battle(self):
        return self.app.joined.battle

    @property
    def is_test(self) -> bool:
        return False

    def build_body(self, body: Column) -> None:
        if self.battle is not None and not self.battle.started:
            self.board, self.cards = None, {}
            self.placement(body, self.battle)
        else:
            super().build_body(body)

    def _to_place(self, battle) -> list:
        return [c for c in battle.unplaced if battle.is_mine(c)]

    def placement(self, body: Column, battle) -> None:
        """Before it starts: everyone puts their own characters in the start zone."""
        waiting = self._to_place(battle)
        if waiting:
            body.add_widget(Text(f"Tap a tile inside the green start zone for {display_name(waiting[0])} to start on.",
                                 size=theme.BODY))

            def face(way: str) -> None:
                self.facing = way

            body.add_widget(Picker({way: way.title() for way in FACING_ARROWS}, self.facing, face, label="Facing"))
        else:
            body.add_widget(Text(battle.waiting_for, color=theme.AMBER, size=theme.BODY))
        if battle.grid is not None:
            self.board = Board(self, interactive=bool(waiting))
            body.add_widget(self.board)
        if battle.starting:
            return
        for c in battle.combatants:
            if places_themselves(c.character) and c.position is not None and battle.is_mine(c.character):
                body.add_widget(Btn(f"Move {display_name(c.character)}", lambda c=c.character:
                                    self.run(self.placed(battle.unplace(c))), primary=False))

    async def placed(self, asking) -> None:
        outcome = await asking
        if not outcome.success:
            self.app.notify(placement_message(outcome.reason), "warning")

    def tap_tile(self, tile) -> None:
        battle = self.battle
        if battle is None or battle.started:
            super().tap_tile(tile)
            return
        waiting = self._to_place(battle)
        if waiting and not self.busy:
            self.run(self.placed(battle.place(waiting[0], tile, facing=self.facing)))
