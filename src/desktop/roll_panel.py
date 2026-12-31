"""The DM Operator's "Call a Roll" panel: pick a check and who makes it, and each of them gets the roll
prompt, on this screen or on their own computer (see desktop/roll_calls.py). Results come in underneath,
with who passed if there's a DC; the DC never leaves this panel."""
from nicegui import ui

from core.i18n import options
from core.roll_call import CHECKS, DICE, PLAIN, passes
from core.store import characters
from desktop import roll_calls
from desktop.network import network
from desktop.table import table, watch

_HERE = ""  # the "where" pick for this screen (a player's connection name otherwise)
_ADVANTAGE = {0: "Normal", 1: "Advantage", -1: "Disadv."}
_FIELD = "background: #1e1e1e; color: white;"

# What's set up in the panel, kept while the DM is on another screen. Per character: who's ticked, their
# advantage, and where they roll (only if the DM picked it; otherwise it's guessed from the names).
_setup: dict = {"check": "skill:Perception", "dc": None, "extra": 0, "sides": 20, "picked": set(),
                "advantage": {}, "where": {}}


def _name(character) -> str:
    names = character.names
    return names.get(options.get("language", "English")) or next(iter(names.values()), "—")


def guess_player(character, players: list[str]) -> str:
    """The connected player who plays `character`, going by the name they connected with: the character's
    full name, or one of its names that no other player also goes by. "" if there's no telling."""
    names = {name.casefold() for name in character.names.values()}
    words = {word.strip("()\"'").casefold() for name in names for word in name.split()}
    exact = [player for player in players if player.strip().casefold() in names]
    partial = [player for player in players if player.strip().casefold() in words]
    found = exact or partial
    return found[0] if len(found) == 1 else _HERE


def _people() -> list:
    """Who can be called on: at the DM's table, everyone there (and the DM's enemies), otherwise the roster."""
    return table.everyone() if table.active else list(characters)


def _in_party(character) -> bool:
    return not character.dead and (table.in_party(character) if table.active else character.ally)


def _where(character) -> str:
    players = network.available_clients
    chosen = _setup["where"].get(character)
    if chosen is not None and (chosen == _HERE or chosen in players):
        return chosen
    if table.guest_of(character) is not None:
        return table.player_of(character) or _HERE
    return guess_player(character, players) if character.controller == "player" else _HERE


def _whole(value, default=0):
    return default if value is None else int(value)


def roll_panel() -> None:
    _setup["picked"] = {c for c in _setup["picked"] if c in _people()}  # (deleted since)

    async def call() -> None:
        targets = [(c, _name(c), _setup["advantage"].get(c, 0), _where(c) or None)
                   for c in _people() if c in _setup["picked"]]
        try:
            await roll_calls.call_roll(targets, _setup["check"], dc=_setup["dc"], extra=_setup["extra"],
                                       sides=_setup["sides"])
        except ValueError as exc:
            ui.notify(str(exc), type="warning")

    def pick(who) -> None:
        _setup["picked"] = {c for c in _people() if who(c)}
        people.refresh()

    with ui.row().classes("items-center").style("gap: 6px; width: 100%; flex-wrap: nowrap; flex-shrink: 0;"):
        ui.select(CHECKS, value=_setup["check"], with_input=True,
                  on_change=lambda e: (_setup.__setitem__("check", e.value or _setup["check"]),
                                       die.set_visibility(_setup["check"] == PLAIN))).props(
            "dense outlined dark options-dense").style(_FIELD + "flex: 1; min-width: 0;")
        die = ui.select({n: f"d{n}" for n in DICE}, value=_setup["sides"],
                        on_change=lambda e: _setup.__setitem__("sides", e.value)).props(
            "dense outlined dark options-dense").style(_FIELD + "width: 74px;")
        die.set_visibility(_setup["check"] == PLAIN)
    with ui.row().classes("items-center").style("gap: 6px; width: 100%; flex-wrap: nowrap; flex-shrink: 0;"):
        ui.number("DC", value=_setup["dc"], step=1, format="%d",
                  on_change=lambda e: _setup.__setitem__("dc", _whole(e.value, None))).props(
            "dense outlined dark").style(_FIELD + "width: 62px;").tooltip(
            "The number to reach (optional). Only you see it.")
        ui.number("Extra", value=_setup["extra"], step=1, format="%d",
                  on_change=lambda e: _setup.__setitem__("extra", _whole(e.value))).props(
            "dense outlined dark").style(_FIELD + "width: 62px;").tooltip("A bonus for this roll only")
        ui.button("Call roll", on_click=call).classes("dnd-btn").style(
            "font-size: 12px; padding: 4px 10px; flex: 1; white-space: nowrap;")

    with ui.element("div").style("flex: 1; min-height: 0; overflow-y: auto; width: 100%;"):
        @ui.refreshable
        def results() -> None:
            for call_ in roll_calls.calls:
                _call_card(call_)

        @ui.refreshable
        def people() -> None:
            with ui.row().classes("items-center").style("gap: 4px; margin-bottom: 2px;"):
                for label, who in (("Players", lambda c: c.controller == "player" and _in_party(c)),
                                   ("Party", _in_party), ("Nobody", lambda c: False)):
                    ui.button(label, on_click=lambda who=who: pick(who)).classes("dnd-btn-ghost").props("dense").style(
                        "font-size: 10px; padding: 0 6px;")
            for character in sorted(_people(), key=lambda c: (c.controller != "player", not c.ally)):
                _person_row(character)
            if not _people():
                ui.label("No characters yet.").style("color: #555; font-size: 12px; font-style: italic;")
            elif not network.connected:
                ui.label("Everyone rolls on this screen. To send rolls to players' own computers, connect in Tables.").style(
                    "color: #666; font-size: 10px; font-style: italic;")

        results()
        people()

    # Redrawn as answers come in and players come and go. The player list only when it changes, so it
    # doesn't close a menu the DM has open.
    def who() -> tuple:
        return network.connected, list(network.available_clients), [(id(c), _in_party(c)) for c in _people()]

    shown = {"players": who()}

    def redraw() -> None:
        if die.is_deleted:
            return
        results.refresh()
        players = who()
        if players != shown["players"]:
            shown["players"] = players
            people.refresh()

    roll_calls.on_change = redraw
    watch(table, die, redraw)


def _person_row(character) -> None:
    def tick(e) -> None:
        (_setup["picked"].add if e.value else _setup["picked"].discard)(character)

    with ui.row().classes("items-center").style("gap: 4px; width: 100%; flex-wrap: nowrap;"):
        ui.checkbox(_name(character), value=character in _setup["picked"], on_change=tick).props("dense size=xs").style(
            "color: white; font-size: 12px; line-height: 1.2; flex: 1; min-width: 0;")
        ui.select(_ADVANTAGE, value=_setup["advantage"].get(character, 0),
                  on_change=lambda e: _setup["advantage"].__setitem__(character, e.value)).props(
            "dense borderless dark options-dense").style("width: 84px; font-size: 11px; flex-shrink: 0;")
        if network.connected and not character.is_cpu:
            ui.select({_HERE: "This screen", **{p: p for p in network.available_clients}}, value=_where(character),
                      on_change=lambda e: _setup["where"].__setitem__(character, e.value)).props(
                "dense borderless dark options-dense").style("width: 92px; font-size: 11px; flex-shrink: 0;").tooltip(
                "Where they roll: on this screen, or on that player's own computer")


def _call_card(call: roll_calls.Call) -> None:
    with ui.element("div").classes("dnd-card-dark").style("padding: 6px 8px; margin-bottom: 6px;"):
        ui.label(call.what + (f" — DC {call.dc}" if call.dc is not None else "")).style(
            "color: #aaa; font-size: 11px; font-weight: bold;")
        for entry in call.ranked():
            _entry_row(call, entry)


def _entry_row(call: roll_calls.Call, entry: roll_calls.Entry) -> None:
    passed = passes(entry.request, entry.value, call.dc) if entry.value is not None else None
    color = {True: "#44cc44", False: "#ff5555", None: "white"}[passed]
    with ui.row().classes("items-center").style("gap: 6px; width: 100%; flex-wrap: nowrap;"):
        ui.label(entry.request.name).style(
            "color: #ddd; font-size: 12px; flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;")
        if entry.value is not None:
            mark = {True: " ✓", False: " ✗", None: ""}[passed]
            natural = {50: "Nat 20", -20: "Nat 1"}.get(entry.value) if entry.request.sides == 20 else None
            ui.label(f"{natural or entry.value}{mark}").style(
                f"color: {color}; font-size: 14px; font-weight: bold; flex-shrink: 0;").tooltip(
                entry.request.explain(entry.value))
            return
        ui.label({"waiting": "waiting…", "rolling": "rolling…"}.get(entry.status, "—")).style(
            "color: #888; font-size: 11px; font-style: italic;")
        if entry.via is not None:
            ui.button(icon="casino", on_click=lambda: roll_calls.roll_here(entry)).props(
                "flat round dense size=xs").tooltip("Roll it on this screen instead")
        elif not entry.pending:
            ui.button(icon="replay", on_click=lambda: roll_calls.roll_here(entry)).props(
                "flat round dense size=xs").tooltip("Ask again")
        if entry.pending:
            ui.button(icon="close", on_click=lambda: roll_calls.cancel(entry)).props(
                "flat round dense size=xs").tooltip("Call it off")
    if entry.value is None and entry.note:
        ui.label(entry.note).style("color: #d4a017; font-size: 10px;")
