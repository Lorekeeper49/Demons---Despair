"""The Kivy app: a stack of screens (title, roster, character sheet, battle setup, battle, the table's chat,
importing characters) over one asyncio loop — the battle engine is async (dice prompts are awaited) — plus
toast notifications, and answering the rolls the DM calls for while at a table (core/roll_answers.py), on
whatever screen is showing.
See src/mobile/main.py for how it's started."""
from __future__ import annotations

import asyncio

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.metrics import dp
from kivy.uix.anchorlayout import AnchorLayout
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.screenmanager import NoTransition, ScreenManager

from core.models import set_roll_prompt
from core.network import network
from core.roll_answers import RollAnswers
from core.roll_call import perform
from core.store import load_characters
from core.table_audio import PlayerAudio
from core.table_battle import PlayerBattle
from core.table_link import table_address
from core.table_party import Bringing
from mobile import links, theme
from mobile.roll_popup import kivy_roll_prompt
from mobile.table_audio import PhonePlayer
from mobile.widgets import Column, Text, paint

TOAST_SECONDS = 2.5


class DemonsApp(App):
    title = "Demons & Despair"

    def __init__(self, **kw):
        super().__init__(**kw)
        self.battle = None                       # the core.battle.Battle in progress, if any
        self.battle_is_test = False
        self.cpu_loop: asyncio.Task | None = None  # plays the CPU's turns (mobile/screens/battle.py)
        self.cpu_stalled = False                 # the CPU turns stopped getting anywhere: handed back
        self.cpu_report = None                   # what the last CPU step did: (battle, who, lines, log length)
        self.cpu_waiting = False                 # the CPU loop was waiting out a step when the screen was left

    def build(self):
        theme.register_fonts()
        Window.clearcolor = theme.BACKGROUND
        set_roll_prompt(kivy_roll_prompt)
        self.load_error = load_characters()

        from mobile.screens.battle import BattleScreen, TableBattleScreen
        from mobile.screens.battle_setup import BattleSetupScreen
        from mobile.screens.importing import ImportScreen
        from mobile.screens.roster import RosterScreen
        from mobile.screens.sheet import SheetScreen
        from mobile.screens.tables import TablesScreen
        from mobile.screens.title import TitleScreen

        self.screens = ScreenManager(transition=NoTransition())
        for screen in (TitleScreen(name="title"), RosterScreen(name="roster"), SheetScreen(name="sheet"),
                       BattleSetupScreen(name="battle_setup"), BattleScreen(name="battle"),
                       TableBattleScreen(name="table_battle"),
                       TablesScreen(name="tables"), ImportScreen(name="import")):
            self.screens.add_widget(screen)
        self.history: list[str] = []
        network.watchers.append(self.show_unread)
        # The rolls the DM calls for while this phone is at a table: rolled in the same popup as a battle's.
        self.bringing = Bringing(network, self.notify)  # which of this phone's characters are at the table
        self.bringing.watchers.append(self._characters_changed)
        self.audio = PlayerAudio(network, PhonePlayer())  # what the DM plays: music, ambience, sounds, voices
        self.roll_answers = RollAnswers(network, perform, self.notify)
        self.joined = PlayerBattle(network, opened=lambda: self.go("table_battle"), closed=self._battle_closed,
                                   notify=self.notify)  # the DM's battle, played from this phone
        self.joined.watchers.append(self._battle_changed)

        root = paint(FloatLayout(), theme.BACKGROUND)
        root.add_widget(self.screens)
        toasts = AnchorLayout(anchor_x="center", anchor_y="bottom", size_hint=(1, 1), padding=dp(16))
        self.toasts = Column(spacing=dp(6), size_hint_x=0.92)
        toasts.add_widget(self.toasts)
        root.add_widget(toasts)
        Window.bind(on_keyboard=self._on_key)
        if self.load_error:
            Clock.schedule_once(lambda *_: self.notify("Couldn't load the saved characters.", "negative"), 0)
        return root

    def on_start(self):
        links.listen(self.open_link)

    def on_pause(self):
        self.audio.player.hush()  # nothing here runs while the phone's locked or showing another app
        return True

    def on_resume(self):
        self.audio.replay()  # from where the DM's has got to by now

    def open_link(self, link: str) -> None:
        """A table's QR code was scanned: show Tables with its address filled in. Joining is still up to them."""
        address = table_address(link)
        if address is None:
            self.notify("That link isn't to a table.", "negative")
            return
        if not network.connected:
            self.screens.get_screen("tables").url = address
        elif network.url != address:
            self.notify("You're at another table. Leave it, then open the link again.", "negative")
        self.go("tables")

    def _characters_changed(self) -> None:
        """The DM changed one of the characters at the table (or someone was ticked): show it as it is now."""
        if self.screens.current in ("sheet", "tables", "roster"):
            self.screens.current_screen.refresh()

    def _battle_changed(self) -> None:
        self.show_unread()
        if self.screens.current == "table_battle":
            self.screens.current_screen.refresh()

    def _battle_closed(self, text: str | None) -> None:
        if text:
            self.notify(text)
        self.history = [name for name in self.history if name != "table_battle"]
        if self.screens.current == "table_battle":
            self.back() if self.history else self.go("title")

    # ── Navigation ──────────────────────────────────────────────────────────────

    def go(self, name: str, **kw) -> None:
        """Show a screen, remembering where we were for back()."""
        if self.screens.current != name:
            self.history.append(self.screens.current)
        screen = self.screens.get_screen(name)
        for key, value in kw.items():
            setattr(screen, key, value)
        self.screens.current = name
        screen.refresh()

    def back(self) -> None:
        if not self.history:
            return
        name = self.history.pop()
        self.screens.current = name
        self.screens.get_screen(name).refresh()

    def _on_key(self, _window, key, *_):
        if key == 27 and self.history:  # Android's back button (Escape on a PC): go back, don't quit
            self.back()
            return True
        return False

    # ── Toasts ──────────────────────────────────────────────────────────────────

    def notify(self, text: str, kind: str = "info") -> None:
        toast = paint(Column(padding=dp(10)), theme.TOAST_COLORS.get(kind, theme.TOAST_COLORS["info"]), radius=dp(8))
        toast.add_widget(Text(text, size=theme.BODY))
        self.toasts.add_widget(toast)
        Clock.schedule_once(lambda *_: self.toasts.remove_widget(toast), TOAST_SECONDS)

    def show_unread(self) -> None:
        for screen in self.screens.screens:
            screen.show_unread()

    def notify_all(self, messages) -> None:
        for text, kind in messages:
            self.notify(text, kind)

    @staticmethod
    def spawn(coroutine) -> asyncio.Task:
        """Run an async handler (anything that may roll dice) from a button press."""
        return asyncio.ensure_future(coroutine)
