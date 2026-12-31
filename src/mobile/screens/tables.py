"""Joining a table (the game server, core/network.py) and its chat: who's there, each with a tick for
whether they get your messages, the log, and the line to write in."""
from __future__ import annotations

from kivy.clock import Clock
from kivy.core.window import Window
from kivy.metrics import dp
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput

from core.battle_setup import display_name
from core.i18n import options, save_options
from core.network import network
from mobile import theme
from mobile.screens.base import Page
from mobile.widgets import Btn, Chip, Column, Flow, Row, Text, card, heading, hint, search_box

_SHOWN = 100  # how much of the log is shown


class TablesScreen(Page):
    title_text = "Table chat"

    def __init__(self, **kw):
        super().__init__(**kw)
        self.url, self.name_text, self.dm = options["table_url"] or "wss://", "", False
        self.connecting = False
        self.sound_line: Text | None = None
        # Who gets it stays put above the log, and the line to write in below it.
        self.people = Column(padding=(theme.PAD, 0, theme.PAD, theme.GAP), spacing=dp(6))
        self.people_scroll = ScrollView(do_scroll_x=False, bar_width=dp(4), size_hint_y=None, height=0)
        self.people_scroll.add_widget(self.people)
        self.people.bind(height=lambda *_: self._fit_people())
        self.compose = Row(height=0, padding=(theme.PAD, dp(4)))
        self.box: TextInput = search_box("Message…", lambda _text: None)
        self.box.text_validate_unfocus = False
        self.box.bind(on_text_validate=lambda *_: self.send())
        self.compose.add_widget(self.box)
        self.send_button = Btn("Send", self.send, width=dp(80))
        self.compose.add_widget(self.send_button)
        self.outer.add_widget(self.people_scroll, index=1)
        self.outer.add_widget(self.compose)
        self.body.padding = (theme.PAD, dp(4), theme.PAD, dp(8))
        network.watchers.append(self.changed)
        network.message_watchers.append(self.said)

    def on_enter(self, *_):
        Window.softinput_mode = "below_target"  # the keyboard mustn't cover the line being written

    def on_leave(self, *_):
        Window.softinput_mode = ""

    @property
    def showing(self) -> bool:
        return self.app is not None and self.app.screens.current == self.name

    def changed(self) -> None:
        """Who's at the table changed, or who's ticked, or the connection."""
        if self.showing:
            self.refresh()

    def said(self, msg: dict) -> None:
        if self.showing:
            network.unread = 0
            self.body.add_widget(self._message(msg))
            self.to_bottom()
        elif msg.get("type") == "chat" and self.app is not None:
            text = str(msg.get("content", ""))
            self.app.notify(f"{msg.get('from')}: {text[:100]}{'…' if len(text) > 100 else ''}")
        if self.app is not None:
            self.app.show_unread()

    def refresh(self) -> None:
        network.unread = 0
        super().refresh()
        self.app.show_unread()
        self.compose.height = theme.ROW + dp(8) if network.connected else 0
        self.compose.opacity = 1 if network.connected else 0
        self.compose.disabled = not network.connected
        self._build_people()
        self.to_bottom()

    def to_bottom(self) -> None:
        # Only once there's more than fits, or a short log would hang from the bottom.
        Clock.schedule_once(lambda *_: setattr(
            self.scroll, "scroll_y", 0 if network.connected and self.body.height > self.scroll.height else 1), 0.05)

    # ── Who gets it ─────────────────────────────────────────────────────────────

    def _fit_people(self) -> None:
        self.people_scroll.height = min(self.people.height, max(dp(300), Window.height * 0.45)) if network.connected else 0

    def _build_people(self) -> None:
        self.people.clear_widgets()
        if network.connected:
            you = f"{network.name}{' (DM)' if network.is_dm else ''}"
            self.people.add_widget(heading(f"Who gets your messages (you're {you})"))
            chips = Flow()
            chips.add_widget(self._chip("Everyone", network.to_all, lambda: network.tick_everyone(not network.to_all)))
            for name in network.people:
                note = " (DM)" if name == network.dm else ""
                note += " (offline)" if name not in network.available_clients else ""
                chips.add_widget(self._chip(name + note, network.is_ticked(name),
                                            lambda name=name: network.tick(name, not network.is_ticked(name))))
            self.people.add_widget(chips)
            if not network.people:
                line = "Nobody else is at the table yet."
            elif network.to_all:
                line = "Goes to everyone at the table."
            elif network.recipients:
                line = f"Only {', '.join(n for n in network.people if n in network.recipients)} will see it."
            else:
                line = "Nobody's ticked: tap who should get it."
            self.people.add_widget(hint(line))
            leave = Btn("Leave the table", lambda: self.app.spawn(network.disconnect()), primary=False)
            leave.height = dp(32)
            self.sound_line = None
            if not network.is_dm:
                self._sound(self.people)
            if not network.is_dm:  # (below who gets the messages, which has to stay in sight)
                self._your_characters(self.people)
            self.people.add_widget(leave)
        self._fit_people()

    @staticmethod
    def _chip(text: str, on: bool, press) -> Chip:
        chip = Chip(("[x] " if on else "[  ] ") + text, active=on, on_press=press)
        return chip

    # ── What the DM plays ───────────────────────────────────────────────────────

    def _sound(self, box) -> None:
        audio = self.app.audio
        box.add_widget(heading("Sound"))
        chips = Flow()
        chips.add_widget(self._chip("Hear what the DM plays", audio.on, lambda: self._turn_sound(not audio.on)))
        box.add_widget(chips)
        self.sound_line = hint(audio.line)
        box.add_widget(self.sound_line)
        if self.sound_changed not in audio.watchers:
            audio.watchers.append(self.sound_changed)

    def sound_changed(self) -> None:
        if self.sound_line is not None:
            self.sound_line.text = self.app.audio.line

    def _turn_sound(self, on: bool) -> None:
        self.app.audio.turn(on)
        self.refresh()

    # ── Which characters this player is using ───────────────────────────────────

    def _your_characters(self, box) -> None:
        bringing = self.app.bringing
        box.add_widget(heading("Your characters"))
        box.add_widget(hint("Tick who you're using: the DM gets their sheets. Tap Sheet to open one."
                            if bringing.candidates() else
                            "No player characters on this phone yet: import one from Characters."))
        for c in bringing.candidates():
            on = bringing.is_brought(c)
            row = Row(height=dp(40), spacing=dp(6))
            health = "DEAD" if c.dead else f"{c.health:g}/{c.max_health:g} HP"
            pick = Btn(f"{'[x]' if on else '[  ]'} {display_name(c)}  {health}",
                       lambda c=c, on=on: self._bring(c, not on), primary=on)
            pick.height = dp(40)
            sheet = Btn("Sheet", lambda c=c: self.app.go("sheet", character=c), primary=False, width=dp(76))
            sheet.height = dp(40)
            row.add_widget(pick)
            row.add_widget(sheet)
            box.add_widget(row)

    def _bring(self, character, on: bool) -> None:
        try:
            self.app.bringing.bring(character, on)
        except ValueError as exc:
            self.app.notify(str(exc), "warning")

    # ── Joining ─────────────────────────────────────────────────────────────────

    def build_body(self, body: Column) -> None:
        if not network.connected:
            entry = card(spacing=theme.GAP)
            entry.add_widget(heading("Join a table"))
            entry.add_widget(hint("Scan the QR code on the DM's Tables screen with this phone's camera, or type "
                                  "the address."))
            for hint_text, value, keep in (("The table's address (wss://…)", self.url, "url"),
                                           ("Your name", self.name_text, "name_text")):
                field = search_box(hint_text, lambda text, keep=keep: setattr(self, keep, text))
                field.text = value
                entry.add_widget(field)
            chips = Flow()
            chips.add_widget(self._chip("I'm the DM", self.dm, self._toggle_dm))
            entry.add_widget(chips)
            if self.connecting:
                entry.add_widget(hint("A server nobody has used for a while can take a minute to wake up."))
            entry.add_widget(Btn("Connecting…" if self.connecting else "Connect", lambda: self.app.spawn(self.connect()))
                             .set_enabled(not self.connecting))
            body.add_widget(entry)
            if not self.dm:
                mine = card(spacing=theme.GAP)
                self._your_characters(mine)
                body.add_widget(mine)
        for msg in network.messages[-_SHOWN:]:
            body.add_widget(self._message(msg))

    def _toggle_dm(self) -> None:
        self.dm = not self.dm
        self.refresh()

    async def connect(self) -> None:
        if self.connecting or network.connected:
            return
        self.connecting = True
        self.refresh()
        try:
            error = await network.connect(self.url.strip(), self.name_text.strip() or ("DM" if self.dm else "Player"),
                                          dm=self.dm)
        finally:
            self.connecting = False
        self.changed()
        if error:
            self.app.notify(f"Couldn't join: {error}", "negative")
        else:
            self.url = options["table_url"] = network.url
            save_options()

    # ── The log ─────────────────────────────────────────────────────────────────

    @staticmethod
    def _message(msg: dict) -> Text | Column:
        if msg.get("type") != "chat":
            return hint(f"- {msg.get('content', '')}")
        private = bool(msg.get("to"))
        entry = card(padding=dp(8), color=theme.RED_DARK if msg.get("_sent") else theme.CARD,
                     border=theme.GOLD if private else theme.BORDER)
        sender = "You" if msg.get("_sent") else msg.get("from", "?")
        entry.add_widget(Text(f"{msg.get('timestamp', '')}  {sender} to {network.addressed(msg)}",
                              color=theme.GOLD if private else theme.DIM, size=theme.SMALL, bold=True))
        entry.add_widget(Text(str(msg.get("content", ""))))
        return entry

    def send(self) -> None:
        text = self.box.text
        if text.strip():
            self.box.text = ""  # before sending, so a second tap can't send it twice
            self.app.spawn(self._send(text))

    async def _send(self, text: str) -> None:
        error = await network.send_chat(text)
        if error:
            self.box.text = self.box.text or text
            self.app.notify(f"Not sent: {error}.", "negative")


