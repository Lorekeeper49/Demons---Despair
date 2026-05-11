import flet as ft
from custom_widgets import *
import random
import json
import pickle

characters: list[DemonCharacter] = []

def CharactersScreen(page: ft.Page):
    global characters
    def import_character(name: str):
        with open(f"{name}.json", "r") as f:
            data = json.load(f)
        return DemonCharacter(**data)

    def export_character(character: DemonCharacter):
        with open(f"characters/{character.name}.json", "w") as f:
            json.dump(dict(character), f, indent=4)

    def load_or_initialize_characters():
        """Returns characters and a status message if needed"""
        try:
            with open("characters.pkl", "rb") as f:
                characters = pickle.load(f)
            return characters, None  # Success, no message
        except FileNotFoundError:
            return [], None  # No save yet
        except Exception as e:
            # Show your warning message
            error_msg = (
                "Couldn't load your characters from your save file, possibly due to "
                "a change in character structure or other unknown reasons. Please "
                "be sure to export your characters to JSON to have them backed up. "
                "The import option is available in the 'Add Character' menu."
            )
            return [], error_msg  # Start fresh with warning
    
    characters, warning_msg = load_or_initialize_characters()
    if warning_msg:
        page.show_dialog(ft.AlertDialog(
            title=ft.Text("Warning"),
            content=ft.Text(warning_msg),
            actions=[
                ft.TextButton("OK")
            ]
        ))




class DemonCharacter:
    def __init__(self, name: str, species: str, background: str, appearance: str, *, health: int, strength: int, defense: int, dexterity: int, technique: int, support: int, constitution: int, intelligence: int, wisdom: int, charisma: int, proficencies: dict[str, int], image: str = None, theme_song: Music = None, actions: list[Action | dict] = [], health_exp: int = 0, strength_exp: int = 0, defense_exp: int = 0, dexterity_exp: int = 0, technique_exp: int = 0, support_exp: int = 0, constitution_exp: int = 0, intelligence_exp: int = 0, wisdom_exp: int = 0, charisma_exp: int = 0, locker: list[Item | dict] = {}, attachments: dict[str, SoulAttachment | dict] = {}, credits: int = 0):
        self.name = name
        self.species = species
        self.background = background
        self.appearance = appearance
        self.max_health = health
        self.health = health
        self.health_exp = health_exp
        self.strength = strength
        self.strength_exp = strength_exp
        self.defense = defense
        self.defense_exp = defense_exp
        self.dexterity = dexterity
        self.dexterity_exp = dexterity_exp
        self.technique = technique
        self.technique_exp = technique_exp
        self.support = support
        self.support_exp = support_exp
        self.constitution = constitution
        self.constitution_exp = constitution_exp
        self.intelligence = intelligence
        self.intelligence_exp = intelligence_exp
        self.wisdom = wisdom
        self.wisdom_exp = wisdom_exp
        self.charisma = charisma
        self.charisma_exp = charisma_exp
        self.proficencies = proficencies
        self.image = image
        self.theme_song = theme_song
        self.ally = True
        self.actions = actions
        for i in range(len(self.actions)):
            if isinstance(self.actions[i], dict):
                self.actions[i] = Action(**self.actions[i])
        self.action_points = 0
        self.action_meter = 0.0
        self.evasion_class = dexterity
        self.locker = locker
        for i in range(len(self.locker)):
            if isinstance(self.locker[i], dict):
                self.locker[i] = Item(**self.locker[i])
        self.attachments = attachments
        for i in range(len(self.attachments)):
            if isinstance(self.attachments[i], dict):
                self.attachments[i] = SoulAttachment(**self.attachments[i])
        self.credits = credits
    
    def __dict__(self):
        r = vars(self)
        r.pop("action_meter")
        r.pop("action_points")
        for i in range(len(r.actions)):
            if isinstance(r.actions[i], Action):
                r.actions[i] = dict(r.actions[i])
        for i in range(len(r.locker)):
            if isinstance(r.locker[i], Item):
                r.locker[i] = dict(r.locker[i])
        for i in range(len(r.attachments)):
            if isinstance(r.attachments[i], SoulAttachment):
                r.attachments[i] = dict(r.attachments[i])
        return r

    def increase_stat(self, stat: str, amount: int):
        setattr(self, f"{stat}_exp", getattr(self, f"{stat}_exp") + amount)
        if getattr(self, f"{stat}_exp") > getattr(self, stat):
            setattr(self, stat, getattr(self, stat) + 1)
            setattr(self, f"{stat}_exp", abs(getattr(self, f"{stat}_exp") - getattr(self, stat)))

    def execute_action(self, target, action: Action | int):
        if isinstance(action, int):
            action = self.actions[action]
        self.action_points -= action.cost
        action.execute(self, target)
    
    def attach_attachment(self, attachment: SoulAttachment, slot: str):
        self.attachments[slot] = attachment
        for stat in attachment.stat_buffs:
            setattr(self, stat, getattr(self, stat) + attachment.stat_buffs[stat])
    
    def detach_attachment(self, slot: str):
        attachment = self.attachments.pop(slot)
        for stat in attachment.stat_buffs:
            setattr(self, stat, getattr(self, stat) - attachment.stat_buffs[stat])

class Action:
    def __init__(self, name: str, description: str, multiplier: float = 0, modifier: int = 0, cost: int = 0, range: int = 1, aoe: int = 0):
        self.name = name
        self.description = description
        self.multiplier = multiplier
        self.modifier = modifier
        self.cost = cost
        self.range = range
        self.aoe = aoe

    def execute(self, user: DemonCharacter, target: DemonCharacter, hit_number: int = -1, damage: int = -1):
        if hit_number == -1:
            hit_number = random.randint(1, 20)
        critical = True if hit_number == 20 else False
        hit_number += self.modifier
        if hit_number >= target.evasion_class or critical:
            if damage == -1:
                damage = random.randint(1, 100)
            if damage < 50:
                damage += 50
            if critical:
                damage *= 2
            percent = damage/100.0
            total_damage = 0
            if target.ally:
                total_damage = user.support * percent * self.multiplier
                total_damage *= -1
            else:
                total_damage = user.strength * percent * self.multiplier
            target.health -= total_damage

class SoulAttachment:
    def __init__(self, name: str, description: str, can_be_on: list[str] = ["head", "chest", "arms", "legs", "feet", "hands"], **stat_buffs):
        self.name = name
        self.description = description
        self.can_be_on = can_be_on
        self.stat_buffs = stat_buffs

class Item:
    def __init__(self, name: str, description: str, value: int):
        self.name = name
        self.description = description
        self.value = value