"""
Shared by every test: puts src/ on the path and points the character autosave at a throwaway file
BEFORE anything can save, so running these can never touch the real characters.pkl.

Run everything from the project root with:   python -m unittest discover -s tests -t .
"""
import asyncio
import os
import random
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "src"))

_scratch = tempfile.TemporaryDirectory()
os.environ["DND_USER_DIR"] = _scratch.name  # before core is imported: no test sees the real saves/options

import core.store as store

store._SAVE_FILE = Path(_scratch.name) / "test_save.pkl"
import core.party as party  # the DM's party d20 bonus: never the real party.json either

party._PARTY_FILE = Path(_scratch.name) / "party.json"
party._state["d20_bonus"] = 0  # whatever the real file says, tests start from no bonus

# Autosave rewrites the whole roster on every change, which a test doing thousands of hits can't
# afford. Nothing here needs it, and the redirect above stays as the safety net.
import core.characters.demon_character as demon_character

demon_character.save_characters = lambda: None

import core.battle as battle_module
from core.battle import Battle, BattleType
from core.cpu.decide import Mind
from core.grid import Grid, SquareType
from core.models import AttackForm, CPUAlly, CPUEnemy, DemonCharacter, DemonEnemy

def slash(**overrides) -> AttackForm:
    """A plain 1-range, cost-1 form unless told otherwise."""
    return AttackForm(**{"name": "Slash", "description": "a plain hit", **overrides})


def make(cls=CPUEnemy, name="T", level=None, **overrides):
    """A character with round numbers: 60 health, 14 Strength, 10 AP, no Defense. It only has the weapons
    it's given, not the ones built into everyone and every Human: those would change every test's odds
    whenever their numbers do (tests/test_built_in_forms.py is about them)."""
    kw = dict(names={"English": name}, species="Human", health=60, strength=14, defense=0, speed=4,
              technique=10, support=10, known_forms=[slash()])
    if level is not None:
        kw["CPU_diff"] = level
    kw.update(overrides)
    character = cls(**kw)
    given = {f["name"] if isinstance(f, dict) else f.name for f in kw["known_forms"] or ()}
    object.__setattr__(character, "known_forms", [
        f for f in character.known_forms if f.name in given or not {"ALL", "Human"} & set(f.innate_for)])
    return character


def foe(name="Foe", **overrides):
    """An opponent of a CPUEnemy: a player character, so the CPU has to learn about it."""
    return make(DemonCharacter, name, **overrides)


class Dice:
    """Stands in for prompt_roll: everyone rolls these numbers, nobody gets a dialog."""

    def __init__(self, d20=15, d100=100):
        self.d20, self.d100 = d20, d100

    async def __call__(self, sides, bonus, *characters, advantage=0, **_):
        return [self.d20 if sides == 20 else self.d100 if sides == 100 else 1 for _ in characters]


def use_dice(test_case, d20=15, d100=100) -> Dice:
    """Fix the dice until the test ends."""
    dice = Dice(d20, d100)
    original = battle_module.prompt_roll
    battle_module.prompt_roll = dice
    test_case.addCleanup(setattr, battle_module, "prompt_roll", original)
    return dice


def strategy(allies, enemies, first=None) -> Battle:
    return _begun(Battle(BattleType.STRATEGY, allies, enemies), first or enemies[0])


def tactics(allies, enemies, positions: dict, *, rows=6, cols=6, first=None, terrain=None, facing=None) -> Battle:
    """`positions`: character -> (row, col). `terrain`: (row, col) -> SquareType."""
    grid = Grid(rows=rows, cols=cols, default=SquareType.DEFAULT)
    for (r, c), square in (terrain or {}).items():
        grid.set(r, c, square)
    battle = Battle(BattleType.TACTICS, allies, enemies, grid=grid)
    for character, position in positions.items():
        battle.place(character, position, facing=(facing or {}).get(character, "down"))
    return _begun(battle, first or enemies[0])


def _begun(battle: Battle, first) -> Battle:
    """Start a battle with `first` to act, skipping the initiative rolls."""
    order = [c for c in battle.combatants if c.character is first]
    order += [c for c in battle.combatants if c.character is not first]
    battle.turn_order = order
    battle.turn_index = 0
    battle.round = 1
    battle._started = True
    battle._begin_turn(battle.current)
    return battle


def choices(battle: Battle, actor, *, seeds: int = 25) -> list:
    """What `actor` would do first, once per seed. Each seed re-rolls its misjudgments too."""
    picked = []
    for seed in range(seeds):
        random.seed(seed)
        battle.knowledge.biases.clear()
        picked.append(Mind(battle, actor).ranked_options()[0])
    return picked


def choice(battle: Battle, actor, *, seeds: int = 40, at_least: float = 0.8):
    """What `actor` would normally do first, checked to be what it does at least this often: its
    scores have some noise in them, and from level 7 up so do its estimates of people."""
    picked = choices(battle, actor, seeds=seeds)
    tally = Counter(_describe(o) for o in picked)
    description, count = tally.most_common(1)[0]
    assert count >= at_least * seeds, tally
    return next(o for o in picked if _describe(o) == description)


def _describe(option) -> str:
    name = lambda c: c.names["English"]
    bits = [option.kind]
    if option.target is not None:
        bits.append(name(option.target))
    bits.extend(name(t) for t in option.targets)
    for thing in (option.form, option.action, option.item):
        if thing is not None:
            bits.append(thing.name)
    bits.extend(str(x) for x in (option.element, option.position) if x is not None)
    return " ".join(bits)


def run(coroutine):
    return asyncio.run(coroutine)
