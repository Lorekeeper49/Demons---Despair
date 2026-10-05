"""
Character creator — builds a brand-new character of any of the five kinds (see
core.models.DemonCharacter's docstring: player character, DM ally, DM-controlled enemy, CPU
enemy, CPU ally) and drops it straight into the saved roster, then hands off to its detail
page. v1: identity, the six ability scores and six battle stats, skill ranks, the handful of
battle-config fields (initiative bonus, attacks/turn, CPU difficulty), and known elements. It
does NOT build known_forms/actions/locker/attachments yet — those still only come in via JSON
import or by hand-editing a save; add builders for them here later.
"""
from nicegui import ui

import desktop.state as state
from core.constants import ALL_ELEMENTS, ALL_SKILLS, SKILL_ABILITIES
from core.i18n import t
from core.models import CHARACTER_TYPES

# (field, label) — health is the max-health stat; the rest are the other five battle stats.
_BATTLE_STATS = [
    ("health", "Health"), ("strength", "Strength"), ("defense", "Defense"),
    ("speed", "Speed (meters/turn)"), ("technique", "Technique"), ("support", "Support"),
]
_ABILITY_SCORES = [
    ("vigor", "Vigor"), ("dexterity", "Dexterity"), ("constitution", "Constitution"),
    ("intelligence", "Intelligence"), ("wisdom", "Wisdom"), ("charisma", "Charisma"),
]
# (character type name, button label) — in the order they are offered.
_ROLES = [
    ("DemonCharacter", "Player character"), ("DemonAlly", "DM ally"), ("DemonEnemy", "Enemy"),
    ("CPUEnemy", "CPU enemy"), ("CPUAlly", "CPU ally"),
]

_FIELD_STYLE = "background: #1e1e1e; color: white;"


def character_creator_view() -> None:
    ui.query("body").style("margin: 0;")

    with ui.row().classes("w-full items-center").style("padding: 8px 16px 8px 8px; gap: 4px;"):
        ui.button(icon="arrow_back", on_click=lambda: ui.navigate.to("/characters")).props(
            "flat round"
        ).style("color: white;")
        ui.label(t("character_creator")).classes("cinzel").style(
            "font-size: 24px; font-weight: bold; color: #cc2222;"
        )

    ui.separator().style("border-color: #2a2a2a;")

    form = {
        "name": "", "species": "", "background": "", "appearance": "",
        "image": "", "icon": "",
        # Defense is subtracted from every hit (see BATTLE_RULES.md), so it starts at 0 rather
        # than at a level that would cancel out an average-strength attack entirely.
        "health": 20, "strength": 10, "defense": 0, "speed": 6.0, "technique": 10, "support": 10,
        "vigor": 10, "dexterity": 10, "constitution": 10, "intelligence": 10, "wisdom": 10, "charisma": 10,
        "skills": {skill: 0 for skill in ALL_SKILLS},
        "proficiency_bonus": 2, "initiative_bonus": 0, "attack_limit": 1,
        "credits": 0,
        "role": "DemonCharacter",  # a key of core.models.CHARACTER_TYPES
        "cpu_diff": 2,
        "veins_shown": True,
        "known_elements": set(),
    }

    def set_field(key, caster=lambda v: v):
        def _on_change(e) -> None:
            form[key] = caster(e.value)
        return _on_change

    with ui.column().style("flex: 1; overflow-y: auto; padding: 20px; gap: 4px; max-width: 640px;"):
        _section_label("IDENTITY")
        with ui.row().style("gap: 12px; flex-wrap: wrap; width: 100%;"):
            ui.input("Name", on_change=set_field("name")).style(_FIELD_STYLE + "flex: 1; min-width: 200px;").props(
                "dense outlined"
            )
            ui.input("Species", on_change=set_field("species")).style(
                _FIELD_STYLE + "flex: 1; min-width: 160px;"
            ).props("dense outlined")
        ui.textarea("Background", on_change=set_field("background")).style(_FIELD_STYLE + "width: 100%;").props(
            "dense outlined"
        )
        ui.textarea("Appearance", on_change=set_field("appearance")).style(_FIELD_STYLE + "width: 100%;").props(
            "dense outlined"
        )
        with ui.row().style("gap: 12px; flex-wrap: wrap; width: 100%;"):
            ui.input("Image path/URL (optional)", on_change=set_field("image")).style(
                _FIELD_STYLE + "flex: 1; min-width: 200px;"
            ).props("dense outlined")
            ui.input("Icon path/URL (optional)", on_change=set_field("icon")).style(
                _FIELD_STYLE + "flex: 1; min-width: 200px;"
            ).props("dense outlined")

        _section_label("BATTLE STATS")
        with ui.row().style("gap: 10px; flex-wrap: wrap; width: 100%;"):
            for key, label in _BATTLE_STATS:
                ui.number(
                    label, value=form[key], min=1 if key == "health" else 0,
                    on_change=set_field(key, float if key == "speed" else int),
                ).style(_FIELD_STYLE + "width: 130px;").props("dense outlined")

        _section_label("ABILITY SCORES")
        with ui.row().style("gap: 10px; flex-wrap: wrap; width: 100%;"):
            for key, label in _ABILITY_SCORES:
                ui.number(label, value=form[key], min=0, on_change=set_field(key, int)).style(
                    _FIELD_STYLE + "width: 130px;"
                ).props("dense outlined")

        _section_label("SKILLS")
        ui.label("Rank 0 = untrained, 1 = proficient, 2 = expertise.").style(
            "color: #555; font-size: 11px; font-style: italic; margin-bottom: 4px;"
        )
        with ui.row().style("gap: 10px; flex-wrap: wrap; width: 100%;"):
            for skill in ALL_SKILLS:
                ui.number(
                    f"{skill} ({SKILL_ABILITIES[skill][:3].upper()})", value=0, min=0, step=1,
                    on_change=lambda e, skill=skill: form["skills"].__setitem__(skill, int(e.value or 0)),
                ).style(_FIELD_STYLE + "width: 150px;").props("dense outlined")

        _section_label("BATTLE SETTINGS")
        with ui.row().style("gap: 10px; flex-wrap: wrap; width: 100%;"):
            ui.number(
                "Proficiency bonus", value=form["proficiency_bonus"], on_change=set_field("proficiency_bonus", int)
            ).style(_FIELD_STYLE + "width: 140px;").props("dense outlined")
            ui.number(
                "Initiative bonus", value=form["initiative_bonus"], on_change=set_field("initiative_bonus", int)
            ).style(_FIELD_STYLE + "width: 140px;").props("dense outlined")
            ui.number(
                "Attacks per turn", value=form["attack_limit"], min=1, on_change=set_field("attack_limit", int)
            ).style(_FIELD_STYLE + "width: 140px;").tooltip(
                "See BATTLE_RULES.md — each character has their own attack_limit."
            ).props("dense outlined")
            ui.number(
                "Starting credits", value=form["credits"], min=0, on_change=set_field("credits", int)
            ).style(_FIELD_STYLE + "width: 140px;").props("dense outlined")

        _section_label("ROLE")
        ui.label(
            "Player characters and DM allies fight for the party; enemies fight against it. A "
            "player character's dice are rolled by the player in a dialog; the DM rolls for a DM "
            "ally or enemy; a CPU ally/enemy plays itself using the AI in "
            "core.battle.Battle.take_ai_turn() — see BATTLE_RULES.md."
        ).style("color: #666; font-size: 11px; font-style: italic; margin-bottom: 6px;")

        @ui.refreshable
        def role_row() -> None:
            with ui.row().style("gap: 8px; align-items: center; flex-wrap: wrap;"):
                for type_name, label in _ROLES:
                    cls = "dnd-btn" if form["role"] == type_name else "dnd-btn-ghost"
                    ui.button(
                        label,
                        on_click=lambda v=type_name: (form.__setitem__("role", v), role_row.refresh()),
                    ).classes(cls).style("padding: 6px 16px; font-size: 12px;")
            chosen = CHARACTER_TYPES[form["role"]]
            with ui.row().style("gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 6px;"):
                if chosen._CONTROLLER == "cpu":
                    ui.number(
                        "CPU difficulty", value=form["cpu_diff"], min=1,
                        on_change=set_field("cpu_diff", int),
                    ).style(_FIELD_STYLE + "width: 140px;").tooltip(
                        "1 = mostly random. Higher = smarter targeting, exploits known "
                        "weaknesses, finishes off low-health targets, guards when hurt."
                    ).props("dense outlined")
                if not chosen._IS_ALLY:
                    ui.checkbox(
                        "Health bar visible", value=form["veins_shown"],
                        on_change=set_field("veins_shown", bool),
                    ).style("color: white;").tooltip(
                        "Cosmetic only. Whether this enemy's health bar shows during battle."
                    )

        role_row()

        _section_label("KNOWN ELEMENTS")
        ui.label("Tap an element to toggle whether this character starts knowing it.").style(
            "color: #555; font-size: 11px; font-style: italic; margin-bottom: 4px;"
        )

        @ui.refreshable
        def element_chips() -> None:
            with ui.row().style("gap: 8px; flex-wrap: wrap;"):
                for element in ALL_ELEMENTS:
                    if element == "BASIC":
                        continue
                    is_known = element in form["known_elements"]

                    def toggle(element=element, is_known=is_known) -> None:
                        if is_known:
                            form["known_elements"].discard(element)
                        else:
                            form["known_elements"].add(element)
                        element_chips.refresh()

                    style = "padding: 4px 10px; font-size: 12px; cursor: pointer; border-radius: 6px;"
                    style += (
                        "background: #2a0000; border: 1px solid #cc2222; color: white;"
                        if is_known else
                        "background: #111111; border: 1px solid #333; color: #666;"
                    )
                    ui.label(element).style(style).on("click", toggle)

        element_chips()

        ui.element("div").style("height: 12px;")
        ui.button("Create Character", on_click=lambda: _create(form)).classes("dnd-btn").style(
            "padding: 8px 24px; align-self: flex-start;"
        )


def _section_label(text: str) -> None:
    ui.label(text).style(
        "color: #555; font-size: 10px; font-weight: bold; font-family: 'Cinzel', serif;"
        "margin: 16px 0 6px;"
    )


def _create(form: dict) -> None:
    name = form["name"].strip()
    if not name:
        ui.notify("Give the character a name.", type="negative")
        return

    kwargs = dict(
        names={"English": name},
        species=form["species"].strip(),
        background=form["background"].strip(),
        appearance=form["appearance"].strip(),
        health=form["health"], strength=form["strength"], defense=form["defense"],
        speed=form["speed"], technique=form["technique"], support=form["support"],
        vigor=form["vigor"], dexterity=form["dexterity"], constitution=form["constitution"],
        intelligence=form["intelligence"], wisdom=form["wisdom"], charisma=form["charisma"],
        proficencies={skill: rank for skill, rank in form["skills"].items() if rank},
        proficiency_bonus=form["proficiency_bonus"],
        image=form["image"].strip() or None, icon=form["icon"].strip() or None,
        initiative_bonus=form["initiative_bonus"], attack_limit=form["attack_limit"],
        known_elements=sorted(form["known_elements"]),
        credits=form["credits"],
    )

    chosen = CHARACTER_TYPES[form["role"]]
    if chosen._CONTROLLER == "cpu":
        kwargs["CPU_diff"] = form["cpu_diff"]
    if not chosen._IS_ALLY:
        kwargs["veins_shown"] = form["veins_shown"]

    try:
        character = chosen(**kwargs)
    except Exception as exc:
        ui.notify(f"{t('error')}: {exc}", type="negative")
        return

    ui.notify(f"{name} created.", type="positive")
    state.selected_character = character
    state.page_subroute = ""
    ui.navigate.to("/character_detail")
