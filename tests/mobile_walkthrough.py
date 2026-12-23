"""
Opens the mobile app (a real Kivy window) on a throwaway save folder and plays through it the way a
person would: the roster, a character sheet (tabs, a DM-locked tab, the shapeshift search and picker), a
Demon's sheet (its type and Actions), a test battle on a map (initiative rolls in the roll popup, moving,
an Action, the CPU's turn) and a CPU-vs-CPU Strategy battle played out to the end. Prints "WALKTHROUGH OK" when everything worked.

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
for action in ("Double Cut", "Field Dressing"):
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
from kivy.uix.textinput import TextInput  # noqa: E402

import mobile.screens.battle as battle_screen  # noqa: E402
from core.store import characters  # noqa: E402
from mobile.app import DemonsApp  # noqa: E402
from mobile.roll_popup import open_popups  # noqa: E402
import mobile.roll_popup  # noqa: E402

mobile.roll_popup.RESULT_HOLD_SECONDS = 0  # answered at once, so a quiet spell means no more rolls

battle_screen.CPU_STEP_DELAY = 0.05  # don't wait a second after everything the CPU does

app = DemonsApp()
shot_count = [0]
failures: list[str] = []


def shot(name: str) -> None:
    if SHOTS is not None:
        shot_count[0] += 1
        Window.screenshot(name=str(SHOTS / f"{shot_count[0]:02d}_{name}.png"))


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
    press(view, "Move")
    await settle()
    assert view.moving
    shot("moving")
    mine, theirs = battle._combatant_for(me), battle._combatant_for(them)
    reachable = {spot for spot, route in battle.routes(mine.position, me).items()
                 if route.cost <= battle.movement_remaining(me)}
    closest = min(reachable, key=lambda s: abs(s[0] - theirs.position[0]) + abs(s[1] - theirs.position[1]))
    view.move_to(closest)
    await settle()
    assert mine.position == closest and not view.moving
    health = them.health
    press(view, "Use Action")
    await answer_rolls()
    shot("after_action")
    assert any("Double Cut" in line for line in battle.log), battle.log[-5:]
    print(f"Double Cut: {health} -> {them.health} HP")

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


async def walk_through() -> None:
    try:
        await settle(1.0)
        shot("title")
        await sheet_steps()
        await map_battle_steps()
        await cpu_battle_steps()
    except BaseException:
        failures.append(traceback.format_exc())
    finally:
        app.stop()


app.bind(on_start=lambda *_: asyncio.ensure_future(walk_through()))
asyncio.run(app.async_run(async_lib="asyncio"))

if failures:
    print("WALKTHROUGH FAILED", *failures, sep="\n")
    sys.exit(1)
assert (USER / "characters.pkl").exists(), "nothing was saved to the save folder"
print("WALKTHROUGH OK")
