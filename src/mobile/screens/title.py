"""The title screen: the flickering DEMONS & DESPAIR, and the way into everything else."""
from __future__ import annotations

import asyncio

from kivy.metrics import dp, sp
from kivy.uix.widget import Widget

from core.constants import TITLE_WORDS
from core.models import _animate_word
from mobile import theme
from mobile.screens.base import Page
from mobile.widgets import Btn, Column, Text


class TitleScreen(Page):
    show_back = False

    def __init__(self, **kw):
        super().__init__(**kw)
        self._tasks: list[asyncio.Task] = []

    def build_body(self, body: Column) -> None:
        body.add_widget(Widget(size_hint_y=None, height=dp(90)))
        self.demons = Text("DEMONS", color=theme.RED, size=sp(52), bold=True, align="center", font=theme.TITLE_FONT)
        body.add_widget(self.demons)
        body.add_widget(Text("&", color=theme.rgba("#cc2222", 0.3), size=sp(80), align="center"))
        self.despair = Text("DESPAIR", color=theme.RED, size=sp(52), bold=True, align="center", font=theme.TITLE_FONT)
        body.add_widget(self.despair)
        body.add_widget(Widget(size_hint_y=None, height=dp(60)))
        body.add_widget(Btn("Characters", lambda: self.app.go("roster")))
        body.add_widget(Btn("Battle", lambda: self.app.go("battle_setup", test=False)))
        body.add_widget(Btn("Test Battle", lambda: self.app.go("battle_setup", test=True)))
        body.add_widget(Btn("Tables & chat", lambda: self.app.go("tables")))

    def on_enter(self, *_):
        self.refresh()
        self._tasks = [asyncio.ensure_future(_animate_word(self.demons, "DEMONS", *TITLE_WORDS)),
                       asyncio.ensure_future(_animate_word(self.despair, "DESPAIR", *TITLE_WORDS))]

    def on_leave(self, *_):
        for task in self._tasks:
            task.cancel()
        self._tasks = []
