"""The mobile roll prompt: the roulette popup core.models.prompt_roll shows a person rolling — the Kivy
twin of desktop/roll_dialog.py. Type in what a real die showed, or let the app roll."""
from __future__ import annotations

import asyncio
import random

from kivy.metrics import dp
from kivy.uix.modalview import ModalView
from kivy.uix.textinput import TextInput

from core.models import animate_roulette, roulette_values, typed_roll_result
from mobile import theme
from mobile.widgets import Btn, Column, Row, Text, paint

# The popup that's open, if any — so a test (or a "roll for everyone" button later) can answer it.
open_popups: list["RollPopup"] = []

# How long the roulette stays stopped on the result before the popup closes, so everyone sees what the
# roll came to (0 = close at once; tests/mobile_walkthrough.py sets that).
RESULT_HOLD_SECONDS = 2.5


class RollPopup(ModalView):
    def __init__(self, sides: int, bonus: int, names: str, title_suffix: str = "", describe=None):
        super().__init__(size_hint=(0.9, None), auto_dismiss=False, background_color=(0, 0, 0, 0.7))
        self.sides, self.bonus, self.describe = sides, bonus, describe
        self.values = roulette_values(sides, bonus)
        self.result: asyncio.Future = asyncio.get_event_loop().create_future()
        bonus_text = f" {bonus:+d}" if bonus else ""

        box = paint(Column(padding=dp(20), spacing=dp(10)), theme.CARD, radius=dp(10), border=theme.BORDER_LIGHT)
        box.bind(height=lambda *_: setattr(self, "height", box.height))  # as tall as what's in it
        box.add_widget(Text(f"Rolling d{sides}{bonus_text} — {names}{title_suffix}", color=theme.DIM,
                            size=theme.SMALL + 1, align="center"))
        self.roulette = Text(str(self.values[0]), color=theme.RED, size=dp(44), bold=True, align="center",
                             font=theme.TITLE_FONT)
        box.add_widget(self.roulette)
        # How the result came about and what it means (core.models.prompt_roll's `describe`), once it's in.
        self.breakdown = Text("", color=theme.TEXT, size=theme.SMALL + 1, align="center")
        box.add_widget(self.breakdown)
        self.manual = TextInput(hint_text="Rolled physically? Type the natural number", multiline=False,
                                input_filter="int", size_hint_y=None, height=theme.ROW,
                                background_color=theme.CARD_DARK, foreground_color=theme.TEXT,
                                hint_text_color=theme.DIMMER, font_size=theme.BODY, padding=(dp(10), dp(12)))
        box.add_widget(self.manual)
        self.error = Text("", color=theme.RED, size=theme.SMALL, align="center")
        box.add_widget(self.error)
        buttons = Row()
        self.buttons = [Btn("Use that roll", self.use_typed), Btn("Roll for me", self.roll_for_me)]
        for button in self.buttons:
            buttons.add_widget(button)
        self._stopped = False
        box.add_widget(buttons)
        self.add_widget(box)
        self._spin = asyncio.ensure_future(animate_roulette(self.roulette, *self.values, hold=0.03, rand=True))

    def use_typed(self) -> None:
        # The natural number from a real die counts as its roulette entry (+ the bonus; a d20's 1/20 is -20/50).
        try:
            value = typed_roll_result(self.sides, self.bonus, self.manual.text)
        except ValueError as exc:
            self.error.text = str(exc)
            return
        self._finish(value)

    def roll_for_me(self) -> None:
        self._finish(random.choice(self.values))

    def _finish(self, value: int) -> None:
        if self._stopped:  # a result's already in: it's only being shown
            return
        self._stopped = True
        self._spin.cancel()
        self.roulette.text = str(value)
        self.error.text = ""
        if self.describe is not None:
            self.breakdown.text = self.describe(value)
        self.manual.disabled = True
        for button in self.buttons:
            button.disabled = True
        if self in open_popups:
            open_popups.remove(self)
        asyncio.ensure_future(self._close_after_showing(value))

    def call_off(self) -> None:
        """Nobody needs this roll any more (the DM called it off, or left the table): close it unrolled."""
        self._stopped = True
        self._spin.cancel()
        if self in open_popups:
            open_popups.remove(self)
        self.dismiss()

    async def _close_after_showing(self, value: int) -> None:
        """Hold the result on screen, then hand it back -- the battle goes on only once it closes."""
        await asyncio.sleep(RESULT_HOLD_SECONDS)
        self.dismiss()
        if not self.result.done():
            self.result.set_result(value)


async def kivy_roll_prompt(sides: int, bonus: int, names: str, title_suffix: str = "", *, describe=None) -> int:
    popup = RollPopup(sides, bonus, names, title_suffix, describe)
    open_popups.append(popup)
    popup.open()
    try:
        return await popup.result
    except asyncio.CancelledError:  # the roll was called off while it was showing
        popup.call_off()
        raise
