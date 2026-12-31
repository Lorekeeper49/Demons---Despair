"""
Opens the mobile app (a real Kivy window) on a throwaway save folder and plays through it the way a
person would: the roster, a character sheet (tabs, a DM-locked tab, the shapeshift search and picker), a
Demon's sheet (its type and Actions), a test battle on a map (initiative rolls in the roll popup, moving,
an Action, a whole-page screenshot, the CPU's turn), a CPU-vs-CPU Strategy battle played out to the end, importing characters (pasted
and from a file) and a table: its chat, and rolls the DM calls for. Prints "WALKTHROUGH OK" when everything worked.

Run by tests/test_mobile.py; or by hand, with somewhere to put screenshots of each step:
    py -3.11 tests/mobile_walkthrough.py <save folder> [screenshot folder]
"""
import asyncio
import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
USER = Path(sys.argv[1])
SHOTS = Path(sys.argv[2]) if len(sys.argv) > 2 else None
os.environ["DND_USER_DIR"] = str(USER)  # before anything in core is imported: saves go here
os.environ["KIVY_NO_ARGS"] = "1"
sys.path.insert(0, str(ROOT / "src"))

from kivy.config import Config  # noqa: E402

Config.set("graphics", "width", "412")
Config.set("graphics", "height", "860")

from core.models import AttackForm, CPUEnemy, DemonCharacter  # noqa: E402

hero = DemonCharacter(names={"English": "WalkHuman"}, species="Human", health=80, strength=14, technique=12,
                      support=10, speed=4, defense=0)
for action in ("Double Cut", "Field Dressing", "Firebomb"):
    hero.learn_action(action)
origin = DemonCharacter(names={"English": "WalkOrigin"}, species="Origin", health=80, strength=14, technique=12,
                        support=10, speed=4, defense=0)
from core.attack_forms import ORIGIN_FORM_POOL  # noqa: E402

# The flying traversal form, found by what it does: the form files get renamed.
flyer = next(f.name for f in ORIGIN_FORM_POOL.values() if getattr(f, "movement", None) == "fly")
origin.learn_form(flyer)
origin.set_traversal_form(flyer)
skin = DemonCharacter(names={"English": "WalkSkin"}, species="Skinwalker", health=80, strength=14, technique=12,
                      support=10, speed=4, defense=0)
skin.set_tab_locked("locker", True)
foe = CPUEnemy(names={"English": "WalkFoe"}, species="Human", health=120, strength=10, technique=5, support=5,
               speed=3, defense=0)
foe.known_forms = [AttackForm("Walk Fists", "a form of the walkthrough's own")]
from core.demons import DEMON_TYPES, demon_type_from_dict  # noqa: E402

# A demon type of the walkthrough's own, so it doesn't lean on the placeholder ones in demons/.
DEMON_TYPES["Walk Imp"] = demon_type_from_dict({
    "name": "Walk Imp", "light": {"name": "Walk Flick"}, "strong": {"name": "Walk Jab"},
    "actions": ["Hellfire Lash", {"name": "Walk Trick", "description": "d", "cost": 2, "available_elements": ["FIRE"]}],
})
imp = CPUEnemy(names={"English": "WalkDemon"}, species="Demon", health=60, strength=10, technique=5, support=5,
               speed=3, defense=0, attack_limit=2)

from kivy.core.window import Window  # noqa: E402
from kivy.uix.button import Button  # noqa: E402
from kivy.base import EventLoop  # noqa: E402
from kivy.input.motionevent import MotionEvent  # noqa: E402
from kivy.uix.textinput import TextInput  # noqa: E402

import mobile.screens.battle as battle_screen  # noqa: E402
from core.store import characters  # noqa: E402
from mobile.app import DemonsApp  # noqa: E402
from mobile.roll_popup import open_popups  # noqa: E402
import mobile.roll_popup  # noqa: E402

mobile.roll_popup.RESULT_HOLD_SECONDS = 0  # answered at once, so a quiet spell means no more rolls

battle_screen.enemy_step_delay = lambda: 0.05  # don't wait seconds after everything the CPU does

app = DemonsApp()
shot_count = [0]
failures: list[str] = []


def shot(name: str) -> None:
    if SHOTS is not None:
        shot_count[0] += 1
        Window.screenshot(name=str(SHOTS / f"{shot_count[0]:02d}_{name}.png"))


async def shot_whole(name: str) -> None:
    """The whole of the current screen's body, top to bottom (more than the window shows)."""
    if SHOTS is None:
        return
    await settle(0.3)
    shot_count[0] += 1
    app.screens.current_screen.body.export_to_png(str(SHOTS / f"{shot_count[0]:02d}_{name}_whole.png"))


def screen(name: str):
    return app.screens.get_screen(name)


def buttons(widget, text: str, *, exact: bool = False) -> list:
    return [w for w in widget.walk() if isinstance(w, Button)
            and (w.text == text if exact else w.text.startswith(text))]


def press(widget, text: str, *, exact: bool = False, last: bool = False) -> None:
    found = buttons(widget, text, exact=exact)
    if not found:
        raise AssertionError(f"no {text!r} button on the {app.screens.current} screen")
    found[-1 if last else 0].dispatch("on_release")


def saved(name: str):
    """The character as the app has it (it loads its own copies from the save)."""
    return next(c for c in characters if c.names["English"] == name)


async def settle(seconds: float = 0.3) -> None:
    await asyncio.sleep(seconds)


async def answer_rolls(quiet_for: int = 6) -> int:
    """Tap "Roll for me" on every roll popup until none has come up for a while."""
    answered, quiet = 0, 0
    while quiet < quiet_for:
        await settle(0.25)
        if open_popups:
            open_popups[0].roll_for_me()
            answered, quiet = answered + 1, 0
        else:
            quiet += 1
    return answered


async def sheet_steps() -> None:
    press(screen("title"), "Characters")
    await settle()
    shot("roster")
    press(screen("roster"), "WalkOrigin")
    await settle()
    sheet = screen("sheet")
    shot("sheet_overview")
    for tab in ("Stats", "Skills", "Actions"):
        press(sheet, tab)
        await settle()
        assert sheet.tab == tab.lower(), sheet.tab
        shot(f"sheet_{tab.lower()}")
    press(sheet, "None", exact=True)  # leave the traversal form
    await settle()
    assert saved("WalkOrigin").traversal_form is None
    app.back()
    await settle()

    press(screen("roster"), "WalkSkin")
    await settle()
    press(sheet, "Locker")
    await settle()
    assert sheet.tab != "locker", "the DM-locked tab opened"
    press(sheet, "Actions")
    await settle()
    search = next(w for w in sheet.walk() if isinstance(w, TextInput))
    search.text = "wol"
    await settle()
    shot("shapeshift_search")
    press(sheet, "Wolf (")
    await settle()
    assert "Wolf" in saved("WalkSkin").shapeshift_forms
    press(sheet, "Wolf", exact=True, last=True)  # the "current shape" chip (the first one removes it)
    await settle()
    assert saved("WalkSkin").shapeshift == "Wolf"
    press(sheet, "FIRE", exact=True)
    await settle()
    assert "FIRE" in saved("WalkSkin").known_elements
    app.back()
    await settle()

    press(screen("roster"), "WalkDemon")
    await settle()
    press(sheet, "Actions")
    await settle()
    shot("demon_sheet")
    assert buttons(sheet, "Tiensie", exact=True), "no demon type picker"
    press(sheet, "Walk Imp", exact=True)
    await settle()
    assert saved("WalkDemon").demon_type == "Walk Imp"
    assert [f.name for f in saved("WalkDemon").attack_forms] == ["Walk Flick", "Walk Jab"]
    assert [a.name for a in saved("WalkDemon").actions] == ["Hellfire Lash", "Walk Trick"]  # its type's
    assert not buttons(sheet, "Double Cut"), "a Demon was offered a Human's Action"
    assert not buttons(sheet, "Torment", exact=True), "a Demon was offered an Action to learn"
    shot("demon_type_picked")
    app.back()
    await settle()
    app.back()
    await settle()


class Finger(MotionEvent):
    """A touch, as a finger makes one (kivy.tests' UnitTestTouch, which needs pytest)."""

    def __init__(self, x, y):
        super().__init__("Finger", 99, {"x": x / (Window.width - 1.0), "y": y / (Window.height - 1.0)},
                         is_touch=True, type_id="touch")
        self.profile = ["pos"]

    def depack(self, args):
        self.sx, self.sy = args["x"], args["y"]
        super().depack(args)

    def touch_down(self):
        EventLoop.post_dispatch_input("begin", self)

    def touch_up(self):
        EventLoop.post_dispatch_input("end", self)


def board_touch(view, tile) -> Finger:
    """A touch on the middle of `tile` of the battle map."""
    board = view.board
    size = board.tile_size()
    return Finger(*board.to_window(board.x + (tile[1] + 0.5) * size, board.top - (tile[0] + 0.5) * size))


async def tap_board(view, tile) -> None:
    touch = board_touch(view, tile)
    touch.touch_down()
    await settle(0.05)
    touch.touch_up()
    await settle(0.4)  # the scroll view hands a quick tap on 0.2 s later


async def hold_board(view, tile) -> None:
    touch = board_touch(view, tile)
    touch.touch_down()
    await settle(battle_screen.LONG_PRESS + 0.5)
    touch.touch_up()
    await settle(0.3)


def info_open():
    from kivy.uix.modalview import ModalView
    return next((w for w in Window.children if isinstance(w, ModalView)), None)


def close_info() -> None:
    view = info_open()
    if view is not None:
        view.dismiss(animation=False)


async def map_battle_steps() -> None:
    press(screen("title"), "Test Battle")
    await settle()
    setup = screen("battle_setup")
    press(setup, "WalkHuman")
    await settle()
    press(setup, "WalkFoe", last=True)  # a test battle lists everyone on both sides: this is the enemies'
    await settle()
    shot("setup")
    press(setup, "Start Test Battle")
    await settle(0.5)
    shot("initiative_roll")
    assert await answer_rolls() >= 1, "no initiative roll came up for the person-played character"
    battle = app.battle
    assert battle is not None, "the battle didn't start"
    for _ in range(40):  # the CPU may go first
        if not battle.current_is_ai:
            break
        await answer_rolls(quiet_for=3)
    assert not battle.current_is_ai

    view = screen("battle")
    me = battle.current.character
    them = next(c.character for c in battle.combatants if c.character is not me)
    mine, theirs = battle._combatant_for(me), battle._combatant_for(them)
    ring = battle.reposition_routes(me)
    assert ring, "no movement ring on the map"
    assert not buttons(view, "Move", exact=True), "moving still needs a button"
    shot("turn_start")
    # Tap the map, as a finger does (down, held a moment, up), on the lit tile nearest the foe.
    start = mine.position
    closest = min(ring, key=lambda s: abs(s[0] - theirs.position[0]) + abs(s[1] - theirs.position[1]))
    await tap_board(view, closest)
    assert mine.position == closest and battle.move_start(me) == start, "the tap didn't reposition"
    spent = battle.movement_remaining(me)
    shot("repositioned")
    await tap_board(view, start)  # the dashed tile: back where the move started
    assert mine.position == start and battle.move_start(me) is None
    await tap_board(view, closest)

    press(view, "Attack", exact=True)  # the mode button opens the Attack panel
    await settle()
    assert view.pick["mode"] == "attack" and buttons(view, "Bare Hands"), "no Attack panel"
    await tap_board(view, theirs.position)  # tapping them picks them
    assert view.pick["targets"] == [them]
    assert buttons(view, "— pick a target —") == [] and any(
        isinstance(w, battle_screen.Tag) for w in view.body.walk()), "no target card with affinities"
    await shot_whole("attack_panel")
    await hold_board(view, theirs.position)  # a long press shows them
    assert info_open(), "a long press didn't show who's there"
    shot("long_press_info")
    close_info()

    press(view, "Action", exact=True)
    await settle()
    assert buttons(view, "Double Cut"), "no list of Actions"
    await shot_whole("action_list")
    press(view, "Firebomb")  # an area Action: aimed on the map
    await settle()
    press(view, "Aim on the map")
    await settle()
    assert view.pick["aiming"]
    await tap_board(view, theirs.position)
    assert view.pick["center"] == theirs.position and not view.pick["aiming"], "the tap didn't aim it"
    assert theirs.position in view.area_preview(battle), "no circle on the map"
    assert buttons(view, "Re-aim") and them in battle.area_targets(me, view.pick["action"], view.pick["center"])
    await shot_whole("area_aimed")
    press(view, "← Actions")
    await settle()
    press(view, "Double Cut")
    await settle()
    assert view.pick["action"].name == "Double Cut" and buttons(view, "← Actions"), "the Action didn't open"
    assert view.pick["targets"] == [them], "the target was lost on the way"
    await shot_whole("action_picked")
    health = them.health
    view.popups_shown.clear()
    press(view, "Use Action")
    await settle(0.2)  # its dice are up: the move counted as the Action began
    assert battle.move_start(me) is None and battle.movement_remaining(me) < spent, "the move wasn't counted"
    await answer_rolls()
    await settle(0.4)
    shot("after_action")
    assert any("Double Cut" in line for line in battle.log), battle.log[-5:]
    assert view.popups_shown, "nothing floated over the target"
    print(f"Double Cut: {health} -> {them.health} HP, pop-ups: {view.popups_shown}")
    await screenshot_steps(view)

    for _ in range(40):  # if the Action ended the turn, the CPU's plays itself: wait for it to come back
        if battle.current.character is me or battle.is_over():
            break
        await answer_rolls(quiet_for=3)
    if battle.current.character is me and not battle.is_over():
        before = len(battle.log)
        press(view, "End Turn")
        await settle()
        assert any(line.endswith("passes their turn.") for line in battle.log[before:]), battle.log[before:]
    for _ in range(40):
        if not battle.current_is_ai or battle.is_over():
            break
        await answer_rolls(quiet_for=3)
    shot("cpu_turn_done")
    assert not battle.current_is_ai or battle.is_over(), "the CPU loop didn't hand back"
    view.end_battle()
    await settle()
    assert app.battle is None and app.screens.current == "battle_setup"


async def screenshot_steps(view) -> None:
    """The top bar's Shot button saves the whole page, taller than the window, on a black background."""
    folder = USER / "screenshots"
    before = set(folder.glob("*.png")) if folder.exists() else set()
    assert view.body.height > Window.height, f"the battle page fits the window ({view.body.height}px)"
    press(view.top_bar, "Shot", exact=True)
    await settle()
    new = sorted(set(folder.glob("*.png")) - before)
    assert len(new) == 1, f"the Shot button saved {len(new)} pictures"
    from kivy.core.image import Image as CoreImage
    picture = CoreImage(str(new[0]))
    assert picture.height > Window.height, f"the screenshot is {picture.height}px tall, the window {Window.height}"
    corner = picture.texture.pixels[:4]  # the top-left pixel (or bottom-left): the page's padding, black
    assert corner[3] == 255 and max(corner[:3]) < 30, f"the screenshot's background isn't black: {list(corner)}"
    print(f"Screenshot: {picture.width}x{picture.height} ({new[0].name})")


async def cpu_battle_steps() -> None:
    setup = screen("battle_setup")
    press(setup, "Strategy")
    await settle()
    press(setup, "WalkFoe")
    await settle()
    press(setup, "WalkFoe", last=True)
    await settle()
    press(setup, "Start Test Battle")
    await settle(0.5)
    battle = app.battle
    for _ in range(600):
        if battle.is_over() or app.cpu_stalled:
            break
        await settle(0.2)
    shot("cpu_battle_over")
    assert battle.is_over(), f"CPU vs CPU didn't finish (stalled: {app.cpu_stalled}, round {battle.round})"
    press(screen("battle"), "End Battle")
    await settle()
    assert app.battle is None
    print(f"CPU vs CPU: {battle.winner()} won in {battle.round} rounds")


async def chat_steps() -> None:
    """Two people on other computers and this phone at one table (the server's own message routing)."""
    import json
    from urllib.parse import quote

    import websockets

    from core.network import NetworkClient, network
    from server.manager import ROUTED_TYPES, ConnectionManager

    manager = ConnectionManager()

    async def serve(ws) -> None:
        class Socket:
            send_json = staticmethod(lambda msg: ws.send(json.dumps(msg)))

        hello = json.loads(await ws.recv())
        refusal = await manager.register(hello["name"], Socket, dm=hello["role"] == "dm")
        if refusal:
            await ws.send(json.dumps({"type": "error", "content": refusal}))
            return
        try:
            async for raw in ws:  # (what src/server/main.py does with each message)
                msg = json.loads(raw)
                if msg.get("type") == "chat":
                    await manager.chat(hello["name"], msg)
                elif msg.get("type") in ROUTED_TYPES and msg.get("to"):
                    await manager.route(hello["name"], msg)
        finally:
            await manager.unregister(hello["name"])

    async with websockets.serve(serve, "127.0.0.1", 0) as server:
        url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        dm, sam = NetworkClient(), NetworkClient()
        assert await dm.connect(url, "Mara", dm=True) is None
        assert await sam.connect(url, "Sam") is None

        def has(client, text) -> bool:
            return any(m["content"] == text for m in client.messages)

        assert screen("title").chat_button.disabled, "a chat button without a table"
        press(screen("title"), "Tables")
        await settle()
        view = screen("tables")
        shot("table_join")
        app.back()
        await settle()
        before = app.screens.current
        app.open_link("demonsanddespair://join?nothing")
        await settle()
        assert app.screens.current == before != "tables", "a link to no table opened Tables"
        app.open_link(f"demonsanddespair://join?table={quote(url + '/ws', safe='')}")  # the QR code's
        await settle()
        assert app.screens.current == "tables" and not network.connected, "a link joined by itself"
        fields = [w for w in view.body.walk() if isinstance(w, TextInput)]
        assert fields[0].text == url + "/ws", fields[0].text
        fields[1].text = "Sam"
        press(view, "Connect")
        await settle()
        assert not network.connected and fields[1].text == "Sam", "a taken name got in"
        next(w for w in view.body.walk() if isinstance(w, TextInput) and w.text == "Sam").text = "Phone"
        press(view, "Connect")
        await settle(0.6)
        assert network.connected
        from core.i18n import options
        assert options["table_url"] == url + "/ws", "the table's address wasn't kept"
        for name in ("[x] Everyone", "[x] Mara (DM)", "[x] Sam"):
            assert buttons(view, name, exact=True), f"no {name} chip"

        assert app.audio.line == "The DM isn't playing any music.", app.audio.line
        press(view, "[x] Hear what the DM plays")
        await settle()
        assert not app.audio.on and buttons(view, "[  ] Hear what the DM plays")
        press(view, "[  ] Hear what the DM plays")
        await settle()
        assert app.audio.on

        # The character this player's using goes to the DM; the DM locks a tab, and hurts them.
        from core.table_party import DMTable
        table = DMTable(dm)
        press(view, "[  ] WalkHuman")
        await settle(0.6)
        assert [g.character.names["English"] for g in table.guests] == ["WalkHuman"] and table.party == []
        shot("table_characters")
        copy = table.guests[0].character
        press(view, "Sheet")  # (the first one's: WalkHuman)
        await settle()
        assert app.screens.current == "sheet" and screen("sheet").character is saved("WalkHuman")
        object.__setattr__(copy, "locked_tabs", ["skills"])
        object.__setattr__(copy, "health", 33)
        table.touch()  # (this app's save doesn't tell the other computer's)
        await settle(0.8)
        assert saved("WalkHuman").locked_tabs == ["skills"] and saved("WalkHuman").health == 33
        assert table.guests[0].token is None, "the DM never heard the change arrived"
        assert any("[locked]" in b.text for b in buttons(screen("sheet"), "")), "the open sheet didn't show the lock"
        app.back()
        await settle()

        async def say(text: str) -> None:
            view.box.text = text
            press(view, "Send")
            await settle()

        await say("hello all")
        assert has(dm, "hello all") and has(sam, "hello all") and view.box.text == ""
        press(view, "[x] Mara (DM)", exact=True)
        await settle()
        assert buttons(view, "[  ] Everyone", exact=True)
        await say("not the DM")
        assert has(sam, "not the DM") and not has(dm, "not the DM")
        press(view, "[x] Sam", exact=True)
        await settle()
        await say("to nobody")
        assert view.box.text == "to nobody" and not has(sam, "to nobody") and not has(dm, "to nobody")
        view.box.text = ""
        await sam.send_chat("a longer answer from Sam, long enough to need wrapping onto a second line here")
        dm.tick("Sam", False)
        await dm.send_chat("only for the phone")
        await settle()
        shown = [w.text for w in view.body.walk() if hasattr(w, "text")]
        assert "only for the phone" in shown and any(text.endswith("Mara to you") for text in shown), shown
        shot("table_chat")

        app.back()
        await settle()
        await sam.send_chat("while you're away")
        await settle()
        title = screen("title")
        assert title.chat_button.text == "Chat (1)" and not title.chat_button.disabled, title.chat_button.text
        shot("table_unread")
        press(title, "Chat")
        await settle()
        assert app.screens.current == "tables" and network.unread == 0 and view.chat_button.disabled
        await roll_call_steps(dm)
        await table_battle_steps(table)

        press(view, "Leave the table")
        await settle()
        assert not network.connected and buttons(view, "Connect", exact=True)
        app.back()
        await settle()
        await dm.disconnect()
        await sam.disconnect()
    print("Chat OK")


async def table_battle_steps(table) -> None:
    """The DM starts a battle on another computer: the phone goes to it, places its character, and plays."""
    import contextlib

    from core.battle import BattleType
    from core.battle_setup import new_battle, painted_grid
    from core.characters import unregistered
    from core.models import DemonEnemy
    from core.table_battle import DMBattle

    copy = table.guests[0].character
    table.add_to_party(copy)
    object.__setattr__(copy, "health", copy.max_health)
    with unregistered():
        orc = DemonEnemy(names={"English": "Table Orc"}, species="Human", health=200, strength=1, defense=0, speed=1,
                         technique=0, support=0, veins_shown=False)
    shared = DMBattle(table, stage=contextlib.nullcontext, redraw=lambda: None, report=lambda battle: None)
    before = app.screens.current
    battle = new_battle(BattleType.TACTICS, [copy], [orc], grid=painted_grid(5, 5, {}), placements={("enemies", orc): ((2, 2), "left")},
                        ally_zone={(r, c) for r in range(5) for c in range(2)})
    shared.show(battle)
    await settle(1.0)
    view = screen("table_battle")
    assert app.screens.current == "table_battle", "the DM's battle didn't open on the phone"
    shot("table_battle_placing")
    await tap_board(view, (4, 4))
    await settle(0.5)
    assert battle.unplaced == [copy], "placed outside the start zone"
    await tap_board(view, (2, 0))
    await settle(0.5)
    assert battle.position_of(copy) == (2, 0), (battle.position_of(copy), view.busy, view.battle.combatants)
    assert buttons(view, "Move WalkHuman"), [b.text for b in buttons(view, "")]

    starting = asyncio.ensure_future(battle.start())  # (the DM's dice too come up here, in the one process)
    await answer_rolls()
    await starting
    while battle.current.character is not copy:
        battle.next_turn()
    await settle(1.0)
    mine = view.battle.current.character
    assert view.battle.my_turn and buttons(view, "End Turn") and not buttons(view, "End Battle")
    app.back()
    await settle()
    assert app.screens.current == before
    press(screen(before), "Battle", exact=True)
    await settle()
    assert app.screens.current == "table_battle"
    await tap_board(view, (2, 1))
    await settle(0.5)
    assert battle.position_of(copy) == (2, 1) == view.battle.position_of(mine), battle.position_of(copy)
    await tap_board(view, (2, 2))
    await settle()
    hands = next(f for f in mine.attack_forms if f.name == "Bare Hands")
    view.pick["form"] = hands
    view.refresh()
    await settle()
    shot("table_battle_turn")
    await shot_whole("table_battle_turn_whole")
    left = copy.attacks_remaining
    press(view, "Attack", exact=True, last=True)
    await settle(0.5)
    await answer_rolls()  # (a hit's or the counter's, rolled in this process)
    await settle(0.8)
    assert copy.attacks_remaining < left or battle.current.character is orc, "the attack never reached the DM"
    if battle.current.character is copy:
        press(view, "End Turn")
        await settle(0.8)
    assert battle.current.character is orc and not buttons(view, "End Turn")
    assert view.battle.waiting_for == "The DM is playing Table Orc."
    shot("table_battle_watching")
    shared.end()
    await settle(0.8)
    assert app.joined.battle is None and app.screens.current == before, app.screens.current
    print("Table battle OK")


async def roll_call_steps(dm) -> None:
    """The DM (on another computer) calls for a roll from this phone: its popup comes up on whatever screen
    is showing, and the result goes back. Then one called off, whose popup has to go away unrolled."""
    from core.models import roulette_values
    from core.roll_call import build_request

    got = []
    dm.handlers.update(roll_ack=got.append, roll_result=got.append)
    request = build_request(saved("WalkHuman"), "WalkHuman", "skill:History")
    await dm.send({"type": "roll_request", "to": ["Phone"], "id": "r1", "request": request.to_message()})
    await settle(0.6)
    assert open_popups, "no roll popup for the DM's call"
    shot("roll_call")
    assert [m["type"] for m in got] == ["roll_ack"], got
    open_popups[0].roll_for_me()
    await settle(0.6)
    assert [m["type"] for m in got] == ["roll_ack", "roll_result"], got
    assert got[1]["id"] == "r1" and got[1]["value"] in roulette_values(20, request.bonus), got[1]
    assert not open_popups and app.roll_answers.waiting == 0

    await dm.send({"type": "roll_request", "to": ["Phone"], "id": "r2", "request": request.to_message()})
    await settle(0.6)
    popup = open_popups[0]
    await dm.send({"type": "roll_cancel", "to": ["Phone"], "id": "r2"})
    await settle(0.6)
    assert not open_popups and popup.parent is None, "a called-off roll's popup stayed up"
    assert [m["type"] for m in got] == ["roll_ack", "roll_result", "roll_ack"], got  # nothing went back for r2
    assert app.roll_answers.waiting == 0
    print("Roll calls OK")


async def import_steps() -> None:
    """Characters onto the phone: a pasted export, a bad paste, and a file picked in the file browser."""
    import json

    from core.characters import unregistered

    def export(name: str) -> dict:
        with unregistered():
            return DemonCharacter(names={"English": name}, species="Human", health=50, strength=9, defense=0,
                                  speed=4, technique=5, support=5).to_dict()

    press(screen("title"), "Characters")
    await settle()
    press(screen("roster"), "Import characters")
    await settle()
    view = screen("import")
    assert app.screens.current == "import"
    before = len(characters)

    view.paste_box.text = json.dumps(export("WalkPasted"))
    press(view, "Import what's pasted")
    await settle()
    assert saved("WalkPasted").strength == 9 and len(characters) == before + 1
    assert view.paste_box.text == "" and any(text == "Imported WalkPasted." for text, _ in view.results)
    shot("import_pasted")

    view.paste_box.text = '{"species": "Human", "nonsense": true}'
    press(view, "Import what's pasted")
    await settle()
    assert len(characters) == before + 1 and view.results and view.results[0][1] == "negative", view.results
    assert view.paste_box.text != "", "a paste that didn't import was thrown away"
    view.paste_box.text = ""

    folder = USER / "from_the_computer"
    folder.mkdir()
    (folder / "walk_file.json").write_text(json.dumps([export("WalkFile1"), export("WalkFile2")]), encoding="utf-8")
    press(view, "Choose a file")
    await settle()
    view.browser.path = str(folder)
    await settle()
    shot("import_file_list")
    view.browser.dispatch("on_submit", [str(folder / "walk_file.json")], None)
    await settle()
    assert saved("WalkFile1") and saved("WalkFile2") and len(characters) == before + 3
    assert not view.browsing
    app.back()
    await settle()
    roster = screen("roster")
    assert buttons(roster, "WalkFile2"), "an imported character isn't on the roster"
    app.back()
    await settle()
    print("Import OK")


async def walk_through() -> None:
    try:
        await settle(1.0)
        shot("title")
        await sheet_steps()
        await map_battle_steps()
        await cpu_battle_steps()
        await import_steps()
        await chat_steps()
    except BaseException:
        failures.append(traceback.format_exc())
    finally:
        app.stop()


app.bind(on_start=lambda *_: asyncio.ensure_future(walk_through()))
asyncio.run(app.async_run(async_lib="asyncio"))

if failures:
    print("WALKTHROUGH FAILED", *failures, sep="\n")
    sys.exit(1)
assert (USER / "saves" / "characters.pkl").exists(), "nothing was saved to the save folder"
print("WALKTHROUGH OK")
