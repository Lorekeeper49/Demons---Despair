"""The character roster: every saved character; tap one to open its sheet."""
from __future__ import annotations

from kivy.metrics import dp

from core.battle_setup import display_name
from core.i18n import t
from core.store import characters
from mobile import theme
from mobile.screens.base import Page
from mobile.widgets import Btn, Column, Text, card, hint


class RosterScreen(Page):
    title_text = "CHARACTERS"

    def build_body(self, body: Column) -> None:
        if not characters:
            body.add_widget(hint("No characters yet. Make them in the desktop app's character creator "
                                 "or import them there; they're saved in characters.pkl."))
        for character in characters:
            entry = card(padding=dp(4))
            entry.add_widget(Btn(display_name(character), lambda c=character: self.app.go("sheet", character=c)))
            species = character.species + (f" / {character.secondary_species}" if character.secondary_species else "")
            dead = " — DEAD" if character.dead else ""
            entry.add_widget(Text(f"  {species} — {character.role}{dead}", color=theme.DIM, size=theme.SMALL, italic=True))
            body.add_widget(entry)
        body.add_widget(Text(t("autosave_warning"), color=theme.rgba("#ffffff", 0.25), size=theme.SMALL,
                             italic=True, align="center"))
