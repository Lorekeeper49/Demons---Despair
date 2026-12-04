"""The mobile roll prompt: the roulette popup core.models.prompt_roll shows a person rolling — the Kivy
twin of desktop/roll_dialog.py. Type in what a real die showed, or let the app roll."""
from __future__ import annotations

import asyncio
import random

from kivy.metrics import dp
from kivy.uix.modalview import ModalView
from kivy.uix.textinput import TextInput

from core.models import animate_roulette, roulette_values
from mobile import theme
from mobile.widgets import Btn, Column, Row, Text, paint

# The popup that's open, if any — so a test (or a "roll for everyone" button later) can answer it.
open_popups: list["RollPopup"] = []


class RollPopup(ModalView):
    def __init__(self, sides: int, bonus: int, names: str, title_suffix: str = ""):
        super().__init__(size_hint=(0.9, None), auto_dismiss=False, background_color=(0, 0, 0, 0.7))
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
        self.manual = TextInput(hint_text="Rolled physically? Type the natural number", multiline=False,
                                input_filter="int", size_hint_y=None, height=theme.ROW,
                                background_color=theme.CARD_DARK, foreground_color=theme.TEXT,
                                hint_text_color=theme.DIMMER, font_size=theme.BODY, padding=(dp(10), dp(12)))
        box.add_widget(self.manual)
        self.error = Text("", color=theme.RED, size=theme.SMALL, align="center")
        box.add_widget(self.error)
        buttons = Row()
        buttons.add_widget(Btn("Use that roll", self.use_typed))
        buttons.add_widget(Btn("Roll for me", self.roll_for_me))
        box.add_widget(buttons)
        self.add_widget(box)
        self._spin = asyncio.ensure_future(animate_roulette(self.roulette, *self.values, hold=0.03, rand=True))

    def use_typed(self) -> None:
        try:
            value = int(self.manual.text)
        except ValueError:
            self.error.text = "Type a number first."
            return
        if not min(self.values) <= value <= max(self.values):
            self.error.text = f"It has to be between {min(self.values)} and {max(self.values)}."
            return
        self._finish(value)

    def roll_for_me(self) -> None:
        self._finish(random.choice(self.values))

    def _finish(self, value: int) -> None:
        self._spin.cancel()
        self.roulette.text = str(value)
        if not self.result.done():
            self.result.set_result(value)
        if self in open_popups:
            open_popups.remove(self)
        self.dismiss()


async def kivy_roll_prompt(sides: int, bonus: int, names: str, title_suffix: str = "") -> int:
    popup = RollPopup(sides, bonus, names, title_suffix)
    open_popups.append(popup)
    popup.open()
    return await popup.result
