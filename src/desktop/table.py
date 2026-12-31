"""The desktop app's part in who's at the table (core/table_party.py): `bringing` when it's a player's, `table`
when it's the DM's, the way to a character's sheet, and players' dice in the DM's battles."""
from __future__ import annotations

from nicegui import ui

import desktop.state as state
from core.models import set_remote_roll
from core.roll_call import RollRequest
from core.table_party import Bringing, DMTable
from desktop import roll_calls
from desktop.network import network

bringing = Bringing(network, roll_calls.notify)
table = DMTable(network)


def watch(side, element, redraw) -> None:
    """Call `redraw` whenever `side`'s characters change, for as long as `element` is on a page."""
    def changed() -> None:
        if element.is_deleted:
            side.watchers.remove(changed)
        else:
            with element:
                redraw()
    side.watchers.append(changed)


def open_sheet(character, back: str) -> None:
    """Show a character's sheet, whose back button leads to `back`."""
    state.selected_character, state.page_subroute, state.sheet_back = character, "", back
    ui.navigate.to("/character_detail")


async def _players_roll(character, sides, parts, name, what, advantage) -> int | None:
    """A roll in a battle for a character whose player is at the table: they make it, on their own app."""
    player = table.player_of(character)
    if player is None:
        return None
    request = RollRequest(name, f"{what}, d{sides}" if what else f"d{sides}", sides,
                          tuple((label, bonus) for label, bonus in parts if bonus), advantage)
    return await roll_calls.roll_by_player(player, request)


set_remote_roll(_players_roll)
