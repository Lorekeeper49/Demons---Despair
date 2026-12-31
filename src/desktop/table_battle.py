"""The desktop's part in playing a battle at a table (core/table_battle.py): `shared` is the DM's battle as the
players' apps get it, `joined` the DM's battle in this app when it's a player's, which opens by itself."""
from __future__ import annotations

from nicegui import context, ui

import desktop.state as state
from core.table_battle import DMBattle, PlayerBattle
from desktop import roll_calls
from desktop.network import network
from desktop.table import table, watch

ROUTE = "/table_battle"


# ── The DM's app ──

def _stage():
    client = roll_calls.live_client()
    return client.content if client is not None else None


def _redraw() -> None:
    screen = state.battle_screen
    if screen is not None and not screen[0].is_deleted and state.current_battle is shared.battle:
        with screen[0]:
            screen[1]()


def _report(battle) -> tuple | None:
    if state.cpu_report is None:
        return None
    reported, who, lines, length = state.cpu_report
    return (who, lines) if reported is battle and length == len(battle.log) else None


shared = DMBattle(table, stage=_stage, redraw=_redraw, report=_report)


# ── A player's app ──

def _showing(client) -> bool:
    return client.sub_pages_router.current_path.split("?")[0].rstrip("/") == ROUTE


def _go(path: str, *, only_from_battle: bool = False) -> None:
    client = roll_calls.live_client()
    if client is not None and (not only_from_battle or _showing(client)):
        with client.content:
            ui.navigate.to(path)


def _closed(text: str | None) -> None:
    if text:
        roll_calls.notify(text)
    _go("/tables", only_from_battle=True)


joined = PlayerBattle(network, opened=lambda: _go(ROUTE), closed=_closed, notify=roll_calls.notify)


def battle_button() -> None:
    """In the shell, over every screen but the battle's own: the way back to it."""
    client = context.client
    button = ui.button("Back to the battle", icon="gavel", on_click=lambda: ui.navigate.to(ROUTE)).classes(
        "dnd-btn").style("position: fixed; left: 14px; bottom: 14px; z-index: 1500; padding: 6px 16px;")

    def update() -> None:
        if not button.is_deleted:
            button.set_visibility(joined.battle is not None and not _showing(client))
    client.sub_pages_router.on_path_changed(lambda _path: update())
    watch(joined, button, update)
    update()
