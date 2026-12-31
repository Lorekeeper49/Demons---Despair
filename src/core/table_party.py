"""The characters at a table: which ones each player is using, shared with the DM, and who the DM has put in
the party. Shared by both apps; imports no UI.

- `Bringing` is a player's side. They tick which of their own characters they're using (kept in the options),
  and each is sent to the DM: on joining, when the DM arrives, and whenever it changes. What the DM then does
  to it (locks a tab, a hit in a battle) comes back as a change to it, and is saved here. The player's own
  app stays the one place the character is kept.
- `DMTable` is the DM's side: a working copy of every character brought (never in the DM's own roster or
  save), and the party, which is empty until the DM adds someone. A copy is an ordinary DemonCharacter, so
  the operator and Battle use it like any other; whatever changes on it goes to its player by itself.

Messages, always addressed to one person:
    sheets        {"characters": [{"uid", "token": str | None, "sheet": {...}}]}   everything a player brings
    sheet_change  {"token": str, "uid": str, "changes": {field: value}}            from the DM
`token` is how the two stay in step: each change carries a new one, and a player's sheet carries the last one
applied to that character. Sheets that don't have the DM's latest change yet are out
of date, and ignored: newer ones are on their way."""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass, field
from typing import Callable

import core.store as store
from core.i18n import options, save_options

_log = logging.getLogger(__name__)

FLUSH_SECONDS = 0.15      # changes this close together go in one message
MAX_BYTES = 1_500_000     # a player's sheets, as sent (the connection takes 4 MB)
MAX_BROUGHT = 12
_LOCKS = ("locked_tabs", "actions_locked")
# The player's own: a DM's change never touches these.
_PLAYERS_OWN = {"type", "names", "file_id", "species", "secondary_species", "background", "appearance",
                "image", "icon", "theme_song", "demon_type"}
_ATTRIBUTES = {"health": "max_health", "current_health": "health", "proficiency_bonus": "proficency_bonus"}


def sheet_of(character) -> dict:
    """Everything about a character that's kept, as it goes over the network: its export and its locks."""
    sheet = character.to_dict()
    for picture in ("image", "icon", "theme_song"):  # (a file on this computer means nothing on another)
        if not str(sheet.get(picture) or "").startswith(("http://", "https://")):
            sheet[picture] = None
    sheet["locked_tabs"], sheet["actions_locked"] = list(character.locked_tabs), character.actions_locked
    return json.loads(json.dumps(sheet))


def character_of(sheet: dict):
    """The character a sheet describes: checked like an import, and never in the roster. Raises if it's bad."""
    from core.characters import character_from_dict, unregistered
    from core.constants import CHARACTER_SHEET_TABS

    data = dict(sheet)
    tabs, actions_locked = data.pop("locked_tabs", []), data.pop("actions_locked", False)
    if not isinstance(tabs, list) or any(tab not in CHARACTER_SHEET_TABS for tab in tabs):
        raise ValueError("it has a lock on a tab that doesn't exist")
    with unregistered():
        character = character_from_dict(data)
    character.__dict__.update(locked_tabs=list(tabs), actions_locked=bool(actions_locked))
    return character


def _adopt(character, sheet: dict) -> bool:
    """Make `character` what `sheet` says, in place and without saving. Only what differs is replaced, so
    a battle in progress keeps the forms and Actions it's holding. Returns whether anything did."""
    now = sheet_of(character)
    different = [key for key in sheet if key != "type" and sheet[key] != now.get(key)]
    if different:
        source = character_of({**now, **sheet})
        for key in sorted(different, key=lambda key: key == "current_health"):
            attribute = _ATTRIBUTES.get(key, key)
            if attribute in source.__dict__:
                character.__dict__[attribute] = source.__dict__[attribute]
        character.__dict__["health"] = min(character.health, character.max_health)
    return bool(different)


class _Side:
    """What both sides share: sending whatever's changed, a moment after it changes."""

    def __init__(self, network) -> None:
        self.network = network
        self.watchers: list[Callable[[], None]] = []  # told when what's shown on a screen may have changed
        self._waiting: asyncio.TimerHandle | None = None
        self._sending: set[asyncio.Task] = set()
        network.watchers.append(self._on_connections)
        store.save_watchers.append(self.touch)

    def _changed(self) -> None:
        for watcher in list(self.watchers):
            try:
                watcher()
            except Exception:
                _log.exception("a table watcher failed")

    def touch(self) -> None:
        """Something may have changed: look shortly, and send it if so."""
        if self._waiting is not None or not self.network.connected:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # (a script's save, with nothing to send it)

        def look() -> None:
            self._waiting = None
            try:
                self._flush()
            except Exception:
                _log.exception("couldn't send a character")
        self._waiting = loop.call_later(FLUSH_SECONDS, look)

    def _send(self, msg: dict) -> None:
        task = asyncio.ensure_future(self.network.send(msg))
        self._sending.add(task)
        task.add_done_callback(self._sending.discard)

    def _flush(self) -> None:
        raise NotImplementedError

    def _on_connections(self) -> None:
        raise NotImplementedError


# ── A player's side ───────────────────────────────────────────────────────────────

class Bringing(_Side):
    def __init__(self, network, notify: Callable[[str, str], None]) -> None:
        super().__init__(network)
        self.notify = notify
        self._tokens: dict[str, str] = {}  # uid -> the DM's last change applied to it
        self._sent: tuple | None = None    # (the DM, what they were sent)
        network.handlers["sheet_change"] = self._on_change

    @staticmethod
    def candidates() -> list:
        """The characters a player could bring: their own, not the DM's allies and enemies."""
        return [c for c in store.characters if c.controller == "player"]

    def brought(self) -> list:
        """The ones they're using. Until they've picked, that's their only character, if they have one."""
        mine, picked = self.candidates(), options.get("table_characters")
        if picked is None:
            return mine if len(mine) == 1 else []
        return [c for c in mine if c.uid in picked][:MAX_BROUGHT]

    def is_brought(self, character) -> bool:
        return any(c is character for c in self.brought())

    def bring(self, character, on: bool) -> None:
        picked = [c.uid for c in self.brought() if c is not character]
        if on and len(picked) >= MAX_BROUGHT:
            raise ValueError(f"You can bring up to {MAX_BROUGHT} characters.")
        options["table_characters"] = picked + ([character.uid] if on else [])
        save_options()
        store.save_characters()  # (keeps the uids an older save's characters have only just been given)
        self._changed()

    def _on_connections(self) -> None:
        if self.network.dm is None or self._sent is not None and self._sent[0] != self.network.dm:
            self._sent = None  # whoever's the DM next hasn't seen anything
        self.touch()

    def _flush(self) -> None:
        dm = self.network.dm
        if not self.network.connected or self.network.is_dm or dm is None:
            return
        brought = self.brought()
        characters = [{"uid": c.uid, "token": self._tokens.get(c.uid), "sheet": sheet_of(c)} for c in brought]
        if self._sent == (dm, characters):
            return
        self._sent = (dm, characters)
        if len(json.dumps(characters)) > MAX_BYTES:
            self.notify("Your characters are too big to send to the DM. Untick some of them in Tables.", "negative")
            return
        self._send({"type": "sheets", "to": [dm], "characters": characters})

    def _on_change(self, msg: dict) -> None:
        """The DM changed one of the characters being used. Only the DM can, and only those."""
        if self.network.is_dm or msg.get("from") != self.network.dm:
            return
        character = next((c for c in self.brought() if c.uid == msg.get("uid")), None)
        if character is None:
            return
        self._tokens[character.uid] = str(msg.get("token"))
        locks = set(character.locked_tabs), character.actions_locked
        try:
            changes = {k: v for k, v in dict(msg.get("changes")).items() if k not in _PLAYERS_OWN}
            changed = _adopt(character, changes)
        except Exception as exc:  # (it's from the network: a bad one changes nothing, and the DM sees that)
            _log.warning("refused a change from the DM: %s", exc)
            changed = False
        if changed:
            store.save_characters()
            self._tell_locks(character, *locks)
            self._changed()
        self._sent = None  # answer even if nothing changed: the DM is waiting to hear it arrived
        self.touch()

    def _tell_locks(self, character, tabs: set, actions: bool) -> None:
        name = character.names.get("English") or next(iter(character.names.values()), "your character")
        now = set(character.locked_tabs)
        for which, what in ((now - tabs, "locked"), (tabs - now, "unlocked")):
            if which:
                self.notify(f"The DM {what} {name}'s {', '.join(sorted(which))} tab{'s' * (len(which) > 1)}.", "info")
        if character.actions_locked != actions:
            self.notify(f"The DM {'locked' if character.actions_locked else 'unlocked'} changes to {name}'s Actions.",
                        "info")


# ── The DM's side ─────────────────────────────────────────────────────────────────

@dataclass(eq=False)
class Guest:
    """A player's character, as the DM has it."""
    player: str
    uid: str
    character: object
    known: dict                 # its sheet as the player's app last had it
    online: bool = True
    token: str | None = None    # the last change sent that hasn't been answered
    sent: dict = field(default_factory=dict)  # and what it changed


class DMTable(_Side):
    def __init__(self, network) -> None:
        super().__init__(network)
        self.guests: list[Guest] = []
        self.party: list = []                       # who the DM has put in it: guests' characters and their own
        self.problems: dict[str, list[str]] = {}    # player -> why something they brought couldn't be used
        network.handlers["sheets"] = self._on_sheets

    @property
    def active(self) -> bool:
        """Whether this app is the DM of a table (also while the connection to it is lost)."""
        return self.network.at_table and self.network.is_dm

    def guest_of(self, character) -> Guest | None:
        return next((g for g in self.guests if g.character is character), None)

    def player_of(self, character) -> str | None:
        """The connected player whose character this is."""
        guest = self.guest_of(character)
        return guest.player if guest is not None and guest.online and self.network.connected else None

    def guests_by(self, player: str) -> list[Guest]:
        return [g for g in self.guests if g.player == player]

    def in_party(self, character) -> bool:
        return any(c is character for c in self.party)

    def add_to_party(self, character) -> None:
        if not character.ally:
            raise ValueError("Only party-side characters can join the party.")
        if not self.in_party(character):
            self.party.append(character)
            self._changed()

    def remove_from_party(self, character) -> None:
        self.party = [c for c in self.party if c is not character]
        self._forget_the_gone()
        self._changed()

    def party_members(self) -> list:
        """The party now, without any of the DM's own characters deleted since."""
        self.party = [c for c in self.party if self.guest_of(c) or any(c is own for own in store.characters)]
        return list(self.party)

    def everyone(self) -> list:
        """Everyone the DM can call on at a table: the party, the other characters there, and the enemies."""
        party = self.party_members()
        others = [g.character for g in self.guests if not self.in_party(g.character)]
        return party + others + [c for c in store.characters if not c.ally]

    def _forget_the_gone(self) -> None:
        """A player who left takes their characters along, except one in the party: it's kept for when
        they're back, with whatever happened to it meanwhile."""
        self.guests = [g for g in self.guests if g.online or self.in_party(g.character)]

    def _on_connections(self) -> None:
        here = set(self.network.available_clients) if self.network.connected else set()
        for guest in self.guests:
            guest.online = guest.online and guest.player in here
        self._forget_the_gone()
        self.problems = {player: why for player, why in self.problems.items() if player in here}
        self._changed()

    def _flush(self) -> None:
        if not self.network.connected or not self.network.is_dm:
            return
        for guest in self.guests:
            if not guest.online:
                continue
            now = sheet_of(guest.character)
            changes = {key: value for key, value in now.items() if value != guest.known.get(key) or key in guest.sent}
            changes = {key: value for key, value in changes.items() if key not in _PLAYERS_OWN}
            if changes != guest.sent:
                guest.sent, guest.token = changes, uuid.uuid4().hex
                self._send({"type": "sheet_change", "to": [guest.player], "uid": guest.uid, "token": guest.token,
                            "changes": changes})

    def _on_sheets(self, msg: dict) -> None:
        player, entries = msg.get("from"), msg.get("characters")
        if not self.network.is_dm or not isinstance(entries, list):
            return
        brought, problems = set(), []
        for entry in entries[:MAX_BROUGHT]:
            try:
                uid, sheet = str(entry["uid"]), dict(entry["sheet"])
                brought.add(uid)
                self._take(player, uid, entry.get("token"), sheet)
            except Exception as exc:  # (it's from the network: say what's wrong and go on with the rest)
                problems.append(str(exc) or type(exc).__name__)
        self.problems[player] = problems
        gone = [g.character for g in self.guests if g.player == player and g.uid not in brought]
        self.guests = [g for g in self.guests if g.player != player or g.uid in brought]
        self.party = [c for c in self.party if not any(c is left for left in gone)]
        self._changed()

    def _take(self, player: str, uid: str, token, sheet: dict) -> None:
        guest = next((g for g in self.guests if (g.player, g.uid) == (player, uid)), None)
        if guest is None:
            character = character_of(sheet)
            if character.controller != "player":
                raise ValueError("it isn't a player's character")
            self.guests.append(Guest(player, uid, character, sheet_of(character)))
            return
        if guest.online and guest.token is not None and token != guest.token:
            return  # from before our last change
        now = sheet_of(guest.character)
        # What's happened here that the player's app doesn't have: since the change it's answering, or since
        # it was last here (the answer to a change may have been lost with the connection).
        had = {**guest.known, **guest.sent} if guest.online else guest.known
        ours = {key: now[key] for key in now if key not in _PLAYERS_OWN
                and (now[key] != had.get(key) or not guest.online and key in guest.sent)}
        character = character_of(sheet)  # (checked before anything's touched)
        _adopt(guest.character, {**sheet_of(character), **ours})
        guest.known, guest.sent, guest.token, guest.online = sheet_of(character), {}, None, True
        if ours:
            self.touch()
