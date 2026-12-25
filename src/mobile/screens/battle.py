"""A battle in progress — the phone version of desktop/pages/battle.py, over the same core.battle.Battle:
the turn header, everyone's health, the map (Tactics: tap Move, then a highlighted tile), the Attack /
Action / Item / traversal / shapeshift / take-control / movement / Guard panels, End Turn and the log.

CPU turns are played by one asyncio loop (DemonsApp.cpu_loop), one visible step at a time, while the
controls stay hidden; it pauses when this screen isn't showing and picks up when it is again. A
person's dice — including a counter during a CPU's turn — come up in the roll popup (mobile/roll_popup)."""
from __future__ import annotations

import asyncio

from kivy.core.text import Label as CoreLabel
from kivy.graphics import Color, Ellipse, Line, Rectangle, RoundedRectangle
from kivy.metrics import dp, sp
from kivy.uix.widget import Widget
from kivy.utils import escape_markup

from core.attack_forms import FLY
from core.battle import Battle, BattleType
from core.battle_setup import (
    CPU_STEP_DELAY, FACING_ARROWS, MAX_QUIET_CPU_TURNS, TERRAIN_COLORS, action_messages, display_name,
    first_elements, hit_messages, refusal_message,
)
from core.cpu.levels import level_for
from core.describe import (
    action_hit_badges, ailments_text, area_text, attacks_text, form_hit_badges, shapeshift_summary,
    traversal_effects,
)
from core.grid import MAX_ALTITUDE, SPRINT_AP_COST, TAKEOFF_SPEED
from core.shapeshifts import SHAPESHIFT_POOL, with_article
from mobile import theme
from mobile.screens.base import Page
from mobile.widgets import Bar, Btn, Chip, Column, Flow, Picker, Row, Text, card, heading, hint

NO_ELEMENT = "— BASIC —"
LOG_LINES = 30


class _ScreenGone(Exception):
    """The battle screen isn't showing, or it's a different battle now: the CPU loop stops at this step."""


def _glyph(text: str, size: float, color, *, font: str | None = None):
    """A text texture to draw on a canvas."""
    label = CoreLabel(text=text, font_size=size, color=color, bold=True, **({"font_name": font} if font else {}))
    label.refresh()
    return label.texture


class Board(Widget):
    """The battle map: terrain, everyone's body (a big one covers all its tiles; a flyer is drawn
    nudged up-right with its height), which way they face, and — while moving — where they can reach."""

    def __init__(self, screen: "BattleScreen", **kw):
        super().__init__(size_hint_y=None, **kw)
        self.screen = screen
        self.bind(width=self.redraw, pos=self.redraw)

    @property
    def battle(self) -> Battle:
        return self.screen.app.battle

    def tile_size(self) -> float:
        return min(dp(44), self.width / max(self.battle.grid.cols, 1))

    def reachable(self) -> set:
        battle = self.battle
        current = battle.current.character
        combatant = battle._combatant_for(current)
        if combatant.position is None:
            return set()
        left = battle.movement_remaining(current)
        return {spot for spot, route in battle.routes(combatant.position, current).items()
                if route.cost <= left and spot != combatant.position}

    def redraw(self, *_):
        battle = self.app_battle()
        if battle is None or battle.grid is None:
            return
        grid, size = battle.grid, self.tile_size()
        self.height = grid.rows * size
        reachable = self.reachable() if self.screen.moving else set()
        in_area = self.screen.area_preview(battle)
        self.canvas.clear()
        with self.canvas:
            for r in range(grid.rows):
                for c in range(grid.cols):
                    x, y = self.x + c * size, self.top - (r + 1) * size
                    Color(*theme.rgba(TERRAIN_COLORS.get(grid.get(r, c), "#1a1a1a")))
                    Rectangle(pos=(x + 1, y + 1), size=(size - 2, size - 2))
                    if (r, c) in reachable:
                        Color(*theme.rgba("#4488cc", 0.35))
                        Rectangle(pos=(x + 1, y + 1), size=(size - 2, size - 2))
                    if (r, c) in in_area:  # the picked area Action's circle
                        Color(*theme.rgba("#ddaa44", 0.35))
                        Rectangle(pos=(x + 1, y + 1), size=(size - 2, size - 2))
            for combatant in sorted((c for c in battle.combatants if c.position is not None and battle.in_fight(c.character)),
                                    key=lambda c: c.altitude):
                self._draw_body(battle, combatant, size)

    def app_battle(self):
        return self.screen.app.battle if self.screen.app else None

    def _draw_body(self, battle: Battle, combatant, size: float) -> None:
        character = combatant.character
        body = battle.body_of(character)
        nudge = dp(5) if body.altitude else 0
        x = self.x + body.col * size + dp(4) + nudge
        top = self.top - body.row * size - dp(4) + nudge
        w, h = body.cols * size - dp(8), body.rows * size - dp(8)
        y = top - h
        knocked_out = battle.is_knocked_out(character)  # still there, still targetable: drawn dark
        Color(*(theme.rgba("#2a4a2a") if knocked_out else theme.rgba("#3c9d3c") if character.ally else theme.RED))
        if (body.rows, body.cols) == (1, 1):
            Ellipse(pos=(x, y), size=(w, h))
        else:
            RoundedRectangle(pos=(x, y), size=(w, h), radius=[dp(8)])
        if character is battle.current.character:
            Color(*theme.TEXT)
            Line(ellipse=(x, y, w, h), width=dp(1.5)) if (body.rows, body.cols) == (1, 1) else \
                Line(rounded_rectangle=(x, y, w, h, dp(8)), width=dp(1.5))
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

    def on_touch_down(self, touch):
        aiming = self.screen.aiming()
        if not self.collide_point(*touch.pos) or not (self.screen.moving or aiming):
            return super().on_touch_down(touch)
        size = self.tile_size()
        col, row = int((touch.x - self.x) // size), int((self.top - touch.y) // size)
        if 0 <= row < self.battle.grid.rows and 0 <= col < self.battle.grid.cols:
            self.screen.aim_at((row, col)) if aiming else self.screen.move_to((row, col))
        return True


class BattleScreen(Page):
    title_text = "BATTLE"

    def __init__(self, **kw):
        super().__init__(**kw)
        self.moving = False
        self.busy = False  # an action is waiting on dice: don't start another

    # ── Screen ───────────────────────────────────────────────────────────────────

    def refresh(self) -> None:
        app = self.app
        self.title_text = "TEST BATTLE" if app.battle_is_test else "BATTLE"
        self.title_label.color = theme.GOLD if app.battle_is_test else theme.RED
        super().refresh()

    def on_enter(self, *_):
        self.refresh()  # also restarts a CPU loop paused by leaving

    def build_body(self, body: Column) -> None:
        app, battle = self.app, self.app.battle
        if battle is None:
            body.add_widget(hint("No battle in progress."))
            return
        if app.battle_is_test:
            body.add_widget(Text("Test battle — everyone here is a temporary copy; nothing that happens is saved "
                                 "to your characters.", color=theme.GOLD, size=theme.SMALL, italic=True))
        if battle.is_over():
            winner = "Party" if battle.winner() == "allies" else "Enemies"
            body.add_widget(Text(f"{winner} win!", color=theme.RED, size=theme.HEADING, bold=True,
                                 font=theme.TITLE_FONT))
            body.add_widget(Btn("End Battle", self.end_battle))
            self.log_panel(body, battle)
            return

        current = battle.current.character
        if not battle.current_is_ai:
            app.cpu_stalled = False
        cpu_acting = battle.current_is_ai and not app.cpu_stalled
        if cpu_acting:
            self.moving = False
            self.ensure_cpu_loop()

        self.header(body, battle, current, cpu_acting)
        cards = Flow(spacing=dp(6))
        for combatant in battle.combatants:
            cards.add_widget(self.combatant_card(battle, combatant.character, combatant.character is current))
        body.add_widget(cards)
        if battle.battle_type is BattleType.TACTICS:
            self.map_panel(body, battle, current, can_move=not cpu_acting)
        if cpu_acting:
            self.log_panel(body, battle)  # the controls come back when it's a person's turn
            return

        # Anyone still in the fight, knocked-out party members included (to heal them up, or finish them).
        others = [c.character for c in battle.combatants if c.character is not current and battle.in_fight(c.character)]
        if not others:
            body.add_widget(hint("No valid targets remain."))
        else:
            if current.attack_forms:
                self.attack_panel(body, battle, current, others)
            if current.actions:
                self.action_panel(body, battle, current, others)
            if current.locker:
                self.item_panel(body, battle, current, others)
        if current.traversal_forms:
            self.traversal_panel(body, battle, current)
        species = current.species_data
        if species and species.collects_shapeshifts and current.shapeshift_forms:
            self.shapeshift_panel(body, battle, current)
        if species and species.can_puppeteer:
            self.control_panel(body, battle, current)
        if battle.battle_type is BattleType.TACTICS:
            self.movement_panel(body, battle, current)
        body.add_widget(Btn("Guard", lambda: self.run(self.guard(battle, current)), primary=False, color=theme.BLUE))
        self.log_panel(body, battle)

    def header(self, body: Column, battle: Battle, current, cpu_acting: bool) -> None:
        name = escape_markup(display_name(current))
        body.add_widget(Text(f"Round {battle.round} — [b]{name}'s turn[/b]", color=theme.RED, size=theme.BODY + 2,
                             markup=True))
        puppeteer = battle.controller_of(current)
        facts = []
        if puppeteer is not None:
            facts.append(f"[color=aa66cc]controlled by {escape_markup(display_name(puppeteer))}[/color]")
        facts += [f"Attacks: {current.attacks_remaining}", f"AP: {current.action_points}",
                  f"Meter: {current.action_meter:.0f}%"]
        if battle.battle_type is BattleType.TACTICS:
            altitude = battle.altitude_of(current)
            facts.append(f"[color=66aadd]Altitude: {altitude} m[/color]" if altitude else "On the ground")
            if battle._combatant_for(current).sprinting:
                facts.append("[color=ddaa44]Sprinting[/color]")
        body.add_widget(Text("   ".join(facts), color=theme.rgba("#aaaaaa"), size=theme.SMALL + 1, markup=True))
        if cpu_acting:
            level = level_for((puppeteer or current).CPU_diff)
            body.add_widget(Text(f"CPU acting — level {level.number}, {level.name}…", color=theme.AMBER,
                                 size=theme.SMALL + 1, bold=True))
            return
        buttons = Row()
        if self.app.cpu_stalled:
            buttons.add_widget(Btn("End Battle", self.end_battle, primary=False))
        buttons.add_widget(Btn("End Turn", lambda: self.run(self.end_turn(battle))))
        body.add_widget(buttons)

    def combatant_card(self, battle: Battle, c, is_current: bool) -> Column:
        alive = c.health > 0
        standing = battle.standing_of(c)
        status = {"knocked_out": "  (knocked out)", "out": "  (out)", "dead": "  (dead)"}.get(standing, "")
        entry = card(padding=dp(8), spacing=dp(2), border=theme.RED if is_current else theme.BORDER_LIGHT)
        entry.size_hint_x = None
        entry.width = dp(150)
        entry.opacity = 1.0 if alive else 0.6 if standing == "knocked_out" else 0.35
        marks = (" [color=4488cc](guarding)[/color]" if c.guarding else "") + \
                (" [color=aa66cc](controlled)[/color]" if c.controlled_by is not None else "")
        entry.add_widget(Text(f"{escape_markup(display_name(c))}{status}{marks}",
                              color=theme.ALLY if c.ally else theme.ENEMY, size=theme.SMALL + 1, bold=True,
                              markup=True))
        entry.add_widget(Bar((max(0, c.health) / c.max_health) if c.max_health else 0))
        entry.add_widget(Text(f"{max(0, c.health):.0f}/{c.max_health} HP", color=theme.DIM, size=theme.SMALL))
        if standing == "knocked_out" and battle.death_gauge_of(c) is not None:
            entry.add_widget(Text(f"death gauge {battle.death_gauge_of(c):.0f}/{c.max_health / 2:.0f}",
                                  color=theme.rgba("#cc4444"), size=theme.SMALL))
        if c.current_shapeshift is not None:
            entry.add_widget(Text(f"as {with_article(c.shapeshift)}", color=theme.rgba("#aa8844"), size=theme.SMALL))
        if battle.battle_type is BattleType.TACTICS and battle.altitude_of(c):
            entry.add_widget(Text(f"{battle.altitude_of(c)} m up", color=theme.SKY, size=theme.SMALL))
        if c.ailments:
            entry.add_widget(Text(ailments_text(c.ailments), color=theme.AMBER, size=theme.SMALL))
        return entry

    # ── Map & movement ───────────────────────────────────────────────────────────

    def map_panel(self, body: Column, battle: Battle, current, *, can_move: bool) -> None:
        body.add_widget(heading("Map"))
        row = Row()
        if can_move:
            row.add_widget(Btn("Cancel move" if self.moving else "Move", self.toggle_moving))
        row.add_widget(Text(f"{battle.movement_remaining(current):.1f}m left this turn", color=theme.DIM,
                            size=theme.SMALL + 1))
        body.add_widget(row)
        if self.aiming():
            body.add_widget(hint(f"Tap a tile to aim {self._action_pick['action'].name} "
                                 f"(up to {self._action_pick['action'].range} away)."))
        elif self.moving:
            body.add_widget(hint("Tap a highlighted tile to move there."))
        body.add_widget(Board(self))

    def aiming(self) -> bool:
        """Whether the next tap on the map aims the picked area Action."""
        pick = getattr(self, "_action_pick", None)
        return bool(pick and pick.get("aiming"))

    def aim_at(self, position) -> None:
        self._action_pick.update(center=position, aiming=False)
        self.refresh()

    def area_preview(self, battle: Battle) -> set:
        """The tiles the picked area Action would cover (none if it isn't one, or isn't aimed yet)."""
        pick = getattr(self, "_action_pick", None)
        current = battle.current.character
        if not pick or pick["user"] is not current or not pick["action"].area:
            return set()
        return battle.area_tiles(current, pick["action"], pick.get("center"))

    def toggle_moving(self) -> None:
        self.moving = not self.moving
        self.refresh()

    def move_to(self, position) -> None:
        battle = self.app.battle
        if self.busy or battle is None:
            return
        outcome = battle.move(battle.current.character, position)
        if not outcome.success:
            self.app.notify(f"Can't move there ({outcome.reason.replace('_', ' ')}).", "negative")
            return
        self.moving = False
        self.refresh()

    def movement_panel(self, body: Column, battle: Battle, current) -> None:
        body.add_widget(heading("Movement"))
        sprint = Btn(f"Sprint ({SPRINT_AP_COST} AP)", lambda: self.outcome(battle.sprint(current)), primary=False)
        body.add_widget(sprint.set_enabled(battle.sprint_refusal(current) is None))
        if battle.movement_mode(current) != FLY:
            return
        heights = {n: f"{n} m" for n in range(0, MAX_ALTITUDE + 1)}
        row = Row()
        altitude = Picker(heights, battle.altitude_of(current), label="Altitude")
        row.add_widget(altitude)
        row.add_widget(Btn("Fly", lambda: self.outcome(battle.change_altitude(current, altitude.value))))
        body.add_widget(row)
        can_now = ""
        if not battle.altitude_of(current) and battle.can_take_off(current):
            can_now = " You can take off now."
        body.add_widget(hint(f"Each meter up or down costs 1 movement. Taking off needs {TAKEOFF_SPEED} speed "
                             f"(yours: {battle.base_speed_of(current)}) or a sprint.{can_now}"))

    # ── Panels ───────────────────────────────────────────────────────────────────

    def attack_panel(self, body: Column, battle: Battle, current, others: list) -> None:
        body.add_widget(heading("Attack"))
        tactics = battle.battle_type is BattleType.TACTICS
        details = Text("", color=theme.rgba("#aaaaaa"), size=theme.SMALL)

        def show_details(chosen) -> None:  # its multipliers and what it costs, for the form picked
            left = current.attacks_remaining
            details.text = ("   ".join(form_hit_badges(chosen, tactics=tactics))
                            + f"\nUses {attacks_text(chosen.cost)} ({left} left this turn)")

        form = Picker({f: f.name + (f" ({f.element})" if f.element else "") + f" · {attacks_text(f.cost)}"
                       for f in current.attack_forms}, current.attack_forms[0], show_details)
        show_details(current.attack_forms[0])
        target = Picker({c: display_name(c) for c in others}, others[0], label="Target")
        body.add_widget(form)
        body.add_widget(details)
        body.add_widget(target)
        element = None
        # A form with an element of its own (a Dragonborn's) is never imbued.
        if current.known_elements and any(f.element is None for f in current.attack_forms):
            element = Picker({NO_ELEMENT: NO_ELEMENT, **{e: e for e in current.known_elements}}, NO_ELEMENT,
                             label="Imbue (3 AP)")
            body.add_widget(element)

        async def attack() -> None:
            chosen = None if element is None or element.value == NO_ELEMENT or form.value.element else element.value
            result = await battle.attack(current, target.value, form.value, element=chosen)
            self.app.notify_all(hit_messages("Attack", result))

        body.add_widget(Btn("Attack", lambda: self.run(attack())))

    def action_panel(self, body: Column, battle: Battle, current, others: list) -> None:
        body.add_widget(heading("Actions"))
        state = getattr(self, "_action_pick", None)
        if state is None or state["user"] is not current or state["action"] not in current.actions:
            action = current.actions[0]
            state = self._action_pick = {"user": current, "action": action, "targets": [others[0]],
                                         "elements": first_elements(action), "center": None, "aiming": False}
        action = state["action"]
        state["targets"] = [t for t in state["targets"] if t in others]
        on_map = bool(action.area) and battle.battle_type is BattleType.TACTICS
        limit = action.target_limit

        def pick_action(chosen) -> None:
            state.update(action=chosen, targets=[], elements=first_elements(chosen), center=None, aiming=False)
            self.refresh()

        body.add_widget(Picker({a: a.name for a in current.actions}, action, pick_action))
        body.add_widget(Text("   ".join(action_hit_badges(action)), color=theme.rgba("#aaaaaa"), size=theme.SMALL))
        if action.description:
            body.add_widget(Text(action.description, color=theme.rgba("#666666"), size=theme.SMALL))
        badges = [*([area_text(action)] if action.area else [f"up to {action.targets} target(s)"]),
                  *([] if action.area in ("user", "path") else [f"range {action.range}"]), f"{action.hits} hit(s)",
                  *([f"needs {action.requires_form}"] if action.requires_form else []),
                  *([f"ends in {action.end_form}"] if action.end_form else [])]
        body.add_widget(Text("   ".join(badges), color=theme.DIMMER, size=theme.SMALL))

        if on_map:
            if action.area == "target":
                body.add_widget(Btn("Cancel aiming" if state["aiming"] else
                                    ("Re-aim" if state["center"] else "Aim on the map"),
                                    lambda: (state.update(aiming=not state["aiming"]), self.refresh())))
            if action.area == "target" and state["center"] is None:
                body.add_widget(hint("Not aimed yet: tap Aim on the map, then a tile."))
            else:
                caught = battle.area_targets(current, action, state["center"])
                body.add_widget(hint("Catches: " + (", ".join(display_name(c) for c in caught) or "nobody")
                                     + ". Teammates get its support, enemies its damage."))
        else:
            body.add_widget(hint(f"Targets (up to {limit}):"))
            chips = Flow()
            for c in others:
                def toggle(c=c) -> None:
                    targets = state["targets"]
                    if c in targets:
                        targets.remove(c)
                    elif limit == 1:
                        targets[:] = [c]
                    elif len(targets) < limit:
                        targets.append(c)
                    else:
                        self.app.notify(f"{action.name} hits at most {limit} targets.", "warning")
                    self.refresh()

                chips.add_widget(Chip(display_name(c), active=c in state["targets"], on_press=toggle))
            body.add_widget(chips)

        # Every Action has an element (never BASIC); a multi-hit one with several can have one per hit —
        # the first is free, each other different one costs 1 more AP.
        per_hit = action.hits > 1 and len(action.available_elements) > 1
        cost = Text("", color=theme.rgba("#aaaaaa"), size=theme.SMALL + 1)

        def show_cost() -> None:
            total = battle.action_cost(action, elements=state["elements"])
            extra = total - action.cost
            cost.text = (f"{total} AP" + (f" (+{extra} for elements)" if extra else "")
                         + f" · {attacks_text(action.attacks)} ({current.attacks_remaining} left this turn)")

        def set_element(hit, value) -> None:
            state["elements"] = [value] * len(state["elements"]) if hit is None else [
                value if i == hit else e for i, e in enumerate(state["elements"])]
            show_cost()

        for hit in (range(action.hits) if per_hit else [None]):
            body.add_widget(Picker({e: e for e in action.available_elements}, state["elements"][hit or 0],
                                   lambda value, hit=hit: set_element(hit, value),
                                   label=f"Hit {hit + 1}" if per_hit else "Element"))
        show_cost()
        body.add_widget(cost)

        async def use() -> None:
            if not on_map and not state["targets"]:
                self.app.notify("Pick at least one target.", "negative")
                return
            if on_map and action.area == "target" and state["center"] is None:
                self.app.notify("Aim it first: tap Aim on the map, then a tile.", "negative")
                return
            outcome = await battle.use_action(current, [] if on_map else list(state["targets"]), action,
                                              elements=state["elements"], center=state["center"])
            self.app.notify_all(action_messages(action, outcome))
            if outcome.success:
                self._action_pick = None

        body.add_widget(Btn("Use Action", lambda: self.run(use())))

    def item_panel(self, body: Column, battle: Battle, current, others: list) -> None:
        body.add_widget(heading("Items"))
        item = Picker({i: i.name for i in current.locker}, current.locker[0])
        target = Picker({c: ("Yourself" if c is current else display_name(c)) for c in [current, *others]}, current,
                        label="On")
        body.add_widget(item)
        body.add_widget(target)

        async def use() -> None:
            outcome = battle.use_item(current, target.value, item.value)
            self.app.notify_all([(f"Used {item.value.name}.", "positive")] if outcome.success
                                else [refusal_message(outcome.reason)])

        body.add_widget(Btn("Use Item", lambda: self.run(use())))

    def traversal_panel(self, body: Column, battle: Battle, current) -> None:
        body.add_widget(heading("Traversal form"))
        available = battle.can_switch_traversal_form(current)
        none = "— none —"
        choice = Picker({none: none, **{f.name: f"{f.name} ({traversal_effects(f)})" for f in current.traversal_forms}},
                        current.traversal_form or none)
        body.add_widget(choice)

        async def switch() -> None:
            name = None if choice.value == none else choice.value
            outcome = battle.switch_traversal_form(current, name)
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
            outcome = battle.switch_shapeshift(current, name)
            who = display_name(current)
            self.app.notify_all([(f"{who} turns into {with_article(name)}." if name
                                  else f"{who} returns to their own body.", "info")]
                                if outcome.success else [refusal_message(outcome.reason)])

        body.add_widget(Btn("Shapeshift", lambda: self.run(shift())).set_enabled(available))
        if battle.is_beached(current):
            body.add_widget(hint("Beached: out of the water, you can't move until you change form."))
        body.add_widget(hint(("Once per turn; costs nothing and doesn't end your turn. A bigger body needs room "
                              "around you. " if available else "Already switched this turn. ")
                             + "You take on the shape's affinities when your turn ends."))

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

    def outcome(self, outcome) -> None:
        if not outcome.success:
            self.app.notify(*refusal_message(outcome.reason))
        self.refresh()

    async def guard(self, battle: Battle, current) -> None:
        outcome = battle.guard(current)
        self.app.notify(f"{display_name(current)} guards." if outcome.success
                        else f"Can't guard ({outcome.reason.replace('_', ' ')}).",
                        "info" if outcome.success else "negative")

    async def end_turn(self, battle: Battle) -> None:
        battle.pass_turn(battle.current.character)
        self.app.cpu_stalled = False

    def end_battle(self) -> None:
        app = self.app
        if app.battle is not None and not app.battle_is_test:
            app.battle.aftermath()  # the dead stay dead; those who left come back (real battles only)
        if app.cpu_loop is not None:
            app.cpu_loop.cancel()
            app.cpu_loop = None
        app.battle, app.battle_is_test, app.cpu_stalled = None, False, False
        self.moving = False
        self._action_pick = None
        app.back()

    # ── The CPU loop ─────────────────────────────────────────────────────────────

    def ensure_cpu_loop(self) -> None:
        app = self.app
        if app.cpu_loop is None or app.cpu_loop.done():
            app.cpu_loop = asyncio.ensure_future(self.run_cpu_turns(app.battle))

    def redraw_for(self, battle: Battle) -> None:
        if self.app.battle is not battle or self.manager is None or self.manager.current != self.name:
            raise _ScreenGone
        self.refresh()

    async def run_cpu_turns(self, battle: Battle) -> None:
        """Play out however many CPU turns come up in a row, redrawing and waiting after each thing they
        do, until it's a person's turn (or they've stalled: nobody's health changing for a long while)."""
        app = self.app

        def total_health() -> float:
            return sum(c.character.health for c in battle.combatants)

        async def after_step() -> None:
            self.redraw_for(battle)
            await asyncio.sleep(CPU_STEP_DELAY)
            self.redraw_for(battle)

        try:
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
