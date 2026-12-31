"""
Character creator — builds a brand-new character of any of the five kinds (see
core.models.DemonCharacter's docstring: player character, DM ally, DM-controlled enemy, CPU
enemy, CPU ally) and drops it straight into the saved roster, then hands off to its detail
page. v1: identity, primary (required) and secondary (optional) species, the six ability
scores and six battle stats, skill ranks, the handful of battle-config fields (initiative bonus,
attacks/turn, CPU level, puppeteer control cost), and — within what the primary species
allows (core/species.py) — known elements and, for species with a form table, forms (a Demon: its
demon type, and only the CPU roles). It does NOT
build actions/locker/attachments yet — those still only come in via JSON import or by
hand-editing a save; add builders for them here later.
"""
from nicegui import ui

import desktop.state as state
from core.constants import ALL_SKILLS, SKILL_ABILITIES
from core.i18n import t
from core.models import CHARACTER_TYPES
from core.attack_forms import available_forms, innate_forms
from core.demons import DEFAULT_DEMON_TYPE, DEMON_TYPES
from core.describe import demon_type_summary
from core.species import DEFAULT_CONTROL_COST, DEFAULT_PUPPET_DIFFICULTY, KNOWABLE_ELEMENTS, find_species
from desktop.cpu_level_picker import cpu_level_picker
from desktop.species_ui import OTHER, chip, form_tooltip, hint, lore_block, primary_options, rank_options, secondary_options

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
    # The creator scrolls as a whole page. The app is a single page, so the screen you came from
    # (Characters, the title, the DM Operator…) may have left the body unscrollable and the page a
    # fixed-height flex column: undo both, or the bottom of the form can't be reached.
    ui.query("body").style("margin: 0; overflow: auto;")
    ui.query(".q-page").style("display: block; height: auto;")

    with ui.row().classes("w-full items-center").style("padding: 8px 16px 8px 8px; gap: 4px;"):
        ui.button(icon="arrow_back", on_click=lambda: ui.navigate.to("/characters")).props(
            "flat round"
        ).style("color: white;")
        ui.label(t("character_creator")).classes("cinzel").style(
            "font-size: 24px; font-weight: bold; color: #cc2222;"
        )

    ui.separator().style("border-color: #2a2a2a;")

    form = {
        "name": "", "background": "", "appearance": "",
        "species": None, "species_custom": "",     # primary: a registered name, OTHER, or None (not chosen yet)
        "secondary": "", "secondary_custom": "",   # secondary: "" (none), a registered name, or OTHER
        "forms": set(),                            # names from the primary species' form table
        "demon_type": DEFAULT_DEMON_TYPE,          # Demons only: a core.demons.DEMON_TYPES name
        "image": "", "icon": "",
        # Defense is subtracted from every hit (see BATTLE_RULES.md), so it starts at 0 rather
        # than at a level that would cancel out an average-strength attack entirely.
        "health": 20, "strength": 10, "defense": 0, "speed": 6.0, "technique": 10, "support": 10,
        "vigor": 10, "dexterity": 10, "constitution": 10, "intelligence": 10, "wisdom": 10, "charisma": 10,
        "skills": {skill: 0 for skill in ALL_SKILLS},
        "skill_bonuses": {skill: 0 for skill in ALL_SKILLS},
        "proficiency_bonus": 2, "initiative_bonus": 0, "attack_limit": 1,
        "credits": 0,
        "control_cost": DEFAULT_CONTROL_COST, "puppet_difficulty": DEFAULT_PUPPET_DIFFICULTY, "uncontrollable": False,
        "role": "DemonCharacter",  # a key of core.models.CHARACTER_TYPES
        "cpu_diff": 2,
        "veins_shown": True,
        "on_defeat": "explode",
        "known_elements": set(),
    }

    def set_field(key, caster=lambda v: v):
        def _on_change(e) -> None:
            form[key] = caster(0 if e.value is None else e.value)  # (None: a number field cleared)
        return _on_change

    with ui.column().style("flex: 1; overflow-y: auto; padding: 20px; gap: 4px; max-width: 640px;"):
        _section_label("IDENTITY")
        with ui.row().style("gap: 12px; flex-wrap: wrap; width: 100%;"):
            ui.input("Name", on_change=set_field("name")).style(_FIELD_STYLE + "flex: 1; min-width: 200px;").props(
                "dense outlined"
            )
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

        _section_label("SPECIES")
        hint(
            "There are no classes: what a character can do comes from its primary species. A "
            "secondary species is optional lineage (cross-species children exist) and never "
            "changes abilities."
        )

        def on_primary(e) -> None:
            form["species"] = e.value
            form["forms"] = set()
            form["known_elements"] = set()
            primary = find_species(form["species"])
            if primary and primary.cpu_only and CHARACTER_TYPES[form["role"]]._CONTROLLER != "cpu":
                form["role"] = "CPUEnemy"  # e.g. a Demon: only the CPU roles can be one
            species_fields.refresh()
            species_section.refresh()
            battle_stats.refresh()
            other_stats.refresh()
            role_row.refresh()

        with ui.row().style("gap: 12px; flex-wrap: wrap; width: 100%; align-items: flex-start;"):
            ui.select(
                primary_options(), label="Primary species (required)", value=form["species"], on_change=on_primary,
            ).style(_FIELD_STYLE + "flex: 1; min-width: 200px;").props("dense outlined")
            ui.select(
                secondary_options(), label="Secondary species (optional)", value=form["secondary"],
                on_change=lambda e: (form.__setitem__("secondary", e.value or ""), species_fields.refresh()),
            ).style(_FIELD_STYLE + "flex: 1; min-width: 200px;").props("dense outlined")

        @ui.refreshable
        def species_fields() -> None:
            # The "type your own" boxes, only while their select is on Other.
            with ui.row().style("gap: 12px; flex-wrap: wrap; width: 100%;"):
                if form["species"] == OTHER:
                    ui.input(
                        "Primary species name", value=form["species_custom"], on_change=set_field("species_custom"),
                    ).style(_FIELD_STYLE + "flex: 1; min-width: 200px;").props("dense outlined")
                if form["secondary"] == OTHER:
                    ui.input(
                        "Secondary species name", value=form["secondary_custom"],
                        on_change=set_field("secondary_custom"),
                    ).style(_FIELD_STYLE + "flex: 1; min-width: 200px;").props("dense outlined")
            primary = find_species(form["species"])
            if primary and primary.requires_secondary:
                hint(f"Every {primary.name} is cross-species: a secondary species is required.")

        species_fields()

        @ui.refreshable
        def species_section() -> None:
            primary = find_species(form["species"])
            lore_block(primary)

            _section_label("KNOWN ELEMENTS")
            if primary and primary.uses_demon_types:
                hint(f"A {primary.name} knows its demon type's elements (below).")
            elif primary and primary.innate_elements:
                hint(f"A {primary.name} knows every element.")
            else:
                cap = primary.max_elements if primary else None
                hint(
                    "Tap an element to toggle whether this character starts knowing it."
                    + (f" A {primary.name} can know at most {cap}." if primary else "")
                )
                with ui.row().style("gap: 8px; flex-wrap: wrap;"):
                    for element in KNOWABLE_ELEMENTS:
                        def toggle(element=element) -> None:
                            if element in form["known_elements"]:
                                form["known_elements"].discard(element)
                            elif cap is not None and len(form["known_elements"]) >= cap:
                                ui.notify(f"A {primary.name} can know at most {cap} element(s).", type="warning")
                                return
                            else:
                                form["known_elements"].add(element)
                            species_section.refresh()

                        chip(element, active=element in form["known_elements"], on_click=toggle)

            innate = innate_forms(primary.name) if primary else []
            if innate or (primary and primary.form_pool):
                _section_label("WEAPON FORMS" if primary.form_pool == "weapons" else "FORMS")
            if innate:
                hint(f"Every {primary.name} always has: {', '.join(f.name for f in innate)}.")
            learnable = available_forms(primary.form_pool, primary.name) if primary and primary.form_pool else {}
            if primary and primary.form_pool == "weapons":
                hint("Custom weapon forms are added on the character's sheet (Actions tab).")
            if learnable:
                limit = primary.max_forms(form["strength"]) if primary.max_forms else None
                hint(
                    (f"A {primary.name} with {form['strength']} strength can have {limit} "
                     f"(one per 25 strength, at most 8) — picked: {len(form['forms'])}."
                     if limit is not None else "Tap a form to toggle whether this character starts with it.")
                )
                with ui.row().style("gap: 8px; flex-wrap: wrap;"):
                    for name, pool_form in learnable.items():
                        def toggle_form(name=name) -> None:
                            if name in form["forms"]:
                                form["forms"].discard(name)
                            elif limit is not None and len(form["forms"]) >= limit:
                                ui.notify(
                                    f"A {primary.name} with {form['strength']} strength can have {limit} form(s).",
                                    type="warning",
                                )
                                return
                            else:
                                form["forms"].add(name)
                            species_section.refresh()

                        chip(name, active=name in form["forms"], on_click=toggle_form, tooltip=form_tooltip(pool_form))
            elif primary and primary.collects_shapeshifts:
                hint("A Skinwalker gains shapeshift forms by killing things — add them on its sheet.")
            elif primary and primary.uses_demon_types:
                _section_label("DEMON TYPE")
                hint(f"A {primary.name}'s only attacks are its type's: a light one that uses one attack and a "
                     f"strong one that uses two. Its size, stats, skills, elements and Actions are its type's "
                     f"too (set in its file in demons/), and it doesn't level up. Hover over a type to see "
                     f"what it is. It can only be a CPU enemy or a CPU ally.")
                with ui.row().style("gap: 8px; flex-wrap: wrap;"):
                    for type_name, demon_type in DEMON_TYPES.items():
                        def pick_type(type_name=type_name) -> None:
                            form["demon_type"] = type_name
                            species_section.refresh()

                        chip(type_name, active=form["demon_type"] == type_name, on_click=pick_type,
                             tooltip=f"{demon_type.description} {demon_type_summary(demon_type, sep="; ")}".strip())

        def on_strength(e) -> None:
            form["strength"] = int(e.value or 0)
            primary = find_species(form["species"])
            if primary and primary.max_forms:
                limit = primary.max_forms(form["strength"])
                if len(form["forms"]) > limit:           # strength went down: keep only what's allowed
                    form["forms"] = set(sorted(form["forms"])[:limit])
                species_section.refresh()

        def is_demon() -> bool:
            primary = find_species(form["species"])
            return bool(primary and primary.uses_demon_types)

        @ui.refreshable
        def battle_stats() -> None:
            if is_demon():
                return  # its type's (see the demon type hint)
            _section_label("BATTLE STATS")
            with ui.row().style("gap: 10px; flex-wrap: wrap; width: 100%;"):
                for key, label in _BATTLE_STATS:
                    ui.number(
                        label, value=form[key], min=1 if key == "health" else 0,
                        on_change=on_strength if key == "strength" else set_field(key, float if key == "speed" else int),
                    ).style(_FIELD_STYLE + "width: 130px;").props("dense outlined")

        battle_stats()
        species_section()

        @ui.refreshable
        def other_stats() -> None:
            if is_demon():  # its type's, all but its credits
                _section_label("BATTLE SETTINGS")
                ui.number(
                    "Starting credits", value=form["credits"], min=0, on_change=set_field("credits", int)
                ).style(_FIELD_STYLE + "width: 140px;").props("dense outlined")
                return
            _section_label("ABILITY SCORES")
            with ui.row().style("gap: 10px; flex-wrap: wrap; width: 100%;"):
                for key, label in _ABILITY_SCORES:
                    ui.number(label, value=form[key], min=0, on_change=set_field(key, int)).style(
                        _FIELD_STYLE + "width: 130px;"
                    ).props("dense outlined")

            _section_label("SKILLS")
            ui.label("Rank: -1 incompetent, 0 untrained, ½ half proficiency (half the bonus, rounded down), "
                     "1 proficient, 2 expertise. "
                     "Bonus: a custom extra on top (a feat, an item…), 0 = none.").style(
                "color: #555; font-size: 11px; font-style: italic; margin-bottom: 4px;"
            )
            with ui.row().style("gap: 10px; flex-wrap: wrap; width: 100%;"):
                for skill in ALL_SKILLS:
                    with ui.row().style("gap: 2px; flex-wrap: nowrap;"):
                        ui.select(
                            rank_options(form["skills"][skill]), label=f"{skill} ({SKILL_ABILITIES[skill][:3].upper()})",
                            value=form["skills"][skill],
                            on_change=lambda e, skill=skill: form["skills"].__setitem__(skill, e.value or 0),
                        ).style(_FIELD_STYLE + "width: 190px;").props("dense outlined").tooltip("Rank")
                        ui.number(
                            "bonus", value=form["skill_bonuses"][skill], step=1, format="%d",
                            on_change=lambda e, skill=skill: form["skill_bonuses"].__setitem__(skill, int(e.value or 0)),
                        ).style(_FIELD_STYLE + "width: 58px;").props("dense outlined").tooltip(
                            f"A custom bonus added to {skill} on top of ability and proficiency"
                        )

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
                ui.number(
                    "Puppeteer control cost (AP)", value=form["control_cost"], min=0, step=1,
                    on_change=set_field("control_cost", int),
                ).style(_FIELD_STYLE + "width: 190px;").tooltip(
                    "Action points a Puppeteer pays to take over this character's turn."
                ).props("dense outlined")
                ui.number(
                    "Puppeteer roll difficulty (Charisma)", value=form["puppet_difficulty"], step=1,
                    on_change=set_field("puppet_difficulty", int),
                ).style(_FIELD_STYLE + "width: 240px;").tooltip(
                    "The Charisma roll a Puppeteer has to meet to take over this character."
                ).props("dense outlined")
                ui.checkbox(
                    "Can't be controlled", value=form["uncontrollable"], on_change=set_field("uncontrollable", bool),
                ).style("color: white;").tooltip("e.g. a plant — Puppeteers can't take it over at all.")

        other_stats()

        _section_label("ROLE")
        ui.label(
            "Player characters and DM allies fight for the party; enemies fight against it. A "
            "player character's dice are rolled by the player in a dialog; the DM rolls for a DM "
            "ally or enemy; a CPU ally/enemy plays itself at the level you give it "
            "(hover over the level's name to see what it does) — see BATTLE_RULES.md."
        ).style("color: #666; font-size: 11px; font-style: italic; margin-bottom: 6px;")

        @ui.refreshable
        def role_row() -> None:
            primary = find_species(form["species"])
            cpu_only = bool(primary and primary.cpu_only)
            with ui.row().style("gap: 8px; align-items: center; flex-wrap: wrap;"):
                for type_name, label in _ROLES:
                    cls = "dnd-btn" if form["role"] == type_name else "dnd-btn-ghost"
                    button = ui.button(
                        label,
                        on_click=lambda v=type_name: (form.__setitem__("role", v), role_row.refresh()),
                    ).classes(cls).style("padding: 6px 16px; font-size: 12px;")
                    if cpu_only and CHARACTER_TYPES[type_name]._CONTROLLER != "cpu":
                        button.disable()
                        button.tooltip(f"A {primary.name} can only be a CPU enemy or a CPU ally.")
            chosen = CHARACTER_TYPES[form["role"]]
            with ui.row().style("gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 6px;"):
                if chosen._CONTROLLER == "cpu":
                    cpu_level_picker(
                        form["cpu_diff"], lambda level: form.__setitem__("cpu_diff", level), style=_FIELD_STYLE,
                    )
                if not chosen._IS_ALLY:
                    ui.checkbox(
                        "Health bar visible", value=form["veins_shown"],
                        on_change=set_field("veins_shown", bool),
                    ).style("color: white;").tooltip(
                        "Cosmetic only. Whether this enemy's health bar shows during battle."
                    )
                    ui.select(
                        {"explode": "Explodes at 0 health", "knock_out": "Knocked out at 0 health (leaves the battle)"},
                        value=form["on_defeat"], on_change=set_field("on_defeat", str),
                    ).props("dense outlined dark").style("min-width: 260px;").tooltip(
                        "Exploding heals its own side and damages the other, in a sphere twice its size."
                    )

        role_row()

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
    if form.get("created"):
        return  # a double click: the first one already made it, and this screen is on its way out
    name = form["name"].strip()
    if not name:
        ui.notify("Give the character a name.", type="negative")
        return

    primary_name = form["species_custom"].strip() if form["species"] == OTHER else (form["species"] or "")
    if not primary_name:
        ui.notify("Choose a primary species.", type="negative")
        return
    secondary_name = form["secondary_custom"].strip() if form["secondary"] == OTHER else form["secondary"]
    primary = find_species(primary_name)
    forms = []
    if primary and primary.form_pool:
        pool = available_forms(primary.form_pool, primary.name)
        forms = [dict(pool[n]) for n in sorted(form["forms"]) if n in pool]

    kwargs = dict(
        names={"English": name},
        species=primary_name, secondary_species=secondary_name or None,
        known_forms=forms,
        control_cost=None if form["uncontrollable"] else form["control_cost"],
        puppet_difficulty=form["puppet_difficulty"],
        background=form["background"].strip(),
        appearance=form["appearance"].strip(),
        health=max(1, form["health"]), strength=form["strength"], defense=form["defense"],
        speed=form["speed"], technique=form["technique"], support=form["support"],
        vigor=form["vigor"], dexterity=form["dexterity"], constitution=form["constitution"],
        intelligence=form["intelligence"], wisdom=form["wisdom"], charisma=form["charisma"],
        proficencies={skill: rank for skill, rank in form["skills"].items() if rank},
        skill_bonuses={skill: bonus for skill, bonus in form["skill_bonuses"].items() if bonus},
        proficiency_bonus=form["proficiency_bonus"],
        image=form["image"].strip() or None, icon=form["icon"].strip() or None,
        initiative_bonus=form["initiative_bonus"], attack_limit=max(1, form["attack_limit"]),
        known_elements=sorted(form["known_elements"]),
        credits=form["credits"],
    )
    if primary and primary.uses_demon_types:
        kwargs["demon_type"] = form["demon_type"]

    chosen = CHARACTER_TYPES[form["role"]]
    if chosen._CONTROLLER == "cpu":
        kwargs["CPU_diff"] = form["cpu_diff"]
    if not chosen._IS_ALLY:
        kwargs["veins_shown"] = form["veins_shown"]
        kwargs["on_defeat"] = form["on_defeat"]

    try:
        character = chosen(**kwargs)
    except Exception as exc:
        ui.notify(f"{t('error')}: {exc}", type="negative")
        return

    form["created"] = True
    ui.notify(f"{name} created.", type="positive")
    state.selected_character = character
    state.page_subroute = ""
    state.sheet_back = "/characters"
    ui.navigate.to("/character_detail")
