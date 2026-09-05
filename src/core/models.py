import re
import random

from nicegui import ui, app, Client
from core.store import characters, save_characters
import asyncio


class AttackForm:
    """A known weapon/attack form — see BATTLE_RULES.md. range == 1 means melee."""

    def __init__(
        self,
        name: str,
        description: str,
        range: int = 1,
        bonus: int = 0,
        damage_multiplier: float = 1.0,
        heal_multiplier: float = 1.0,
        cost: int = 1,
    ):
        self.name = name
        self.description = description
        self.range = range
        self.bonus = bonus
        self.damage_multiplier = damage_multiplier
        self.heal_multiplier = heal_multiplier
        self.cost = cost  # attacks-for-the-turn a single use spends

    @property
    def is_melee(self) -> bool:
        return self.range == 1

    def __iter__(self):
        yield from vars(self).items()


class Action:
    """A special move — see BATTLE_RULES.md. Resolution lives on core.battle.Battle,
    since it needs turn/positioning context an Action instance doesn't have on its own."""

    def __init__(
        self,
        name: str,
        description: str = "",
        hits: int = 1,
        damage_multiplier: float = 1.0,
        heal_multiplier: float = 1.0,
        cost: int = 0,
        attacks: int = 1,
        targets: int = 1,
        range: int = 1,
        available_elements: list[str] = None,
        ailments: list[tuple] = None,
        self_move: tuple = None,    # (distance, direction) forced movement on the user
        target_move: tuple = None,  # (distance, direction) forced movement on each hit target
        desc: str = None,  # accepted as an alias for `description` (matches BATTLE_RULES.md's field name)
    ):
        self.name = name
        self.description = desc if desc is not None else description
        self.hits = hits
        self.damage_multiplier = damage_multiplier
        self.heal_multiplier = heal_multiplier
        self.cost = cost
        self.attacks = attacks
        self.targets = targets
        self.range = range
        self.available_elements = list(available_elements or [])
        # each entry: (ailment: str, chance: int, hits: list[int] | "ALL")
        self.ailments = [tuple(a) for a in (ailments or [])]
        # (distance: int, direction: "forward" | "back" | "left" | "right") — see BATTLE_RULES.md
        self.self_move = tuple(self_move) if self_move else None
        self.target_move = tuple(target_move) if target_move else None

    def __iter__(self):
        yield from vars(self).items()


class SoulAttachment:
    def __init__(
        self,
        name: str,
        description: str,
        can_be_on: list[str] = None,
        **stat_buffs,
    ):
        self.name = name
        self.description = description
        self.can_be_on = can_be_on or ["head", "chest", "arms", "legs", "feet", "hands"]
        self.stat_buffs = stat_buffs

    def __iter__(self):
        yield from vars(self).items()


class Item:
    """A consumable. See BATTLE_RULES.md — an item can cure ailments, inflict ailments,
    and/or buff or debuff a stat for a number of turns; any of these may be empty."""

    def __init__(
        self,
        name: str,
        description: str,
        value: int,
        cures: list[str] = None,
        inflicts: list[tuple] = None,          # [(ailment, turns), ...]
        stat_modifiers: list[tuple] = None,     # [(stat, amount, turns), ...]
    ):
        self.name = name
        self.description = description
        self.value = value
        self.cures = list(cures or [])
        self.inflicts = [tuple(i) for i in (inflicts or [])]
        self.stat_modifiers = [tuple(s) for s in (stat_modifiers or [])]

    def __iter__(self):
        yield from vars(self).items()


class DemonCharacter:
    def __init__(
        self,
        names: dict[str, str],
        species: str,
        background: str,
        appearance: str,
        *,
        health: int,
        strength: int,
        defense: int,
        dexterity: int,
        technique: int,
        support: int,
        constitution: int,
        intelligence: int,
        wisdom: int,
        charisma: int,
        proficencies: dict[str, float],
        proficiency_bonus: int,
        image: str = None,
        icon: str = None,
        theme_song=None,
        actions: list = None,
        initiative_bonus: int = 0,
        speed: float = 6.0,
        known_forms: list = None,
        known_elements: list = None,
        element_affinities: dict = None,
        health_exp: int = 0,
        strength_exp: int = 0,
        defense_exp: int = 0,
        dexterity_exp: int = 0,
        technique_exp: int = 0,
        support_exp: int = 0,
        constitution_exp: int = 0,
        intelligence_exp: int = 0,
        wisdom_exp: int = 0,
        charisma_exp: int = 0,
        locker: list = None,
        attachments: dict = None,
        credits: int = 0,
        file_id: str = None,
    ):
        # Use object.__setattr__ during __init__ to avoid triggering save on every assignment
        def _set(name, value):
            object.__setattr__(self, name, value)

        _set("names", names)
        _set("file_id", file_id or re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", names.get("English", "character").lower().replace(" ", "_")))
        _set("species", species)
        _set("background", background)
        _set("appearance", appearance)
        _set("max_health", health)
        _set("health", health)
        _set("health_exp", health_exp)
        _set("strength", strength)
        _set("strength_exp", strength_exp)
        _set("defense", defense)
        _set("defense_exp", defense_exp)
        _set("dexterity", dexterity)
        _set("dexterity_exp", dexterity_exp)
        _set("technique", technique)
        _set("technique_exp", technique_exp)
        _set("support", support)
        _set("support_exp", support_exp)
        _set("constitution", constitution)
        _set("constitution_exp", constitution_exp)
        _set("intelligence", intelligence)
        _set("intelligence_exp", intelligence_exp)
        _set("wisdom", wisdom)
        _set("wisdom_exp", wisdom_exp)
        _set("charisma", charisma)
        _set("charisma_exp", charisma_exp)
        _set("proficencies", proficencies or {})
        _set("proficency_bonus", proficiency_bonus)
        _set("image", image)
        _set("icon", icon)
        _set("theme_song", theme_song)
        _set("ally", True)
        _set("attack_limit", 1) # TODO: make this configurable and implement it into the battle system

        _set("initiative_bonus", initiative_bonus)
        _set("speed", speed)

        resolved_forms = list(known_forms or [])
        for i, f in enumerate(resolved_forms):
            if isinstance(f, dict):
                resolved_forms[i] = AttackForm(**f)
        _set("known_forms", resolved_forms)
        _set("known_elements", list(known_elements or []))
        _set("element_affinities", dict(element_affinities or {}))

        resolved_actions = list(actions or [])
        for i, a in enumerate(resolved_actions):
            if isinstance(a, dict):
                resolved_actions[i] = Action(**a)
        _set("actions", resolved_actions)
        _set("action_points", 0)
        _set("action_meter", 0.0)
        _set("evasion_class", dexterity)

        # Battle-transient state — reset by core.battle.Battle at the start of each battle,
        # never persisted (see __iter__). Kept on the character (like action_points/
        # action_meter/ally already are) rather than on Battle's own Combatant wrapper so
        # every existing convention for "how battle state lives on a character" stays in
        # one place.
        _set("attacks_remaining", 0)
        _set("guarding", False)
        _set("ailments", [])          # [(name, turns_remaining), ...]
        _set("stat_modifiers", [])    # [(stat, amount, turns_remaining), ...]
        _set("discovered_elements", set())  # elements this character has been hit with, this battle
        _set("taunted_by", None)      # DemonCharacter this one is forced to target, while TAUNTED

        resolved_locker = list(locker or [])
        for i, item in enumerate(resolved_locker):
            if isinstance(item, dict):
                resolved_locker[i] = Item(**item)
        _set("locker", resolved_locker)

        resolved_attachments = dict(attachments or {})
        for k, v in resolved_attachments.items():
            if isinstance(v, dict):
                resolved_attachments[k] = SoulAttachment(**v)
        _set("attachments", resolved_attachments)
        _set("credits", credits)
        _set("locked_tabs", [])

        characters.append(self)
        save_characters()

    def __setattr__(self, name, value):
        object.__setattr__(self, name, value)
        save_characters()

    def __setstate__(self, state: dict) -> None:
        """
        Pickle restores an instance's __dict__ directly, bypassing __init__ entirely —
        so a character saved before a new field existed comes back from
        characters.pkl without it. Back-fill anything missing with the same defaults
        __init__ uses, so old saves keep working after the model gains new fields.
        """
        object.__setattr__(self, "__dict__", state)
        defaults = {
            "initiative_bonus": 0, "speed": 6.0, "attack_limit": 1,
            "CPU_diff": 1, "veins_shown": True,
            "known_forms": [], "known_elements": [], "element_affinities": {},
            "attacks_remaining": 0, "guarding": False,
            "ailments": [], "stat_modifiers": [], "discovered_elements": set(),
            "taunted_by": None,
        }
        for key, default in defaults.items():
            self.__dict__.setdefault(key, default)

    def __iter__(self):
        r = vars(self).copy()
        for key in (
            "action_meter", "action_points", "ally", "evasion_class",
            "attacks_remaining", "guarding", "ailments", "stat_modifiers", "discovered_elements",
            "taunted_by",
        ):
            r.pop(key, None)
        r["actions"] = [dict(a) if hasattr(a, "__iter__") else a for a in r["actions"]]
        r["known_forms"] = [dict(f) if hasattr(f, "__iter__") else f for f in r["known_forms"]]
        r["locker"] = [dict(i) if hasattr(i, "__iter__") else i for i in r["locker"]]
        r["attachments"] = {k: dict(v) if hasattr(v, "__iter__") else v for k, v in r["attachments"].items()}
        yield from r.items()

    def increase_stat(self, stat: str, amount):
        current = getattr(self, stat)
        exp = getattr(self, f"{stat}_exp") + amount
        if exp > current:
            self.__setattr__(stat, current + 1)
            exp = abs(exp - (current + 1))
        self.__setattr__(f"{stat}_exp", exp)

    def has_ailment(self, name: str) -> bool:
        return any(a[0] == name for a in self.ailments)

    def battle_stat(self, stat: str):
        """The stat's raw value plus any active stat_modifiers from items — what
        BATTLE_RULES.md calls e.g. "battle_strength" as opposed to the stat itself."""
        value = getattr(self, stat)
        for mod_stat, amount, _turns in self.stat_modifiers:
            if mod_stat == stat:
                value += amount
        return value

    def attach_attachment(self, attachment: SoulAttachment, slot: str):
        self.attachments[slot] = attachment
        for stat, bonus in attachment.stat_buffs.items():
            setattr(self, stat, getattr(self, stat) + bonus)

    def detach_attachment(self, slot: str):
        attachment = self.attachments.pop(slot)
        for stat, bonus in attachment.stat_buffs.items():
            setattr(self, stat, getattr(self, stat) - bonus)

    def get_stat_bonus(self, stat: str) -> int:
        return (getattr(self, stat) - 10) // 2

    def get_skill_bonus(self, skill: str, stat: str) -> int:
        return self.get_stat_bonus(stat) + self.proficency_bonus * self.proficencies.get(skill, 0)

class DemonEnemy(DemonCharacter):
    """A CPU-controlled combatant — core.battle.Battle.take_ai_turn() plays its turns
    for it instead of prompting a human, and core.models.prompt_roll() rolls its dice
    straight off the RNG instead of opening a dialog. CPU_diff is a small positive
    integer, roughly 1 (near-random) to 5+ (targets weaknesses, finishes off low-health
    targets, guards when hurt) — see BATTLE_RULES.md's "AI (CPU-controlled enemies)"
    section for exactly what it changes. veins_shown says whether this enemy should have
    a visible health bar during battle (defaults True) — purely cosmetic, doesn't affect
    the engine at all."""

    def __init__(self, *args, CPU_diff: int = None, veins_shown: bool = True, **kwargs) -> None:
        if not CPU_diff:
            raise ValueError("CPU_diff must be specified")
        super().__init__(*args, **kwargs)
        self.CPU_diff = CPU_diff  # normal assignment -- saves it (super().__init__ already saved without it)
        self.veins_shown = veins_shown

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
    """Roll without a dialog — used for DemonEnemy (CPU-controlled) characters, who have
    no human to sit through a physical-dice prompt. Same advantage/disadvantage rule as
    the interactive path: roll twice, keep the higher/lower."""
    if advantage == 0:
        return random.choice(values)
    a, b = random.choice(values), random.choice(values)
    return max(a, b) if advantage == 1 else min(a, b)


async def prompt_roll(sides: int, bonus: int, *characters: DemonCharacter, advantage: int = 0) -> list[int]:
    """
    Roll for each of the given characters and return one result per character, in the
    same order — see BATTLE_RULES.md. A human-controlled character gets an interactive
    roulette dialog (must be awaited from within a page that has a live client, since it
    opens a dialog on the current context); a DemonEnemy (CPU-controlled) skips the
    dialog entirely and rolls straight off the RNG instead — nobody's there to roll
    physical dice for it.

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
        if isinstance(character, DemonEnemy):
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