"""
Core data models. Each class lives in its own module — core/actions.py, attack_forms.py, items.py,
soul_attachments.py and the character classes in core/characters/ — each with a constant pool of
ready-made entries (ACTION_POOL, ATTACK_FORM_POOL, ITEM_POOL, SOUL_ATTACHMENT_POOL, and
CHARACTER_TYPES for the character classes). This module imports them all, so `from core.models
import X` keeps working, and holds the dice/roulette helpers (`prompt_roll` and friends).
"""
import asyncio
import random

from nicegui import ui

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
    "animate_roulette", "prompt_roll", "roulette_values",
]

# characters.pkl records every object by the module path of its class. The classes now live in
# separate modules, but they keep presenting as core.models.X, so the pickle paths stay what they
# have always been: every old save keeps loading, and a save written now still loads in an older
# version of the app (a failed load would otherwise be followed by an autosave of an empty roster).
for _cls in (Action, AttackForm, OriginForm, Item, SoulAttachment, DemonCharacter, DemonAlly, DemonEnemy, CPUEnemy, CPUAlly):
    _cls.__module__ = __name__

# -- asynchronous tasks --

async def animate_roulette(label: ui.label, *all_choices, hold: float = 0.01, rand: bool = False) -> None:
    """
    Cycle through all_choices (in order, or randomly if rand) at `hold` seconds each,
    looping forever. Stop it with task.cancel() — asyncio.Task has no .throw(), so the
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


async def _prompt_single_roll(sides: int, bonus: int, names: str, *, title_suffix: str = "") -> int:
    """One roulette dialog, stopped either by manual entry or 'Roll for me'. See prompt_roll."""
    values = roulette_values(sides, bonus)
    bonus_str = f" {bonus:+d}" if bonus else ""

    done = asyncio.Event()
    result: dict = {}

    with ui.dialog() as dialog, ui.card().style(
        "background: #111111; border: 1px solid #333; min-width: 280px; padding: 24px;"
        "align-items: center; display: flex; flex-direction: column;"
    ):
        ui.label(f"Rolling d{sides}{bonus_str} — {names}{title_suffix}").style(
            "color: #888; font-size: 12px; text-align: center;"
        )
        roulette_label = ui.label(str(values[0])).classes("cinzel").style(
            "color: #cc2222; font-size: 40px; font-weight: 900; margin: 8px 0;"
        )
        task = asyncio.create_task(animate_roulette(roulette_label, *values, hold=0.03, rand=True))

        def _stop(value: int) -> None:
            task.cancel()
            roulette_label.text = str(value)
            result["value"] = value
            done.set()
            dialog.close()

        manual_input = ui.number(
            label="Rolled physically?  Input natural", min=min(values), max=max(values), step=1
        ).style("width: 160px;").props("dense outlined dark")

        with ui.row().style("gap: 8px; margin-top: 8px;"):
            ui.button(
                "Use that roll",
                on_click=lambda: _stop(int(manual_input.value)) if manual_input.value is not None else None,
            ).classes("dnd-btn").style("font-size: 12px; padding: 4px 12px;")
            ui.button(
                "Roll for me", on_click=lambda: _stop(random.choice(values))
            ).classes("dnd-btn-ghost").style("font-size: 12px; padding: 4px 12px; color: #666;")

    dialog.open()
    await done.wait()
    return result["value"]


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
    """
    if not characters:
        raise ValueError("prompt_roll requires at least one character")
    if advantage not in (-1, 0, 1):
        raise ValueError("advantage must be -1, 0, or 1")

    results = []
    for character in characters:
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


async def _animate_word(label: ui.label, base: str, *pool: str, base_wait_min=1.5, base_wait_max=5.0, random_wait_min=0.08, random_wait_max=0.18) -> None:
    """Randomly flicker a label between base and pool words."""
    if not pool:
        raise ValueError("pool must contain at least one word")
    while True:
        await asyncio.sleep(random.uniform(base_wait_min, base_wait_max))
        label.text = random.choice(pool)
        await asyncio.sleep(random.uniform(random_wait_min, random_wait_max))
        label.text = base