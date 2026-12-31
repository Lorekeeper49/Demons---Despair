"""
Single-page-app shell.

All in-app navigation (title, characters, character detail/creator, tables)
lives as ui.sub_pages() views inside one real page, instead of separate
@ui.page routes. ui.navigate.to("/characters") etc. already detects the
ui.sub_pages() element and routes client-side automatically, so nothing
changes at call sites — the whole point is that navigating between views
never reloads the page, so audio (and any other page-global state) survives
naturally instead of needing to be rebuilt/resumed on every transition.

dm_display.py is deliberately NOT one of these views — it is meant to open
in its own separate browser window on a second monitor, which only works as
a real, independent @ui.page.
"""
from nicegui import context, ui

from core.store import ensure_loaded
from desktop import chat, roll_calls, table_battle
from desktop.theme import apply_global_styles
from desktop.pages.title import title_view
from desktop.pages.characters import characters_view
from desktop.pages.character_detail import character_detail_view
from desktop.pages.character_creator import character_creator_view
from desktop.pages.tables import tables_view
from desktop.pages.dm_operator import dm_operator_view
from desktop.pages.battle import battle_view, table_battle_view, test_battle_view

_ROUTES = {
    "/": title_view,
    "/characters": characters_view,
    "/character_detail": character_detail_view,
    "/character_creator": character_creator_view,
    "/tables": tables_view,
    "/dm_operator": dm_operator_view,
    "/battle": battle_view,
    "/test_battle": test_battle_view,
    "/table_battle": table_battle_view,
}


def _shell() -> None:
    apply_global_styles()
    # Before any view: a character made on a page opened straight from its address (/character_creator)
    # would otherwise be saved into an empty roster, over everyone already in the file.
    ensure_loaded()
    roll_calls.register_client(context.client)  # where a roll the DM calls for can be shown
    ui.sub_pages(_ROUTES)
    table_battle.battle_button()
    chat.chat_window()  # over every screen, while at a table


@ui.page("/")
def index_page() -> None:
    _shell()


@ui.page("/{_:path}")
def catch_all_page() -> None:
    """Lets a direct load/refresh of e.g. /tables land on the right view."""
    _shell()
