import flet as ft
from custom_widgets import *
import random
import re
import json
import pickle
import modifiables
from modifiables import *

# remove on release:
from test_data import test_character

characters: list[DemonCharacter] = []

def save_characters():
    with open("characters.pkl", "wb") as f:
        pickle.dump(characters, f, protocol=pickle.HIGHEST_PROTOCOL, buffer_size=None)

# ── Characters list screen ─────────────────────────────────────────────────────

def CharactersScreen(page: ft.Page):
    global characters

    def export_character(character: DemonCharacter):
        with open(f"characters/{character.file_id}.json", "w") as f:
            json.dump(dict(character), f, indent=4)

    def load_or_initialize_characters():
        """Returns characters and a status message if needed"""
        try:
            with open("characters.pkl", "rb") as f:
                characters = pickle.load(f)
            return characters, None
        except FileNotFoundError:
            return [], None
        except Exception as e:
            return [], t("error_loading_characters")

    characters, warning_msg = load_or_initialize_characters()
    if warning_msg:
        page.show_dialog(ft.AlertDialog(
            title=ft.Text(t("warning")),
            content=ft.Text(warning_msg),
            actions=[ft.TextButton(t("ok"))]
        ))

    # ── File picker (import flow) ───────────────────────────────────────────────

    def on_file_result(e: ft.FilePickerUploadEvent):
        add_dialog.open = False
        page.update()
        if not e.files:
            return
        path: str = e.files[0].path
        path = path.replace("\\", "/")
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            character = DemonCharacter(**data, file_id=path[path.rfind("/"):path.rfind(".")])
            grid.controls.append(make_card(character))
            grid.update()
        except Exception as ex:
            page.show_dialog(ft.AlertDialog(
                title=ft.Text(t("error")),
                content=ft.Text(str(ex)),
                actions=[ft.TextButton(t("ok"))]
            ))

    file_picker = ft.FilePicker(on_file_result)
    page.overlay.append(file_picker)

    # ── Add-character dialog ────────────────────────────────────────────────────

    def close_add_dialog(e):
        add_dialog.open = False
        page.update()

    def start_import(e):
        add_dialog.open = False
        page.update()
        file_picker.pick_files(
            dialog_title=t("select_character_file"),
            allowed_extensions=["json"],
            allow_multiple=False,
        )

    def open_character_creator(e):
        add_dialog.open = False
        page.update()
        page.push_route("/character_creator")

    def _choice_button(icon, label, on_click) -> ft.Container:
        return ft.Container(
            content=ft.Row(
                [
                    ft.Icon(icon, color="white", size=20),
                    ft.Text(label, color="white", size=14, weight="bold"),
                ],
                spacing=12,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            bgcolor="#1e1e1e",
            border=ft.border.all(1, "#333333"),
            border_radius=8,
            padding=ft.Padding(16, 14, 16, 14),
            on_click=on_click,
            ink=True,
            ink_color="#ffffff11",
        )

    add_dialog = ft.AlertDialog(
        title=ft.Text(
            t("add_character"),
            font_family="Cinzel",
            color="red",
            weight="bold",
        ),
        bgcolor="#111111",
        content=ft.Column(
            [
                _choice_button(ft.Icons.UPLOAD_FILE, t("import_from_file"), start_import),
                _choice_button(ft.Icons.EDIT_NOTE, t("character_creator"), open_character_creator),
            ],
            spacing=10,
            tight=True,
            width=300,
        ),
        actions=[
            ft.TextButton(
                t("cancel"),
                on_click=close_add_dialog,
                style=ft.ButtonStyle(color="#888888"),
            )
        ],
    )

    def open_add_dialog(e):
        page.open(add_dialog)

    # ── Character grid helpers ──────────────────────────────────────────────────

    def open_character(character: DemonCharacter):
        def handler(e):
            modifiables.selected_character = character
            page.push_route("/character_detail")
        return handler

    def make_card(character: DemonCharacter) -> ft.Container:
        if character.icon:
            icon_widget = ft.Image(
                src=character.icon,
                width=64, height=64,
                fit=ft.ImageFit.COVER,
                border_radius=ft.BorderRadius(6, 6, 6, 6),
            )
        else:
            icon_widget = ft.Container(
                content=ft.Icon(ft.Icons.PERSON, size=40, color="#555555"),
                width=64, height=64,
                bgcolor="#1e1e1e",
                border_radius=6,
                alignment=ft.Alignment.CENTER,
            )

        return ft.Container(
            content=ft.Column(
                [
                    icon_widget,
                    ft.Text(
                        character.names.get(options["language"], character.names[character.names.keys()[0]]),
                        size=13,
                        weight="bold",
                        color="white",
                        text_align=ft.TextAlign.CENTER,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        character.species,
                        size=11,
                        color="#888888",
                        italic=True,
                        text_align=ft.TextAlign.CENTER,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=6,
                tight=True,
            ),
            padding=ft.Padding(12, 14, 12, 14),
            bgcolor="#111111",
            border=ft.border.all(1, "#2a2a2a"),
            border_radius=8,
            on_click=open_character(character),
            ink=True,
            ink_color="#ff000022",
        )

    header = ft.Row(
        [
            RandomizedText("CHARACTERS", ["CLUSTERS", "CREATIONS"], page=page, spans=[ft.TextSpan(t("characters"), style=ft.TextStyle(size=16, color="#ff000084"))], size=34, font_family="Cinzel", color="red", weight="bold")
        ],
        vertical_alignment=ft.CrossAxisAlignment.END,
        spacing=12,
    )

    grid = ft.GridView(
        [make_card(c) for c in characters],
        max_extent=160,
        spacing=12,
        run_spacing=12,
        expand=True,
        padding=ft.Padding(0, 12, 0, 12),
    )

    return ft.View(
        [
            ft.Column(
                [
                    ft.Container(
                        content=ft.Row(
                            [
                                header,
                                ft.IconButton(
                                    ft.Icons.PERSON_ADD,
                                    icon_color="white",
                                    tooltip=t("add_character"),
                                    on_click=open_add_dialog,
                                ),
                            ],
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                        padding=ft.Padding(16, 8, 8, 8),
                    ),
                    ft.Divider(height=1, color="#2a2a2a"),
                    ft.Container(
                        content=grid,
                        expand=True,
                        padding=ft.Padding(16, 0, 16, 0),
                    ),
                    ft.Container(
                        content=ft.Text(
                            t("autosave_warning"),
                            color="#ffffff",
                            opacity=0.25,
                            size=11,
                            italic=True,
                            text_align=ft.TextAlign.CENTER,
                        ),
                        alignment=ft.Alignment.CENTER,
                        padding=ft.Padding(16, 8, 16, 12),
                    ),
                ],
                expand=True,
                spacing=0,
            )
        ],
        "/characters",
        bgcolor="#000000",
    )


# ── Character detail screen ────────────────────────────────────────────────────

_DETAIL_TABS = ["overview", "stats", "skills", "actions", "locker"]

def CharacterDetailScreen(page: ft.Page):
    character: DemonCharacter = modifiables.selected_character

    # ── Helpers ────────────────────────────────────────────────────────────────

    lang = options.get("language", "English")
    keys = list(character.names.keys()) if character else []
    char_name = character.names.get(lang, character.names[keys[0]] if keys else "—") if character else "—"

    active = modifiables.page_subroute if modifiables.page_subroute in _DETAIL_TABS else "overview"

    def get_locked() -> list:
        return list(getattr(character, "locked_tabs", []))

    def set_locked(locked: list):
        object.__setattr__(character, "locked_tabs", locked)
        save_characters()

    def is_locked(tab: str) -> bool:
        return tab in get_locked()

    # ── Navigation ─────────────────────────────────────────────────────────────

    async def go_back(e):
        modifiables.page_subroute = ""
        await page.push_route("/characters")

    def make_switch(tab: str):
        async def handler(e):
            modifiables.page_subroute = tab
            await page.push_route("/character_detail")
        return handler

    async def toggle_lock(e):
        locked = get_locked()
        if active in locked:
            locked.remove(active)
        else:
            locked.append(active)
        set_locked(locked)
        await page.push_route("/character_detail")

    # ── Tab bar ────────────────────────────────────────────────────────────────

    def make_tab(tab: str) -> ft.Control:
        locked    = is_locked(tab)
        is_active = tab == active
        return ft.Container(
            content=ft.Row(
                [
                    ft.Text(
                        t(tab),
                        size=13,
                        color="white" if is_active else ("#555555" if locked else "#aaaaaa"),
                        weight="bold" if is_active else None,
                    ),
                    # Active tab: live lock-toggle button
                    ft.IconButton(
                        icon=ft.Icons.LOCK if locked else ft.Icons.LOCK_OPEN,
                        icon_color="#888888",
                        icon_size=14,
                        tooltip=t("unlock_tab") if locked else t("lock_tab"),
                        on_click=toggle_lock,
                        style=ft.ButtonStyle(padding=ft.Padding(4, 0, 4, 0)),
                    ) if is_active else (
                        # Inactive locked tab: static lock icon
                        ft.Icon(ft.Icons.LOCK, size=13, color="#444444") if locked else
                        ft.Container(width=0)
                    ),
                ],
                spacing=2,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                tight=True,
            ),
            on_click=None if locked else make_switch(tab),
            bgcolor="#1e1e1e" if is_active else "transparent",
            border_radius=6,
            border=ft.border.all(1, "#333333") if is_active else None,
            padding=ft.Padding(12, 6, 8 if is_active else 12, 6),
        )

    tab_bar = ft.Container(
        content=ft.Row(
            [make_tab(tab) for tab in _DETAIL_TABS],
            scroll=ft.ScrollMode.ADAPTIVE,
            spacing=6,
        ),
        padding=ft.Padding(12, 0, 12, 8),
        border=ft.border.only(bottom=ft.BorderSide(1, "#2a2a2a")),
    )

    # ── Content via match ──────────────────────────────────────────────────────

    def _section(label: str, value: str) -> ft.Column:
        return ft.Column(
            [
                ft.Text(label.upper(), size=10, color="#555555", weight="bold", font_family="Cinzel"),
                ft.Text(value or "—", size=14, color="white"),
            ],
            spacing=2, tight=True,
        )

    def _stat_row(label: str, value: int, exp: int, current: int = None) -> ft.Control:
        progress = min(exp / value, 1.0) if value > 0 else 0.0
        value_text = f"{current}/{value}" if current is not None else str(value)
        return ft.Container(
            content=ft.Row(
                [
                    ft.Text(label, size=13, color="white", width=130),
                    ft.Text(value_text, size=13, color="red", weight="bold", width=52),
                    ft.ProgressBar(value=progress, width=120, color="red", bgcolor="#2a2a2a", border_radius=4),
                    ft.Text(f"{exp}/{value}", size=10, color="#555555", width=60, text_align=ft.TextAlign.RIGHT),
                ],
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=8,
            ),
            padding=ft.Padding(0, 6, 0, 6),
        )

    content: ft.Control

    match modifiables.page_subroute:
        case "stats":
            c = character
            content = ft.Column(
                [
                    _stat_row(t("health"),       c.max_health,   c.health_exp,       current=c.health),
                    _stat_row(t("strength"),     c.strength,     c.strength_exp),
                    _stat_row(t("defense"),      c.defense,      c.defense_exp),
                    _stat_row(t("dexterity"),    c.dexterity,    c.dexterity_exp),
                    _stat_row(t("technique"),    c.technique,    c.technique_exp),
                    _stat_row(t("support"),      c.support,      c.support_exp),
                    _stat_row(t("constitution"), c.constitution, c.constitution_exp),
                    _stat_row(t("intelligence"), c.intelligence, c.intelligence_exp),
                    _stat_row(t("wisdom"),       c.wisdom,       c.wisdom_exp),
                    _stat_row(t("charisma"),     c.charisma,     c.charisma_exp),
                ],
                scroll=ft.ScrollMode.ADAPTIVE, spacing=0,
            )

        case "skills":
            profs = getattr(character, "proficencies", {}) or {}
            rows = [
                ft.Container(
                    content=ft.Row(
                        [
                            ft.Text(skill, size=13, color="white", expand=True),
                            ft.Text(str(rank), size=13, color="red", weight="bold"),
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    bgcolor="#111111",
                    border=ft.border.all(1, "#2a2a2a"),
                    border_radius=8,
                    padding=ft.Padding(14, 10, 14, 10),
                )
                for skill, rank in profs.items()
            ]
            content = ft.Column(
                rows if rows else [ft.Text(t("no_skills"), color="#555555", italic=True)],
                scroll=ft.ScrollMode.ADAPTIVE, spacing=8,
            )

        case "actions":
            actions = [a for a in getattr(character, "actions", []) if isinstance(a, Action)]
            cards = [
                ft.Container(
                    content=ft.Column(
                        [
                            ft.Text(a.name, size=14, weight="bold", color="white"),
                            ft.Text(a.description, size=12, color="#888888"),
                            ft.Row(
                                [
                                    ft.Text(f"×{a.multiplier}", size=11, color="#aaaaaa"),
                                    ft.Text(f"+{a.modifier}", size=11, color="#aaaaaa"),
                                    ft.Text(f"{t('cost')}: {a.cost}AP", size=11, color="#aaaaaa"),
                                    ft.Text(f"{t('range')}: {a.range}", size=11, color="#aaaaaa"),
                                    *([] if not a.aoe else [ft.Text(f"AoE: {a.aoe}", size=11, color="#aaaaaa")]),
                                ],
                                spacing=12, wrap=True,
                            ),
                        ],
                        spacing=4, tight=True,
                    ),
                    bgcolor="#111111",
                    border=ft.border.all(1, "#2a2a2a"),
                    border_radius=8,
                    padding=ft.Padding(14, 12, 14, 12),
                )
                for a in actions
            ]
            content = ft.Column(
                cards if cards else [ft.Text(t("no_actions"), color="#555555", italic=True)],
                scroll=ft.ScrollMode.ADAPTIVE, spacing=8,
            )

        case "locker":
            items = [i for i in getattr(character, "locker", []) if isinstance(i, Item)]
            rows = [
                ft.Container(
                    content=ft.Row(
                        [
                            ft.Column(
                                [
                                    ft.Text(i.name, size=13, weight="bold", color="white"),
                                    ft.Text(i.description, size=11, color="#888888"),
                                ],
                                spacing=2, tight=True, expand=True,
                            ),
                            ft.Text(f"{i.value}¢", size=12, color="#aaaaaa"),
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    bgcolor="#111111",
                    border=ft.border.all(1, "#2a2a2a"),
                    border_radius=8,
                    padding=ft.Padding(14, 10, 14, 10),
                )
                for i in items
            ]
            content = ft.Column(
                rows if rows else [ft.Text(t("empty_locker"), color="#555555", italic=True)],
                scroll=ft.ScrollMode.ADAPTIVE, spacing=8,
            )

        case _:  # overview
            image_widget = (
                ft.Image(src=character.image, width=120, height=120,
                         fit=ft.ImageFit.COVER, border_radius=ft.BorderRadius(8, 8, 8, 8))
                if getattr(character, "image", None) else
                ft.Container(
                    content=ft.Icon(ft.Icons.PERSON, size=60, color="#555555"),
                    width=120, height=120, bgcolor="#1e1e1e", border_radius=8,
                    alignment=ft.Alignment.CENTER,
                )
            )
            content = ft.Column(
                [
                    ft.Row([image_widget], alignment=ft.MainAxisAlignment.CENTER),
                    ft.Container(height=16),
                    _section(t("species"),    getattr(character, "species", "")),
                    ft.Container(height=12),
                    _section(t("background"), getattr(character, "background", "")),
                    ft.Container(height=12),
                    _section(t("appearance"), getattr(character, "appearance", "")),
                ],
                scroll=ft.ScrollMode.ADAPTIVE, spacing=0,
            )

    # ── View ───────────────────────────────────────────────────────────────────

    return ft.View(
        [
            ft.Column(
                [
                    ft.Container(
                        content=ft.Row(
                            [
                                ft.IconButton(ft.Icons.ARROW_BACK, icon_color="white", on_click=go_back),
                                ft.Text(char_name, size=26, weight="bold", color="red",
                                        font_family="Cinzel", expand=True),
                            ],
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=4,
                        ),
                        padding=ft.Padding(8, 8, 16, 8),
                    ),
                    tab_bar,
                    ft.Container(content=content, expand=True, padding=ft.Padding(16, 12, 16, 12)),
                ],
                expand=True,
                spacing=0,
            )
        ],
        "/character_detail",
        bgcolor="#000000",
    )


# ── Character creator screen ───────────────────────────────────────────────────

def CharacterCreatorScreen(page: ft.Page):
    async def go_back(e):
        await page.push_route("/characters")

    return ft.View(
        [
            ft.Column(
                [
                    ft.Row(
                        [
                            ft.IconButton(
                                ft.Icons.ARROW_BACK,
                                icon_color="white",
                                on_click=go_back,
                            ),
                            ft.Text(
                                t("character_creator"),
                                size=28,
                                weight="bold",
                                color="red",
                                font_family="Cinzel",
                            ),
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=8,
                    ),
                    ft.Divider(height=1, color="#2a2a2a"),
                    ft.Text("TODO: Implement character creator", color="#555555", italic=True),
                ],
                expand=True,
                spacing=0,
            )
        ],
        "/character_creator",
        bgcolor="#000000",
    )


# ── Game data classes ──────────────────────────────────────────────────────────

class DemonCharacter:
    def __init__(self, names: dict[str, str], species: str, background: str, appearance: str, *, health: int, strength: int, defense: int, dexterity: int, technique: int, support: int, constitution: int, intelligence: int, wisdom: int, charisma: int, proficencies: list[str], proficiency_bonus: int, image: str = None, icon: str = None, theme_song: Music = None, actions: list = [], health_exp: int = 0, strength_exp: int = 0, defense_exp: int = 0, dexterity_exp: int = 0, technique_exp: int = 0, support_exp: int = 0, constitution_exp: int = 0, intelligence_exp: int = 0, wisdom_exp: int = 0, charisma_exp: int = 0, locker: list = [], attachments: dict = {}, credits: int = 0, file_id: str = None):
        self.names = names
        self.file_id = file_id or re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", self.names["English"].lower().replace(" ", "_"))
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
        self.proficency_bonus = proficiency_bonus
        self.image = image
        self.icon = icon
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
        characters.append(self)
        save_characters()

    def __iter__(self):
        """Allows dict(character) for JSON export."""
        r = vars(self).copy()
        r.pop("action_meter", None)
        r.pop("action_points", None)
        r.pop("ally", None)
        r.pop("evasion_class", None)
        for key in ("actions", "locker"):
            r[key] = [dict(v) if hasattr(v, "__iter__") else v for v in r[key]]
        r["attachments"] = {
            k: dict(v) if hasattr(v, "__iter__") else v
            for k, v in r["attachments"].items()
        }
        yield from r.items()
    
    def __setattr__(self, name, value):
        object.__setattr__(self, name, value)
        save_characters()

    def increase_stat(self, stat: str, amount: int):
        setattr(self, f"{stat}_exp", getattr(self, f"{stat}_exp") + amount)
        if getattr(self, f"{stat}_exp") > getattr(self, stat):
            setattr(self, stat, getattr(self, stat) + 1)
            setattr(self, f"{stat}_exp", abs(getattr(self, f"{stat}_exp") - getattr(self, stat)))

    def execute_action(self, target, action):
        if isinstance(action, int):
            action = self.actions[action]
        self.action_points -= action.cost
        action.execute(self, target)

    def attach_attachment(self, attachment, slot: str):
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
