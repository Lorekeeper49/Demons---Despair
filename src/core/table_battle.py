"""The DM's battle on the players' own apps: they watch it there, and play their own characters' turns.
Shared by both apps; imports no UI.

The battle itself only exists in the DM's app. `DMBattle` (theirs) sends every player what's happening as it
changes, and does what they ask, checked by Battle like anything else. `PlayerBattle` (a player's) keeps a
`TableBattle`: a copy to look at, which works out the same things a Battle does (where someone can move, who
an Action would catch), so both battle screens draw it as they are. Doing something to it asks the DM's app
instead: its attack(), guard()... send it, and return what came of it. (All of them are awaited, also those that
aren't in Battle: the screens use core.battle_setup.settled.)

Players see what the shared screen would show them: of anyone who isn't theirs, no stats, and only the affinities
found out; of an enemy whose health bar is hidden (veins_shown), no health. Dice go to them as in any battle at a
table (core.models.set_remote_roll).

Messages, always addressed to one person ("id" is the battle's):
    battle       {"id", "full": bool, "state": {...}, "sheets": {number: {...}}}  from the DM; only changed sheets
    battle_here  {"id"}   from a player's app: it has the battle (without one, the DM plays its characters)
    battle_ask   {"id"}   from a player's app: send all of it again
    battle_do    {"id", "call", "turn", "do": str, "args": {...}}   from a player
    battle_done  {"id", "call", "outcome": {...}}                  the answer
    battle_end   {"id"}   from the DM"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import asdict
from typing import Callable

import core.store as store
from core.actions import action_from_dict, action_to_dict
from core.attack_forms import form_from_dict
from core.battle import (
    ActionOutcome, Battle, BattleType, Combatant, ControlOutcome, HitResult, MultiHitOutcome,
)
from core.battle_setup import affinities, display_name, places_themselves
from core.cpu.knowledge import BattleKnowledge
from core.grid import Grid
from core.table_party import _adopt, character_of, sheet_of

_log = logging.getLogger(__name__)

TICK = 0.2            # how often the DM's app looks for something to send
LATE_SECONDS = 8      # how long a player's app gets to open the battle before the DM is told it hasn't
LOG_LINES = 30
SHOWN_EVENTS = 30
_KIT_STATS = ("strength", "defense", "speed", "technique", "support", "attack_limit", "dexterity", "charisma",
              "known_elements")
# What a combatant's own turn needs to be played; an enemy's stays with the DM.
_TURN_STATE = ("action_points", "action_meter", "attacks_remaining", "stat_modifiers")
_OUTCOMES = {kind.__name__: kind for kind in (ActionOutcome, ControlOutcome, HitResult, MultiHitOutcome)}


# ── What goes over the network ────────────────────────────────────────────────────

def _hidden(battle: Battle, character) -> bool:
    return not character.ally and not getattr(character, "veins_shown", True) and battle.controller_of(character) is None


def battle_state(battle: Battle, owners: list, playing: str | None, report: tuple | None) -> dict:
    """Everything about the battle but what its characters are (character_payload). `owners`: each
    combatant's player, `playing`: whose turn it is, among them; None is the DM."""
    number = {id(c.character): n for n, c in enumerate(battle.combatants)}
    people = []
    for combatant in battle.combatants:
        c, hidden = combatant.character, _hidden(battle, combatant.character)
        shown = c.ally or battle.controller_of(c) is not None
        people.append({
            "health": [min(1, c.health), 1] if hidden else [c.health, c.max_health], "hidden": hidden,
            "guarding": c.guarding, "ailments": [list(a) for a in c.ailments],
            "discovered": sorted(c.discovered_elements), "active_element": c.active_element if c.ally else None,
            "affinity_form": c.affinity_form if c.ally else None,
            "taunted_by": number.get(id(c.taunted_by)), "controlled_by": number.get(id(c.controlled_by)),
            "size": list(battle.size_of(c)), "turn": {key: getattr(c, key) for key in _TURN_STATE} if shown else None,
            "position": combatant.position, "facing": combatant.facing, "altitude": combatant.altitude,
            "movement_used": combatant.movement_used, "move_anchor": combatant.move_anchor,
            "sprinting": combatant.sprinting, "used_item_this_turn": combatant.used_item_this_turn,
            "switched_form_this_turn": combatant.switched_form_this_turn, "standing": combatant.standing,
            "death_gauge": combatant.death_gauge,
        })
    return {
        "type": battle.battle_type.name, "started": battle.started, "starting": battle.starting,
        "grid": [[int(square) for square in row] for row in battle.grid] if battle.grid else None,
        "zone": sorted(battle.ally_zone) if battle.ally_zone else None,
        "order": [number[id(c.character)] for c in battle.turn_order], "index": battle.turn_index,
        "round": battle.round, "turns_taken": battle.turns_taken, "log": battle.log[-LOG_LINES:],
        "events": [[n, number[id(e["who"])], e["kind"], e["amount"], e["label"]]
                   for n, e in battle.happened[-SHOWN_EVENTS:]],
        "owners": owners, "playing": playing, "report": report, "people": people,
    }


def character_payload(battle: Battle, character, *, whole: bool, sheet: Callable[[object], dict]) -> dict:
    """What a player's app gets to know of a character: its sheet if it's theirs to play, otherwise what
    anyone can see."""
    demon = character.current_demon_type is not None
    if whole and not demon:
        return {"sheet": {key: value for key, value in sheet(character).items() if key != "current_health"}}
    seen = {
        "kind": type(character).__name__, "names": character.names,
        "affinities": {e: a for e, a in affinities(battle, character) if a != "?"},
        "shapeshift": character.shapeshift, "control_cost": character.control_cost,
        "puppet_difficulty": character.puppet_difficulty,
    }
    if whole:  # (a taken-over demon: its attacks are in its type's file, which may differ on another computer)
        seen["kit"] = {"forms": [dict(f) for f in character.attack_forms],
                       "actions": [action_to_dict(a) for a in character.actions],
                       "stats": {key: getattr(character, key) for key in _KIT_STATS}}
    return seen


def _character(payload: dict):
    """The character a payload describes, to show and to work things out with. Never in the roster."""
    from core.characters import CHARACTER_TYPES, unregistered

    if "sheet" in payload:
        return character_of(payload["sheet"])
    with unregistered():
        character = CHARACTER_TYPES[payload["kind"]](
            names=dict(payload["names"]), species="Combatant", health=1, strength=0, defense=0, speed=0, technique=0,
            support=0, element_affinities=payload["affinities"], control_cost=payload["control_cost"],
            puppet_difficulty=payload["puppet_difficulty"])
    character.__dict__["shapeshift"] = payload["shapeshift"]
    kit = payload.get("kit")
    if kit:
        character.__dict__.update({key: kit["stats"][key] for key in _KIT_STATS},
                                  known_forms=[form_from_dict(f) for f in kit["forms"]],
                                  actions=[action_from_dict(a) for a in kit["actions"]])
    return character


def _pack(outcome, number: Callable[[object], int]) -> dict:
    if isinstance(outcome, MultiHitOutcome):
        fields = {"success": outcome.success, "reason": outcome.reason,
                  "results": [[number(c), [asdict(hit) for hit in hits]] for c, hits in outcome.results.items()]}
    else:
        fields = asdict(outcome)
    return {"kind": type(outcome).__name__, **fields}


def _hit(fields: dict | None) -> HitResult | None:
    return HitResult(**{**fields, "counter": _hit(fields.get("counter"))}) if fields else None


def _unpack(data: dict, people: list):
    fields = dict(data)
    kind = _OUTCOMES[fields.pop("kind")]
    if kind is HitResult:
        return _hit(fields)
    if kind is MultiHitOutcome:
        fields["results"] = {people[n]: [_hit(h) for h in hits] for n, hits in fields["results"]}
    return kind(**fields)


def _ref(items: list, item) -> list:
    """Which of someone's forms, Actions or items: its place and its name."""
    return [next((n for n, other in enumerate(items) if other is item), -1), item.name]


def _find(items: list, ref):
    place, name = ref
    if type(place) is int and 0 <= place < len(items) and items[place].name == name:
        return items[place]
    found = next((item for item in items if item.name == name), None)
    if found is None:
        raise ValueError(f"there's no {name} any more")
    return found


# ── The DM's side ─────────────────────────────────────────────────────────────────

class DMBattle:
    """`table`: the DM's core.table_party.DMTable. `stage()`: something to do a player's move `with`, so that
    dice can be asked for here (None: nowhere to, just now). `redraw()`: the battle screen, if it's showing.
    `report(battle)`: what a CPU just did, (who, lines), if that's what's on show."""

    def __init__(self, table, *, stage: Callable, redraw: Callable[[], None], report: Callable) -> None:
        self.table, self.network = table, table.network
        self.stage, self.redraw, self.report = stage, redraw, report
        self.battle: Battle | None = None
        self.id = ""
        self.here: set[str] = set()                # the players whose app has the battle open
        self.busy = False                          # a player's move is being played out (it may wait on dice)
        self._sent: dict[str, tuple] = {}          # player -> (state, sheets) they have, as JSON
        self._since: dict[str, float] = {}         # player -> when it was first sent to them
        self._taken: int | None = None             # the turn the DM took over from its player
        self._drawn: tuple = (None, None)          # who's playing, as the DM's screen last showed it
        self._sheets: dict[int, dict] = {}
        self._ticking: asyncio.Task | None = None
        self._tasks: set[asyncio.Task] = set()
        self.network.handlers.update(battle_here=self._on_here, battle_ask=self._on_ask, battle_do=self._on_do)
        self.network.watchers.append(self._on_connections)
        store.save_watchers.append(self._sheets.clear)
        table.watchers.append(self._sheets.clear)

    # ── For the DM's battle screen ──

    def show(self, battle: Battle) -> None:
        """Everyone at the table sees `battle` from now on (also those who join later)."""
        self.battle, self.id, self.busy, self._taken = battle, uuid.uuid4().hex, False, None
        self._drawn = (None, None)
        self._forget()
        if self._ticking is None or self._ticking.done():
            self._ticking = asyncio.ensure_future(self._tick())

    def end(self) -> None:
        if self.battle is None:
            return
        for player in self._players():
            self._send({"type": "battle_end", "to": [player], "id": self.id})
        self.battle = None
        self._forget()
        if self._ticking is not None:
            self._ticking.cancel()
            self._ticking = None

    def played_by(self, battle: Battle) -> str | None:
        """The player who's playing the turn in progress on their own app."""
        self._drawn = self._status() if battle is self.battle else (None, None)
        return self._drawn[0]

    def late(self, battle: Battle) -> str | None:
        """The player whose turn it is, if their app hasn't opened the battle: the DM plays it here."""
        return self._status()[1] if battle is self.battle else None

    def take_over(self) -> bool:
        """The DM plays this turn here after all. False while a move of the player's is being played out."""
        if self.battle is None or self.busy:
            return False
        self._taken = self.battle.turns_taken
        self.redraw()
        return True

    def placed_by(self, character) -> str | None:
        """The player placing this character at the start, on their own app."""
        player = self.table.player_of(character)
        return player if self.battle is not None and player in self.here else None

    # ── Who's playing ──

    def _players(self) -> list[str]:
        return list(self.network.available_clients) if self.network.connected and self.network.is_dm else []

    def _owner(self) -> str | None:
        """The player whose turn it is."""
        battle = self.battle
        if battle is None or not battle.started or battle.is_over():
            return None
        current = battle.current.character
        return self.table.player_of(battle.controller_of(current) or current)

    def _status(self) -> tuple:
        """(who's playing this turn on their app, whose app should be but hasn't opened the battle)"""
        owner = self._owner()
        if owner is None or self._taken == self.battle.turns_taken:
            return None, None
        if owner in self.here:
            return owner, None
        since = self._since.get(owner)
        return None, owner if since is not None and time.monotonic() - since > LATE_SECONDS else None

    # ── Sending it ──

    def _forget(self, player: str | None = None) -> None:
        """Send it all again: to `player`, or everyone."""
        for each in [player] if player is not None else [*self._sent, *self.here]:
            self._sent.pop(each, None)
            self._since.pop(each, None)
            self.here.discard(each)

    def _send(self, msg: dict) -> None:
        task = asyncio.ensure_future(self.network.send(msg))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _tick(self) -> None:
        while self.battle is not None:
            try:
                self.flush()
                if self._status() != self._drawn and self.battle.started:
                    self._drawn = self._status()
                    self.redraw()
            except Exception:
                _log.exception("couldn't share the battle")
            await asyncio.sleep(TICK)

    def _sheet(self, character) -> dict:
        if id(character) not in self._sheets:
            self._sheets[id(character)] = sheet_of(character)
        return self._sheets[id(character)]

    def flush(self) -> None:
        """Send everyone what's changed since they were last sent something."""
        players, battle = self._players(), self.battle
        if battle is None or not players:
            return
        owners = [self.table.player_of(c.character) for c in battle.combatants]
        owner = self._owner()
        state = json.dumps(battle_state(battle, owners, self._status()[0], self.report(battle)))
        current = battle.current.character if battle.started else None
        for player in players:
            had = self._sent.get(player)
            sheets = {str(n): json.dumps(character_payload(
                battle, c.character, sheet=self._sheet,
                whole=owners[n] == player or c.character is current and owner == player))
                for n, c in enumerate(battle.combatants)}
            if had == (state, sheets):
                continue
            new = {n: json.loads(sheet) for n, sheet in sheets.items() if had is None or had[1].get(n) != sheet}
            self._sent[player] = (state, sheets)
            self._since.setdefault(player, time.monotonic())
            self._send({"type": "battle", "to": [player], "id": self.id, "full": had is None,
                        "state": json.loads(state), "sheets": new})

    def _on_connections(self) -> None:
        here = set(self._players())
        for player in {*self._sent, *self.here} - here:
            self._forget(player)

    def _on_here(self, msg: dict) -> None:
        if self.battle is not None and msg.get("id") == self.id and msg.get("from") in self._players():
            self.here.add(msg["from"])
            if not self.battle.started:
                self.redraw()  # (_tick does it once it's started)

    def _on_ask(self, msg: dict) -> None:
        player = msg.get("from")
        if self.battle is None or msg.get("id") != self.id:
            self._send({"type": "battle_end", "to": [player], "id": msg.get("id")})
        if self.battle is not None:
            self._forget(player)
            self.flush()

    # ── What players do ──

    def _on_do(self, msg: dict) -> None:
        task = asyncio.ensure_future(self._answer(msg))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _answer(self, msg: dict) -> None:
        battle = self.battle
        try:
            outcome = await self._perform(msg.get("from"), msg)
        except Exception as exc:  # (it's from the network, or a page went away: say so and go on)
            _log.warning("couldn't do what %s asked: %r", msg.get("from"), exc)
            outcome = ActionOutcome(False, str(exc) if isinstance(exc, ValueError) else "something went wrong")
        people = [c.character for c in battle.combatants] if battle is not None else []
        if self.battle is battle:
            self.flush()  # before the answer, so their screen draws what came of it
        self._send({"type": "battle_done", "to": [msg.get("from")], "id": msg.get("id"), "call": msg.get("call"),
                    "outcome": _pack(outcome, lambda c: next(n for n, p in enumerate(people) if p is c))})

    async def _perform(self, player: str, msg: dict):
        battle, do, args = self.battle, msg.get("do"), dict(msg.get("args") or {})
        if battle is None or msg.get("id") != self.id:
            return ActionOutcome(False, "the battle's over")
        if do in ("place", "unplace"):
            return self._place(player, do, args)
        if self._owner() != player or msg.get("turn") != battle.turns_taken:
            return ActionOutcome(False, "not_your_turn")
        if self._taken == battle.turns_taken:
            return ActionOutcome(False, "the DM is playing this turn")
        if self.busy:
            return ActionOutcome(False, "the last thing you did isn't finished")
        stage = self.stage()
        if stage is None:
            return ActionOutcome(False, "the DM's app isn't open")
        self.busy = True
        try:
            with stage:
                return await self._do(battle, do, args)
        finally:
            self.busy = False
            self.redraw()

    def _someone(self, number):
        if type(number) is not int or not 0 <= number < len(self.battle.combatants):
            raise ValueError("there's nobody like that")
        return self.battle.combatants[number].character

    def _tile(self, tile) -> tuple[int, int]:
        row, col = tile
        grid = self.battle.grid
        if grid is None or type(row) is not int or type(col) is not int or not (
                0 <= row < grid.rows and 0 <= col < grid.cols):
            raise ValueError("that isn't on the map")
        return row, col

    def _place(self, player: str, do: str, args: dict) -> ActionOutcome:
        battle, character = self.battle, self._someone(args.get("who"))
        if self.table.player_of(character) != player or not places_themselves(character):
            return ActionOutcome(False, "not your character")
        if battle.ally_zone is None or battle.started or battle.starting:
            return ActionOutcome(False, "the battle has started")
        if do == "unplace":
            battle.unplace(character)
        else:
            tile, facing = self._tile(args.get("position")), args.get("facing")
            if facing not in ("up", "down", "left", "right"):
                raise ValueError("that isn't a way to face")
            refusal = battle.placement_refusal(character, tile, facing=facing)
            if refusal:
                return ActionOutcome(False, refusal)
            battle.place(character, tile, facing=facing)
        self.redraw()
        return ActionOutcome(True)

    async def _do(self, battle: Battle, do: str, args: dict):
        user = battle.current.character
        if do == "attack":
            return await battle.attack(user, self._someone(args["target"]), _find(user.attack_forms, args["form"]),
                                       element=args.get("element"))
        if do == "action":
            targets = [self._someone(n) for n in dict.fromkeys(args["targets"])]
            center = self._tile(args["center"]) if args.get("center") is not None else None
            return await battle.use_action(user, targets, _find(user.actions, args["action"]),
                                           elements=args.get("elements"), center=center)
        if do == "control":
            return await battle.take_control(user, self._someone(args["target"]))
        if do == "item":
            return battle.use_item(user, self._someone(args["target"]), _find(user.locker, args["item"]))
        if do == "guard":
            return battle.guard(user)
        if do == "pass":
            return battle.pass_turn(user)
        if do == "move":
            return battle.reposition(user, self._tile(args["position"]))
        if do == "sprint":
            return battle.sprint(user)
        if do == "fly":
            if type(args["altitude"]) is not int:
                raise ValueError("that isn't a height")
            return battle.change_altitude(user, args["altitude"])
        if do in ("traversal", "shapeshift"):
            name = args.get("name")
            if name is not None and not isinstance(name, str):
                raise ValueError("that isn't a form")
            return (battle.switch_traversal_form if do == "traversal" else battle.switch_shapeshift)(user, name)
        raise ValueError("the DM's app doesn't know how to do that: it may be an older version")


# ── A player's side ───────────────────────────────────────────────────────────────

class TableBattle(Battle):
    """The DM's battle, as a player's app has it. Look at it like any Battle; what's done to it is asked of
    the DM's app, so every one of those methods is awaited."""

    players_view = True

    def __init__(self, link: "PlayerBattle", battle_id: str) -> None:  # (not Battle's: nothing here is reset)
        self.link, self.id = link, battle_id
        self.combatants: list[Combatant] = []
        self.turn_order: list[Combatant] = []
        self.events: list[dict] = []
        self.happened: list = []
        self.knowledge = BattleKnowledge()
        self.fallen_leave = False
        self.owners: list[str | None] = []
        self.playing: str | None = None
        self.report: tuple | None = None
        self._payloads: dict[int, dict] = {}
        self._sizes: dict[int, tuple] = {}
        self._hidden: set[int] = set()
        self._seen: int | None = None  # the last event shown

    # ── Keeping up with the DM's ──

    def apply(self, state: dict, sheets: dict) -> None:
        people = state["people"]
        self._payloads.update({int(n): payload for n, payload in sheets.items()})
        if len(self._payloads) != len(people):
            raise LookupError("some of the characters are missing")
        if not self.combatants:
            self.combatants = [Combatant(_character(self._payloads[n])) for n in range(len(people))]
        else:
            for n in map(int, sheets):
                self._update(self.combatants[n].character, self._payloads[n])
        everyone = [c.character for c in self.combatants]
        self.battle_type = BattleType[state["type"]]
        self.grid = Grid(cells=state["grid"]) if state["grid"] else None
        self.ally_zone = frozenset(map(tuple, state["zone"])) if state["zone"] else None
        self._started, self.starting = state["started"], state["starting"]
        self.turn_order = [self.combatants[n] for n in state["order"]]
        self.turn_index, self.round, self.turns_taken = state["index"], state["round"], state["turns_taken"]
        self.log = list(state["log"])
        self.owners, self.playing = state["owners"], state["playing"]
        self.report = tuple(state["report"]) if state["report"] else None
        self._hidden = {id(c) for c, person in zip(everyone, people) if person["hidden"]}
        self._sizes = {id(c): tuple(person["size"]) for c, person in zip(everyone, people)}
        for combatant, person in zip(self.combatants, people):
            health, most = person["health"]
            turn = person["turn"] or dict(action_points=0, action_meter=0.0, attacks_remaining=0, stat_modifiers=[])
            combatant.character.__dict__.update(
                turn, health=health, max_health=most, guarding=person["guarding"],
                stat_modifiers=[tuple(m) for m in turn["stat_modifiers"]],
                ailments=[tuple(a) for a in person["ailments"]], discovered_elements=set(person["discovered"]),
                active_element=person["active_element"], affinity_form=person["affinity_form"],
                taunted_by=None if person["taunted_by"] is None else everyone[person["taunted_by"]],
                controlled_by=None if person["controlled_by"] is None else everyone[person["controlled_by"]])
            anchor = person["move_anchor"]
            combatant.position = tuple(person["position"]) if person["position"] is not None else None
            combatant.move_anchor = (tuple(anchor[0]), anchor[1]) if anchor else None
            for key in ("facing", "altitude", "movement_used", "sprinting", "used_item_this_turn",
                        "switched_form_this_turn", "standing", "death_gauge"):
                setattr(combatant, key, person[key])
        for n, who, kind, amount, label in state["events"]:
            if self._seen is not None and n > self._seen:
                self.events.append({"who": everyone[who], "kind": kind, "amount": amount, "label": label})
        self._seen = max([self._seen or 0, *(event[0] for event in state["events"])])
        del self.events[:-self.MAX_EVENTS]

    @staticmethod
    def _update(character, payload: dict) -> None:
        """In place: a screen may be holding the character, and its forms and Actions."""
        if "sheet" in payload and character.species != "Combatant":
            _adopt(character, payload["sheet"])
        else:
            new = _character(payload)
            character.__dict__.clear()
            character.__dict__.update(new.__dict__)

    # ── What the screens ask ──

    def size_of(self, character) -> tuple:
        return self._sizes[id(character)]

    def health_hidden(self, character) -> bool:
        return id(character) in self._hidden

    def is_mine(self, character) -> bool:
        return self.owners[self._number(character)] == self.link.network.name

    @property
    def my_turn(self) -> bool:
        """Whether this app's player is playing the turn in progress."""
        return self._started and not self.is_over() and self.link.online and self.playing == self.link.network.name

    @property
    def waiting_for(self) -> str:
        """What's going on while it isn't their turn."""
        if not self.link.online:
            return "Not connected to the DM. The battle goes on when you both are."
        if not self._started:
            return "Rolling for initiative…" if self.starting else "The DM starts the battle once everyone's placed."
        if self.is_over():
            return "The DM ends the battle."
        current = self.current.character
        name = display_name(current)
        if self.playing is not None:
            return f"{self.playing} is playing {name}."
        return f"{name} is acting…" if self.current_is_ai else f"The DM is playing {name}."

    # ── What a player does ──

    def _number(self, character) -> int:
        return next(n for n, c in enumerate(self.combatants) if c.character is character)

    async def _ask(self, do: str, kind=ActionOutcome, **args):
        return await self.link.ask(self, do, kind, args)

    async def attack(self, user, target, form, *, element=None) -> HitResult:
        return await self._ask("attack", HitResult, target=self._number(target), form=_ref(user.attack_forms, form),
                               element=element)

    async def use_action(self, user, targets, action, *, element=None, elements=None, center=None) -> MultiHitOutcome:
        return await self._ask("action", MultiHitOutcome, targets=[self._number(t) for t in targets],
                               action=_ref(user.actions, action), center=center,
                               elements=self.action_elements(action, element, elements))

    async def take_control(self, user, target) -> ControlOutcome:
        return await self._ask("control", ControlOutcome, target=self._number(target))

    async def use_item(self, user, target, item) -> ActionOutcome:
        return await self._ask("item", target=self._number(target), item=_ref(user.locker, item))

    async def guard(self, character) -> ActionOutcome:
        return await self._ask("guard")

    async def pass_turn(self, character) -> ActionOutcome:
        return await self._ask("pass")

    async def reposition(self, character, position) -> ActionOutcome:
        return await self._ask("move", position=position)

    async def sprint(self, character) -> ActionOutcome:
        return await self._ask("sprint")

    async def change_altitude(self, character, altitude) -> ActionOutcome:
        return await self._ask("fly", altitude=altitude)

    async def switch_traversal_form(self, user, name) -> ActionOutcome:
        return await self._ask("traversal", name=name)

    async def switch_shapeshift(self, user, name) -> ActionOutcome:
        return await self._ask("shapeshift", name=name)

    async def place(self, character, position, *, facing="down") -> ActionOutcome:
        return await self._ask("place", who=self._number(character), position=position, facing=facing)

    async def unplace(self, character) -> ActionOutcome:
        return await self._ask("unplace", who=self._number(character))

    def _only_the_dm(self, *_args, **_kw):
        raise RuntimeError("only the DM's app does that")

    start = next_turn = move = take_ai_turn = aftermath = _only_the_dm


class PlayerBattle:
    """`opened()`: the DM started a battle: show it. `closed(text)`: it's over (text: what to say, or None).
    `notify(text, kind)`: tell the player something. `watchers` are told whenever the battle changes."""

    def __init__(self, network, *, opened: Callable[[], None], closed: Callable[[str | None], None],
                 notify: Callable[[str, str], None]) -> None:
        self.network, self.opened, self.closed, self.notify = network, opened, closed, notify
        self.battle: TableBattle | None = None
        self.watchers: list[Callable[[], None]] = []
        self._pending: tuple | None = None  # (its call id, its future): what's been asked of the DM's app
        self._was_online = False
        self._told: int | None = None       # the turn they were last told is theirs
        network.handlers.update(battle=self._on_battle, battle_done=self._on_done, battle_end=self._on_end)
        network.watchers.append(self._on_connections)

    @property
    def online(self) -> bool:
        """Whether the DM's app can be reached."""
        return self.network.connected and self.network.dm is not None

    def _changed(self) -> None:
        for watcher in list(self.watchers):
            try:
                watcher()
            except Exception:
                _log.exception("a battle watcher failed")

    def _from_dm(self, msg: dict) -> bool:
        return not self.network.is_dm and msg.get("from") == self.network.dm

    def _send(self, kind: str, battle_id) -> None:
        asyncio.ensure_future(self.network.send({"type": kind, "to": [self.network.dm], "id": battle_id}))

    def _on_battle(self, msg: dict) -> None:
        if not self._from_dm(msg):
            return
        battle, new = self.battle, self.battle is None or self.battle.id != msg.get("id")
        if new and not msg.get("full"):
            self._send("battle_ask", msg.get("id"))
            return
        if new:
            battle = TableBattle(self, msg.get("id"))
        try:
            battle.apply(msg["state"], msg["sheets"])
        except Exception:
            _log.exception("couldn't show the DM's battle")
            if new:  # (without battle_here, the DM plays this player's characters)
                self.notify("Couldn't open the DM's battle: your app may be an older version than theirs.", "negative")
            return
        self.battle = battle
        if msg.get("full"):
            self._send("battle_here", battle.id)
        if new:
            self._stop_waiting("the battle's over")
            self._told = None
            self.opened()
        if battle.my_turn and self._told != battle.turns_taken:
            self._told = battle.turns_taken
            self.notify(f"It's {display_name(battle.current.character)}'s turn!", "positive")
        self._changed()

    def _on_end(self, msg: dict) -> None:
        if self._from_dm(msg) and self.battle is not None and msg.get("id") == self.battle.id:
            self._close("The DM ended the battle.")

    def _close(self, text: str | None) -> None:
        self.battle = None
        self._stop_waiting("the battle's over")
        self.closed(text)
        self._changed()

    def _on_connections(self) -> None:
        if self.battle is None:
            self._was_online = self.online
            return
        if not self.network.at_table or self.network.is_dm:
            self._close(None)  # they left
        elif self.online != self._was_online:
            if self.online:
                self._send("battle_ask", self.battle.id)  # what happened meanwhile
            else:
                self._stop_waiting("the connection to the DM was lost")
            self._was_online = self.online
            self._changed()

    # ── Asking the DM's app ──

    async def ask(self, battle: TableBattle, do: str, kind, args: dict):
        if self._pending is not None:
            return kind(False, "the last thing you did isn't finished")
        if battle is not self.battle or not self.online:
            return kind(False, "not connected to the DM")
        call = uuid.uuid4().hex
        self._pending = pending = (call, asyncio.get_running_loop().create_future())
        try:
            error = await self.network.send({"type": "battle_do", "to": [self.network.dm], "id": battle.id, "call": call,
                                             "turn": battle.turns_taken, "do": do, "args": args})
            if error:
                return kind(False, error)
            answer = await pending[1]
        finally:
            if self._pending is pending:
                self._pending = None
        if isinstance(answer, str):
            return kind(False, answer)
        outcome = _unpack(answer, [c.character for c in battle.combatants])
        return outcome if isinstance(outcome, kind) else kind(False, outcome.reason)

    def _on_done(self, msg: dict) -> None:
        if self._from_dm(msg) and self._pending is not None and self._pending[0] == msg.get("call"):
            if not self._pending[1].done():
                self._pending[1].set_result(msg.get("outcome"))

    def _stop_waiting(self, why: str) -> None:
        if self._pending is not None and not self._pending[1].done():
            self._pending[1].set_result(why)
