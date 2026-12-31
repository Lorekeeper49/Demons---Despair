"""Rolls the DM calls for (the DM Operator's "Call a Roll" panel): who was asked, how, and what they got.

A character's roll happens either on this screen, one prompt after another, or on a player's own
computer: the request goes to them through the Tables connection (desktop/network.py), their app shows
the same roll prompt whatever page they're on, and the result comes back. Calls live here rather than
on the page, so they survive leaving the DM Operator screen."""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field

from nicegui import ui

from core.roll_answers import RollAnswers
from core.roll_call import RollRequest, build_request, passes, perform, roll_silently
from desktop.network import network
from desktop.roll_dialog import call_off

_log = logging.getLogger(__name__)

WAITING, ROLLING, DONE, STOPPED = "waiting", "rolling", "done", "stopped"
ACK_SECONDS = 8   # how long a player's app gets to say it has the request before the DM is told it hasn't
PAGE_CHECK_SECONDS = 0.5  # how often a prompt checks that its page is still there
_MAX_CALLS = 20   # how many calls the panel remembers


@dataclass
class Entry:
    """One character's part of a call. `via`: the player it was sent to, None for this screen."""
    request: RollRequest
    via: str | None = None
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    status: str = WAITING
    value: int | None = None
    note: str = ""
    sent_at: float = 0.0
    character: object = None
    settled: asyncio.Event = field(default_factory=asyncio.Event)  # set once it's not pending any more

    @property
    def pending(self) -> bool:
        return self.status in (WAITING, ROLLING)


@dataclass
class Call:
    what: str
    dc: int | None
    entries: list[Entry]

    def ranked(self) -> list[Entry]:
        """Highest first once everyone's in (the order to go in, for an initiative call)."""
        if any(entry.pending for entry in self.entries):
            return self.entries
        return sorted(self.entries, key=lambda e: e.value if e.value is not None else -10_000, reverse=True)


calls: list[Call] = []        # newest first
_battle_rolls: list[Entry] = []  # sent to a player by a battle, not by the roll panel (roll_by_player)
on_change = None              # the panel on show redraws itself through this
_clients: list = []           # every page of the app that's been opened, oldest first
# The prompts this screen's own calls are showing (or have queued), by entry id. Another app's requests
# are answered by `answers` (core/roll_answers.py) at the bottom.
_tasks: dict[str, asyncio.Task] = {}
_screen_lock = asyncio.Lock()             # one prompt at a time


def register_client(client) -> None:
    """Called for each page of the app: where a prompt can be shown."""
    _clients[:] = [c for c in _clients if not c.is_deleted]
    _clients.append(client)


def live_client():
    return next((c for c in reversed(_clients) if not c.is_deleted and c.has_socket_connection), None)


def _changed() -> None:
    if on_change is not None:
        try:
            on_change()
        except Exception:
            _log.exception("couldn't redraw the roll panel")


def notify(text: str, kind: str = "info") -> None:
    client = live_client()
    if client is not None:
        with client.content:
            ui.notify(text, type=kind)


async def _prompt_here(request: RollRequest, on_start=None) -> int:
    """The prompt, on the page that's open. If that page goes away before the roll's made (it was
    reloaded), the prompt comes back on the next one instead of being lost with it."""
    async with _screen_lock:
        if on_start is not None:
            on_start()
        while True:
            client = live_client()
            if client is None:
                await asyncio.sleep(PAGE_CHECK_SECONDS)
                continue
            rolling = asyncio.create_task(_perform_on(client, request))
            try:
                while not rolling.done() and not client.is_deleted:
                    await asyncio.wait([rolling], timeout=PAGE_CHECK_SECONDS)
                if rolling.done():
                    return rolling.result()
            finally:  # (also when the roll's called off)
                if not rolling.done():
                    rolling.cancel()
                    await asyncio.gather(rolling, return_exceptions=True)


async def _perform_on(client, request: RollRequest) -> int:
    with client.content:
        return await perform(request)


# ── The DM's side ─────────────────────────────────────────────────────────────────

async def call_roll(targets: list[tuple], check: str, *, dc: int | None = None, extra: int = 0,
                    sides: int = 20) -> Call:
    """Ask for a roll. `targets`: (character, name, advantage, player's connection name or None) each."""
    entries = []
    for character, name, advantage, via in targets:
        request = build_request(character, name, check, advantage=advantage, extra=extra, sides=sides)
        entries.append(Entry(request, None if character.is_cpu else via, character=character))
    if not entries:
        raise ValueError("Pick who rolls first.")
    call = Call(entries[0].request.what, dc, entries)
    calls.insert(0, call)
    for old in calls[_MAX_CALLS:]:
        for entry in old.entries:
            await cancel(entry)
    del calls[_MAX_CALLS:]
    for entry in entries:
        await _ask(entry)
    _changed()
    return call


async def _ask(entry: Entry) -> None:
    entry.status, entry.note, entry.value = WAITING, "", None
    if entry.character is not None and entry.character.is_cpu:
        _finish(entry, roll_silently(entry.request))
    elif entry.via is None:
        _start(entry.id, _roll_on_this_screen(entry))
    else:
        entry.sent_at = time.monotonic()
        error = await network.send({"type": "roll_request", "to": [entry.via], "id": entry.id,
                                    "request": entry.request.to_message()})
        if error:
            _stop(entry, f"couldn't send it: {error}")
        else:
            _start(entry.id, _watch_for_ack(entry))


def _start(key: str, coroutine) -> None:
    task = _tasks[key] = asyncio.create_task(coroutine)
    task.add_done_callback(lambda done: _tasks.pop(key, None) if _tasks.get(key) is done else None)


async def _roll_on_this_screen(entry: Entry) -> None:
    def started() -> None:
        entry.status = ROLLING
        _changed()

    call_off.set(lambda: cancel(entry))  # (this task's own: the dialog covers the panel's buttons)
    try:
        value = await _prompt_here(entry.request, started)
    except Exception as exc:
        _log.exception("a called roll failed")
        _stop(entry, str(exc))
        return
    _finish(entry, value)


async def _watch_for_ack(entry: Entry) -> None:
    await asyncio.sleep(ACK_SECONDS)
    if entry.status == WAITING:
        entry.note = (f"{entry.via}'s app hasn't answered: it, or the server, may be an older version. "
                      "You can roll it here instead.")
        _changed()


def _finish(entry: Entry, value: int) -> None:
    entry.status, entry.value, entry.note = DONE, value, ""
    entry.settled.set()
    _changed()


def _stop(entry: Entry, note: str) -> None:
    entry.status, entry.note = STOPPED, note
    entry.settled.set()
    _changed()


async def cancel(entry: Entry) -> None:
    """Call a roll off, closing its prompt wherever it's showing."""
    if not entry.pending:
        return
    entry.status, entry.note = STOPPED, "called off"
    entry.settled.set()
    task = _tasks.pop(entry.id, None)
    if task is not None:
        task.cancel()
    if entry.via is not None:
        await network.send({"type": "roll_cancel", "to": [entry.via], "id": entry.id})
    _changed()


async def roll_here(entry: Entry) -> None:
    """Ask again, on this screen: for a player who's gone, or whose app doesn't answer."""
    await cancel(entry)
    entry.id, entry.via = uuid.uuid4().hex, None  # a new id, so a late answer to the old one is ignored
    await _ask(entry)


async def roll_by_player(player: str, request: RollRequest) -> int | None:
    """Have `player` make a battle's roll in their own app, with a note here that it's being waited for.
    None if it has to be rolled here after all: the DM chose to, or the player's gone or can't answer."""
    entry = Entry(request, player, sent_at=time.monotonic())
    _battle_rolls.append(entry)
    with ui.dialog().props("persistent") as dialog, ui.card().style(
        "background: #111111; border: 1px solid #333; padding: 20px; align-items: center; max-width: 360px;"
    ):
        ui.label(f"Waiting for {player} to roll").classes("cinzel").style("color: #cc2222; font-size: 18px;")
        ui.label(f"{request.name}: {request.what}").style("color: #ccc; font-size: 13px;")
        late = ui.label(f"{player}'s app hasn't answered yet. You can roll it here instead.").style(
            "color: #d4a017; font-size: 12px; text-align: center;")
        late.set_visibility(False)
        ui.button("Roll it here instead", on_click=lambda: cancel(entry)).classes("dnd-btn-ghost").style(
            "font-size: 12px; padding: 4px 12px;")
    dialog.open()
    try:
        error = await network.send({"type": "roll_request", "to": [player], "id": entry.id,
                                    "request": request.to_message()})
        if error:
            return None
        try:
            await asyncio.wait_for(entry.settled.wait(), ACK_SECONDS)
        except TimeoutError:
            if entry.status == WAITING and not late.is_deleted:
                late.set_visibility(True)
            await entry.settled.wait()
        return entry.value
    finally:
        _battle_rolls.remove(entry)
        if entry.pending:  # (whatever was waiting for it was stopped)
            await cancel(entry)
        dialog.close()
        dialog.delete()


def _sent_entry(msg: dict) -> Entry | None:
    """The pending roll a player's message is about. Only the player it was sent to may answer it."""
    for entries in (_battle_rolls, *(call.entries for call in calls)):
        for entry in entries:
            if entry.id == msg.get("id") and entry.via is not None and entry.via == msg.get("from") and entry.pending:
                return entry
    return None


def _on_ack(msg: dict) -> None:
    entry = _sent_entry(msg)
    if entry is not None:
        entry.status, entry.note = ROLLING, ""
        _changed()


def _on_result(msg: dict) -> None:
    entry = _sent_entry(msg)
    if entry is None:
        return
    if entry.request.is_possible(msg.get("value")):
        _finish(entry, msg["value"])
    else:
        _stop(entry, str(msg.get("error") or "sent something that isn't a result of this roll")[:200])


def _on_connections() -> None:
    for entry in list(_battle_rolls):
        if entry.pending and entry.via not in network.available_clients:
            _stop(entry, f"{entry.via} disconnected")
    gone = False
    for call in calls:
        for entry in call.entries:
            if entry.pending and entry.via is not None and entry.via not in network.available_clients:
                entry.status = STOPPED
                entry.note = f"{entry.via} disconnected" if network.connected else "you're disconnected"
                gone = True
    _changed()
    if gone:
        notify("A roll you called for won't be answered: see the roll panel.", "warning")


# ── The player's side ─────────────────────────────────────────────────────────────
# A DM's request for a roll from this app (core/roll_answers.py, which the phone shares), rolled on
# whichever page is open.
answers = RollAnswers(network, _prompt_here, notify)

network.handlers.update(roll_ack=_on_ack, roll_result=_on_result)
network.watchers.append(_on_connections)
__all__ = ["Call", "Entry", "call_roll", "calls", "cancel", "passes", "register_client", "roll_here"]
