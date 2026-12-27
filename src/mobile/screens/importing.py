"""Bringing characters onto the phone: the JSON the desktop's Export writes (a character sheet's Export
button, or Export all on the Characters screen), from a file or pasted in. Read by
core.characters.characters_from_json, the same as the desktop's Import, so each joins the roster and is saved."""
from __future__ import annotations

from pathlib import Path

from kivy.metrics import dp
from kivy.uix.filechooser import FileChooserListView
from kivy.uix.textinput import TextInput

from core.battle_setup import display_name
from core.characters import characters_from_json
from mobile import files, theme
from mobile.screens.base import Page
from mobile.widgets import Btn, Column, Text, card, heading, hint

HOW_TO = ("On the computer, open the character's sheet and press Export (or Export all on the Characters "
          "screen). Send the .json file to this phone — by email, a chat app or a cloud drive — then pick it "
          "here, or open it, copy everything in it and paste it below.")


class ImportScreen(Page):
    title_text = "IMPORT"

    def __init__(self, **kw):
        super().__init__(**kw)
        self.pasted = ""
        self.browsing = False                 # the file browser's showing (not on Android: it has its own)
        self.results: list[tuple[str, str]] = []  # (text, kind) from the last import, shown on the page

    def build_body(self, body: Column) -> None:
        body.add_widget(hint(HOW_TO))
        for text, kind in self.results:
            body.add_widget(Text(text, color=theme.RED if kind == "negative" else theme.GOLD, size=theme.BODY))

        from_file = card(spacing=theme.GAP)
        from_file.add_widget(heading("From a file"))
        from_file.add_widget(Btn("Close the file list" if self.browsing else "Choose a file…", self.choose_file))
        if self.browsing:
            from_file.add_widget(self._browser())
        body.add_widget(from_file)

        pasted = card(spacing=theme.GAP)
        pasted.add_widget(heading("Paste its JSON"))
        self.paste_box = TextInput(text=self.pasted, hint_text='{"type": "DemonCharacter", ...}', multiline=True,
                                   size_hint_y=None, height=dp(180), background_color=theme.CARD_DARK,
                                   foreground_color=theme.TEXT, cursor_color=theme.TEXT,
                                   hint_text_color=theme.DIMMER, font_size=theme.SMALL, padding=(dp(10), dp(10)))
        self.paste_box.bind(text=lambda _box, text: setattr(self, "pasted", text))
        pasted.add_widget(self.paste_box)
        pasted.add_widget(Btn("Import what's pasted", self.import_pasted))
        body.add_widget(pasted)

    # ── Picking a file ─────────────────────────────────────────────────────────

    def choose_file(self) -> None:
        if files.system_picker_available():
            try:
                files.pick_text_file(self.import_text, self._couldnt_read)
            except Exception as exc:  # (the picker itself wouldn't open)
                self._couldnt_read(f"the file picker wouldn't open ({exc}); paste the JSON instead")
            return
        self.browsing = not self.browsing
        self.refresh()

    def _browser(self) -> FileChooserListView:
        browser = FileChooserListView(path=str(Path.home()), filters=["*.json"], size_hint_y=None, height=dp(320))
        browser.bind(on_submit=lambda _browser, picked, _touch: self._picked(picked))
        self.browser = browser
        return browser

    def _picked(self, picked) -> None:
        if not picked:
            return
        path = Path(picked[0])
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, ValueError) as exc:
            self._couldnt_read(str(exc))
            return
        self.browsing = False
        self.import_text(text, path.stem)

    def _couldnt_read(self, why: str) -> None:
        self.results = [(f"Couldn't read that file: {why}", "negative")]
        self.refresh()

    # ── Importing ───────────────────────────────────────────────────────────────

    def import_pasted(self) -> None:
        if not self.pasted.strip():
            self.results = [("Paste a character's JSON in the box first.", "negative")]
            self.refresh()
            return
        if self.import_text(self.pasted):
            self.pasted = ""
            self.refresh()

    def import_text(self, text: str, name: str | None = None) -> bool:
        """Import everyone in `text`; True if anyone came in. What happened shows on the page and as a toast."""
        added, problems = characters_from_json(text, file_id=name or None)
        self.results = [(f"Imported {display_name(c)}.", "positive") for c in added]
        self.results += [(f"Not imported — {problem}", "negative") for problem in problems]
        if added:
            self.app.notify(f"Imported {', '.join(display_name(c) for c in added)}.", "positive")
        self.refresh()
        return bool(added)
