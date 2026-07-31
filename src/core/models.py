import re
import random

from nicegui import ui, app, Client
from core.store import characters, save_characters
import asyncio


class Action:
    def __init__(
        self,
        name: str,
        description: str,
        multiplier: float = 0,
        modifier: int = 0,
        cost: int = 0,
        range: int = 1,
        aoe: int = 0,
    ):
        self.name = name
        self.description = description
        self.multiplier = multiplier
        self.modifier = modifier
        self.cost = cost
        self.range = range
        self.aoe = aoe

    def __iter__(self):
        yield from vars(self).items()

    def execute(self, user: "DemonCharacter", target: "DemonCharacter", hit_number: int = -1, damage: int = -1):
        if hit_number == -1:
            hit_number = random.randint(1, 20)
        critical = hit_number == 20
        hit_number += self.modifier
        if hit_number >= target.evasion_class or critical:
            if damage == -1:
                damage = random.randint(1, 100)
            if damage < 50:
                damage += 50
            if critical:
                damage *= 2
            percent = damage / 100.0
            if target.ally:
                total_damage = -(user.support * percent * self.multiplier)
                target.increase_stat("health", -total_damage)
                user.increase_stat("support", -total_damage)
            else:
                total_damage = user.strength * percent * self.multiplier
                user.increase_stat("strength", total_damage)
            target.health -= total_damage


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
    def __init__(self, name: str, description: str, value: int):
        self.name = name
        self.description = description
        self.value = value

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

        resolved_actions = list(actions or [])
        for i, a in enumerate(resolved_actions):
            if isinstance(a, dict):
                resolved_actions[i] = Action(**a)
        _set("actions", resolved_actions)
        _set("action_points", 0)
        _set("action_meter", 0.0)
        _set("evasion_class", dexterity)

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

    def __iter__(self):
        r = vars(self).copy()
        for key in ("action_meter", "action_points", "ally", "evasion_class"):
            r.pop(key, None)
        r["actions"] = [dict(a) if hasattr(a, "__iter__") else a for a in r["actions"]]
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

    def execute_action(self, target: "DemonCharacter", action):
        if isinstance(action, int):
            action = self.actions[action]
        self.action_points -= action.cost
        action.execute(self, target)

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

# -- asynchronous tasks --

class StopTaskWithValue(Exception):
    def __init__(self, value):
        self.value = value
        super().__init__(f"Stopped with value: {value}")

async def animate_roulette(label: ui.label, *all_choices, hold: float = 0.01, rand: bool = False) -> None:
    """Cycle through all_choices in order at `hold` seconds each, looping forever."""
    if not all_choices:
        raise ValueError("all_choices must contain at least one item")
    try:
        i = random.randint(0, len(all_choices) - 1) if rand else 0
        while True:
            label.text = str(all_choices[i % len(all_choices)])
            await asyncio.sleep(hold)
            if rand:
                i = random.randint(0, len(all_choices) - 1)
            else:
                i += 1
    except StopTaskWithValue as e:
        try:
            label.text = all_choices[e.value]
        except (IndexError, TypeError):
            label.text = str(e.value)


async def _animate_word(label: ui.label, base: str, *pool: str, base_wait_min=1.5, base_wait_max=5.0, random_wait_min=0.08, random_wait_max=0.18) -> None:
    """Randomly flicker a label between base and pool words."""
    if not pool:
        raise ValueError("pool must contain at least one word")
    while True:
        await asyncio.sleep(random.uniform(base_wait_min, base_wait_max))
        label.text = random.choice(pool)
        await asyncio.sleep(random.uniform(random_wait_min, random_wait_max))
        label.text = base