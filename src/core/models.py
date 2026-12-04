"""
Core data models. Each class lives in its own module — core/actions.py, attack_forms.py, items.py,
soul_attachments.py and the character classes in core/characters/ — each with a constant pool of
ready-made entries (ACTION_POOL, ATTACK_FORM_POOL, ITEM_POOL, SOUL_ATTACHMENT_POOL, and
CHARACTER_TYPES for the character classes). This module imports them all, so `from core.models
import X` keeps working, and holds the dice/roulette helpers (`prompt_roll` and friends).
"""
import asyncio
import random

from typing import Awaitable, Callable

from core.actions import ACTION_POOL, Action
from core.attack_forms import (
    ATTACK_FORM_POOL, ORIGIN_FORM_POOL, AttackForm, OriginForm, available_forms, filter_attack_forms,
    filter_origin_forms, form_from_dict, form_from_pool,
)
from core.characters import (
    CHARACTER_TYPES, CPUAlly, CPUEnemy, DemonAlly, DemonCharacter, DemonEnemy, battle_copy, character_from_dict,
)
from core.items import ITEM_POOL, Item
from core.soul_attachments import SOUL_ATTACHMENT_POOL, SoulAttachment

__all__ = [
    "ACTION_POOL", "ATTACK_FORM_POOL", "CHARACTER_TYPES", "ITEM_POOL", "ORIGIN_FORM_POOL", "SOUL_ATTACHMENT_POOL",
    "Action", "AttackForm", "CPUAlly", "CPUEnemy", "DemonAlly", "DemonCharacter", "DemonEnemy",
    "Item", "OriginForm", "SoulAttachment", "available_forms", "battle_copy", "character_from_dict", "filter_attack_forms",
    "filter_origin_forms", "form_from_dict", "form_from_pool",
    "animate_roulette", "prompt_roll", "roulette_values", "set_roll_prompt",
]

# characters.pkl records every object by the module path of its class. The classes now live in
# separate modules, but they keep presenting as core.models.X, so the pickle paths stay what they
# have always been: every old save keeps loading, and a save written now still loads in an older
# version of the app (a failed load would otherwise be followed by an autosave of an empty roster).
for _cls in (Action, AttackForm, OriginForm, Item, SoulAttachment, DemonCharacter, DemonAlly, DemonEnemy, CPUEnemy, CPUAlly):
    _cls.__module__ = __name__

# -- asynchronous tasks --

async def animate_roulette(label, *all_choices, hold: float = 0.01, rand: bool = False) -> None:
    """
    Cycle through all_choices (in order, or randomly if rand) at `hold` seconds each,
    looping forever (`label` is anything with a .text: a NiceGUI or a Kivy label). Stop it with task.cancel() — asyncio.Task has no .throw(), so the
    caller is responsible for setting label.text to the final value itself afterward
    (see prompt_roll for the pattern).
    """
    if not all_choices:
        raise ValueError("all_choices must contain at least one item")
    i = random.randint(0, len(all_choices) - 1) if rand else 0
    while True:
        label.text = str(all_choices[i % len(all_choices)])
        await asyncio.sleep(hold)
        i = random.randint(0, len(all_choices) - 1) if rand else i + 1


def roulette_values(sides: int, bonus: int) -> list[int]:
    """
    The list of possible results prompt_roll() cycles through — see BATTLE_RULES.md.
    d20 is special-cased: the first/last entries become the fixed crit-fail/crit values
    -20 and 50 instead of the usual 1+bonus/sides+bonus.
    """
    if sides < 1:
        raise ValueError("sides must be at least 1")
    values = [i + bonus for i in range(1, sides + 1)]
    if sides == 20:
        values[0] = -20
        values[-1] = 50
    return values


# How a roll for a person-controlled character is asked for: an async function
# (sides, bonus, names, title_suffix) -> one of roulette_values(sides, bonus). Each front end sets its
# own with set_roll_prompt — the desktop app a NiceGUI roulette dialog (desktop/roll_dialog.py), the
# mobile app a Kivy popup (mobile/roll_popup.py). With none set (tests, scripts) it just rolls.
RollPrompt = Callable[[int, int, str, str], Awaitable[int]]
_roll_prompt: RollPrompt | None = None


def set_roll_prompt(prompt: RollPrompt | None) -> None:
    global _roll_prompt
    _roll_prompt = prompt


async def _prompt_single_roll(sides: int, bonus: int, names: str, *, title_suffix: str = "") -> int:
    """One person's roll, through whichever roll prompt the front end set. See prompt_roll."""
    if _roll_prompt is None:
        return random.choice(roulette_values(sides, bonus))
    return await _roll_prompt(sides, bonus, names, title_suffix)


def _rng_roll(values: list[int], advantage: int) -> int:
    """Roll without a dialog — used for CPU-controlled characters, who have
    no human to sit through a physical-dice prompt. Same advantage/disadvantage rule as
    the interactive path: roll twice, keep the higher/lower."""
    if advantage == 0:
        return random.choice(values)
    a, b = random.choice(values), random.choice(values)
    return max(a, b) if advantage == 1 else min(a, b)


async def prompt_roll(sides: int, bonus: int, *characters: DemonCharacter, advantage: int = 0) -> list[int]:
    """
    Roll for each of the given characters and return one result per character, in the
    same order — see BATTLE_RULES.md. A character a person controls (a player's DemonCharacter,
    or a DM-controlled DemonAlly/DemonEnemy) gets an interactive roulette dialog (must be
    awaited from within a page that has a live client, since it opens a dialog on the current
    context); a CPU-controlled one (CPUEnemy/CPUAlly) skips the dialog entirely and rolls
    straight off the RNG instead — nobody's there to roll physical dice for it.

    Each interactive roll stops either when someone types in the natural number they
    rolled on a physical die, or via "Roll for me", which picks a random result from the
    roulette itself.

    `advantage`: 0 (default) rolls once per character. 1 rolls each character twice and
    keeps the higher result (advantage). -1 rolls each character twice and keeps the
    lower result (disadvantage). Any other value is invalid.

    A d20 also gets the party's d20 bonus for a party member (core.party — the DM's, on top of
    `bonus`), so every d20 anyone in the party rolls is d20 + `bonus` + that. The natural 1/20
    results stay -20/50 whatever the bonus.
    """
    from core.party import d20_bonus_for
    if not characters:
        raise ValueError("prompt_roll requires at least one character")
    if advantage not in (-1, 0, 1):
        raise ValueError("advantage must be -1, 0, or 1")

    results = []
    base_bonus = bonus
    for character in characters:
        bonus = base_bonus + (d20_bonus_for(character) if sides == 20 else 0)
        if character.is_cpu:
            results.append(_rng_roll(roulette_values(sides, bonus), advantage))
            continue

        name = character.names.get("English", next(iter(character.names.values()), "—"))
        if advantage == 0:
            results.append(await _prompt_single_roll(sides, bonus, name))
        else:
            label = "Advantage" if advantage == 1 else "Disadvantage"
            first = await _prompt_single_roll(sides, bonus, name, title_suffix=f" ({label}, roll 1 of 2)")
            second = await _prompt_single_roll(sides, bonus, name, title_suffix=f" ({label}, roll 2 of 2)")
            results.append(max(first, second) if advantage == 1 else min(first, second))
    return results


async def _animate_word(label, base: str, *pool: str, base_wait_min=1.5, base_wait_max=5.0, random_wait_min=0.08, random_wait_max=0.18) -> None:
    """Randomly flicker a label between base and pool words."""
    if not pool:
        raise ValueError("pool must contain at least one word")
    while True:
        await asyncio.sleep(random.uniform(base_wait_min, base_wait_max))
        label.text = random.choice(pool)
        await asyncio.sleep(random.uniform(random_wait_min, random_wait_max))
        label.text = base