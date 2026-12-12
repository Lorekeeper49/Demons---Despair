from nicegui import ui

import desktop.state as state
from core.constants import ABILITY_SCORES, ALL_SKILLS, CHARACTER_SHEET_TABS, SKILL_ABILITIES
from core.i18n import options, t
from core.models import DemonCharacter, Action, AttackForm, Item
from core.attack_forms import available_forms, is_innate_for
from core.shapeshifts import SHAPESHIFT_POOL
from core.species import DEFAULT_CONTROL_COST, KNOWABLE_ELEMENTS
from desktop.cpu_level_picker import cpu_level_picker
from desktop.actions_editor import actions_editor
from desktop.exporting import export_one
from core.demons import DEMON_TYPES
from core.describe import AFFINITY_COLORS, AFFINITY_EFFECTS, action_badges, affinity_note, affinity_rows, demon_type_summary
from desktop.species_ui import (
    chip, form_tooltip, hint, lore_block, rank_options, shapeshift_summary, size_text, small_heading, traversal_effects,
)
from core.validation import check_skill_rank, skill_rank_text


def character_detail_view() -> None:
    ui.query("body").style("margin: 0;")
    # Its own, not left over from the roster: arriving from the creator (or a reload) the tab content
    # would otherwise collapse to a few pixels tall.
    ui.query(".q-page").style("display: flex; flex-direction: column; height: 100vh;")

    character: DemonCharacter = state.selected_character
    if character is None:
        ui.label(t("no_character_selected")).style("color: #888; padding: 32px;")
        ui.button(t("back"), on_click=lambda: ui.navigate.to("/characters")).classes("dnd-btn")
        return

    lang = options.get("language", "English")
    keys = list(character.names.keys())
    char_name = character.names.get(lang, character.names[keys[0]] if keys else "—")

    if state.page_subroute not in CHARACTER_SHEET_TABS:
        state.page_subroute = "overview"

    # ── Locks ─────────────────────────────────────────────────────────────────────
    # Tabs are locked and unlocked by the DM (DM Operator screen -> DemonCharacter.set_tab_locked),
    # never from here: this sheet only shows what's locked.

    def is_locked(tab: str) -> bool:
        return tab in character.locked_tabs

    def select_tab(tab: str) -> None:
        # Switching tabs stays on "/character_detail", and ui.sub_pages()
        # skips rebuilding a view when the target route is already the
        # current one — so update state in place and refresh, rather than
        # navigating to ourselves (a no-op).
        if is_locked(tab) or tab == state.page_subroute:
            return
        state.page_subroute = tab
        tab_bar_ref.refresh()
        content_ref.refresh()

    # ── Top bar ───────────────────────────────────────────────────────────────────

    with ui.row().classes("w-full items-center").style(
        "padding: 8px 16px 8px 8px; gap: 4px;"
    ):
        ui.button(icon="arrow_back", on_click=lambda: ui.navigate.to("/characters")).props(
            "flat round"
        ).style("color: white;")
        ui.label(char_name).classes("cinzel").style(
            "font-size: 22px; font-weight: bold; color: #cc2222; flex: 1;"
        )
        ui.button("Export", icon="download", on_click=lambda: export_one(character, char_name)).classes(
            "dnd-btn-ghost"
        ).style("font-size: 12px; padding: 4px 12px;").tooltip(
            "Save this character as a .json file (the Characters screen's Import reads it back)"
        )

    # ── Tab bar ───────────────────────────────────────────────────────────────────

    @ui.refreshable
    def tab_bar_ref() -> None:
        with ui.row().style(
            "padding: 0 12px 8px; gap: 6px; border-bottom: 1px solid #2a2a2a;"
            "overflow-x: auto; flex-wrap: nowrap;"
        ):
            for tab in CHARACTER_SHEET_TABS:
                _make_tab(tab, state.page_subroute, is_locked, select_tab)

    tab_bar_ref()

    # ── Tab content panel ─────────────────────────────────────────────────────────

    @ui.refreshable
    def content_ref() -> None:
        if is_locked(state.page_subroute):
            # e.g. the DM locked the tab this sheet opens on, or locked it since it was opened.
            with ui.row().classes("items-center").style("gap: 8px; padding: 24px 0;"):
                ui.icon("lock").style("color: #555; font-size: 20px;")
                ui.label("The DM has locked this tab.").style("color: #666; font-style: italic;")
            return
        _render_content(state.page_subroute, character, content_ref.refresh)

    with ui.scroll_area().style("flex: 1; padding: 16px 16px;"):
        content_ref()


def _make_tab(tab: str, active: str, is_locked_fn, select_tab_fn) -> None:
    locked    = is_locked_fn(tab)
    is_active = tab == active

    base_style = (
        "padding: 6px 8px 6px 12px; border-radius: 6px; cursor: pointer;"
        "display: flex; align-items: center; gap: 4px; white-space: nowrap;"
    )
    if is_active:
        base_style += "background: #1e1e1e; border: 1px solid #333;"
    else:
        base_style += "background: transparent;"

    def on_tab_click() -> None:
        select_tab_fn(tab)

    with ui.element("div").style(base_style).on("click", on_tab_click):
        text_color = "white" if is_active else ("#555" if locked else "#aaa")
        ui.label(t(tab)).style(
            f"color: {text_color}; font-size: 13px;"
            + (" font-weight: bold;" if is_active else "")
        )
        if locked:
            ui.icon("lock").style("color: #444; font-size: 14px;")


def _render_content(active: str, character: DemonCharacter, refresh) -> None:
    match active:
        case "stats":
            _render_stats(character)
        case "experience":
            _render_experience(character, refresh)
        case "skills":
            _render_skills(character)
        case "actions":
            _render_actions(character, refresh)
        case "locker":
            _render_locker(character)
        case _:
            _render_overview(character)


# ── Content renderers ─────────────────────────────────────────────────────────────

def _section(label: str, value: str) -> None:
    with ui.column().style("gap: 2px; margin-bottom: 12px;"):
        ui.label(label.upper()).style(
            "color: #555; font-size: 10px; font-weight: bold; font-family: 'Cinzel', serif;"
        )
        ui.label(value or "—").style("color: white; font-size: 14px;")


def _stat_row(label: str, value: int, exp: int | None, current: int | None = None) -> None:
    """A stat, with its exp bar toward the next point (value + 1 exp; exp None: none, for a demon,
    which doesn't level up)."""
    progress = min(exp / (value + 1), 1.0) if exp is not None and value >= 0 else 0.0
    val_text = f"{current}/{value}" if current is not None else str(value)

    with ui.element("div").style(
        "display: flex; align-items: center; gap: 8px;"
        "padding: 6px 0; border-bottom: 1px solid #111;"
    ):
        ui.label(label).style("color: white; font-size: 13px; width: 130px; flex-shrink: 0;")
        ui.label(val_text).style("color: #cc2222; font-weight: bold; font-size: 13px; width: 52px;")
        if exp is None:
            return
        with ui.element("div").classes("stat-bar").style("flex: 1;"):
            ui.element("div").classes("stat-bar-fill").style(f"width: {progress*100:.1f}%;")
        ui.label(f"{exp}/{value + 1}").style("color: #555; font-size: 10px; width: 60px; text-align: right;")


def _render_overview(character: DemonCharacter) -> None:
    with ui.column().classes("items-center").style("gap: 0; width: 100%;"):
        if getattr(character, "image", None):
            ui.image(character.image).style(
                "width: 120px; height: 120px; object-fit: cover; border-radius: 8px;"
            )
        else:
            with ui.element("div").style(
                "width: 120px; height: 120px; background: #1e1e1e; border-radius: 8px;"
                "display: flex; align-items: center; justify-content: center;"
            ):
                ui.icon("person").style("color: #555; font-size: 56px;")

        ui.element("div").style("height: 16px;")

        side = "for the party" if character.ally else "against the party"
        ui.label(f"{character.role} — fights {side}").style(
            "color: #4488cc; font-size: 11px; font-weight: bold;"
        )
        if character.is_cpu:
            cpu_level_picker(
                character.CPU_diff, lambda level: setattr(character, "CPU_diff", level),
                style="background: #1e1e1e; color: white; margin-top: 6px;",
            )
        if not character.ally:
            ui.checkbox(
                "Health bar visible in battle", value=character.veins_shown,
                on_change=lambda e: setattr(character, "veins_shown", bool(e.value)),
            ).style("color: white; margin-bottom: 8px;")
            ui.select(
        {"explode": "Explodes at 0 health", "knock_out": "Knocked out at 0 health (leaves the battle)"},
                value=character.on_defeat, on_change=lambda e: setattr(character, "on_defeat", e.value),
            ).props("dense outlined dark").style("min-width: 260px; margin-bottom: 8px;").tooltip(
                "Exploding heals its own side and damages the other, in a sphere twice its size."
            )
        if character.dead:
            ui.label("DEAD — died in battle; can't fight any more").style(
                "color: #cc2222; font-size: 12px; font-weight: bold; margin-bottom: 8px;"
            )

    species_line = character.species + (f" / {character.secondary_species}" if character.secondary_species else "")
    _section(t("species"), species_line)
    if character.secondary_species:
        hint("The primary species (first) determines abilities; the secondary is lineage only.")
    lore_block(character.species_data)
    _section(t("background"), getattr(character, "background", ""))
    _section(t("appearance"), getattr(character, "appearance", ""))
    if character.current_demon_type is not None:
        _section("Attacks per turn", str(character.attack_limit))
        _section("Puppeteer control cost", "can't be controlled" if character.control_cost is None
                 else f"{character.control_cost} AP")
        _section("Puppeteer roll difficulty (Charisma)", str(character.puppet_difficulty))
        hint(_DEMON_STATS_HINT.format(character.demon_type))
        return
    _attack_limit_editor(character)
    _control_cost_editor(character)


_DEMON_STATS_HINT = ("A demon's stats, skills, elements and these settings are its type's ({}): they're set in "
                     "its file in demons/, and demons don't level up.")


def _attack_limit_editor(character: DemonCharacter) -> None:
    """Attacks-per-turn is per-character (see BATTLE_RULES.md) — edit it here."""
    with ui.column().style("gap: 2px; margin-bottom: 12px;"):
        ui.label("ATTACKS PER TURN").style(
            "color: #555; font-size: 10px; font-weight: bold; font-family: 'Cinzel', serif;"
        )
        ui.number(
            value=getattr(character, "attack_limit", 1), min=1,
            on_change=lambda e: setattr(character, "attack_limit", int(e.value or 1)),
        ).style("width: 90px; background: #1e1e1e; color: white;").props("dense outlined")


def _group_label(text: str) -> None:
    ui.label(text).style(
        "color: #555; font-size: 10px; font-weight: bold; font-family: 'Cinzel', serif; margin: 12px 0 2px;"
    )


def _control_cost_editor(character: DemonCharacter) -> None:
    """What a Puppeteer pays (action points) to take over this character's turn, the Charisma roll
    it has to meet, or that it can't be taken over at all — see BATTLE_RULES.md's "Species" section."""
    remembered = {"cost": character.control_cost if character.control_cost is not None else DEFAULT_CONTROL_COST}

    def set_cost(e) -> None:
        remembered["cost"] = max(0, int(e.value or 0))
        if not blocked.value:
            character.control_cost = remembered["cost"]

    def set_blocked(e) -> None:
        character.control_cost = None if e.value else remembered["cost"]

    with ui.column().style("gap: 2px; margin-bottom: 12px;"):
        ui.label("PUPPETEER CONTROL COST (AP)").style(
            "color: #555; font-size: 10px; font-weight: bold; font-family: 'Cinzel', serif;"
        )
        with ui.row().classes("items-center").style("gap: 12px;"):
            ui.number(value=remembered["cost"], min=0, step=1, on_change=set_cost).style(
                "width: 90px; background: #1e1e1e; color: white;"
            ).props("dense outlined")
            blocked = ui.checkbox(
                "Can't be controlled", value=character.control_cost is None, on_change=set_blocked
            ).style("color: white;")
        ui.label("PUPPETEER ROLL DIFFICULTY (CHARISMA)").style(
            "color: #555; font-size: 10px; font-weight: bold; font-family: 'Cinzel', serif; margin-top: 6px;"
        )
        ui.number(
            value=character.puppet_difficulty, step=1,
            on_change=lambda e: setattr(character, "puppet_difficulty", int(e.value or 0)),
        ).style("width: 90px; background: #1e1e1e; color: white;").props("dense outlined")


def _render_stats(character: DemonCharacter) -> None:
    c = character
    demon = c.current_demon_type is not None
    if demon:
        hint(_DEMON_STATS_HINT.format(c.demon_type))

    def exp(stat: str) -> int | None:
        return None if demon else getattr(c, f"{stat}_exp")

    _group_label(t("battle_stats").upper())
    _stat_row(t("health"), c.max_health, exp("health"), current=c.health)
    for stat in ("strength", "defense", "speed", "technique", "support"):
        _stat_row(t(stat), getattr(c, stat), exp(stat))
    _group_label(t("ability_scores").upper())
    for stat in ABILITY_SCORES:
        _stat_row(t(stat), getattr(c, stat), exp(stat))
    _affinities(c)


def _affinities(character: DemonCharacter) -> None:
    """How each element's hits affect this character (DemonCharacter.affinity_to), read-only."""
    _group_label("ELEMENTAL AFFINITIES")
    note = affinity_note(character)
    if note:
        hint(note)
    for element, affinity in affinity_rows(character):
        color = AFFINITY_COLORS.get(affinity, "#666666")
        with ui.element("div").style("display: flex; align-items: center; gap: 8px; padding: 4px 0;"
                                     " border-bottom: 1px solid #111;"):
            ui.label(element.title()).style("color: white; font-size: 13px; width: 130px; flex-shrink: 0;")
            ui.label(affinity.upper()).style(f"color: {color}; font-weight: bold; font-size: 12px; width: 70px;")
            ui.label(AFFINITY_EFFECTS.get(affinity, "")).style("color: #666; font-size: 11px;")


# What each character's Experience tab can undo (most recent last), by id: it survives the tab
# being redrawn, not the app restarting. Each entry: (amount, DemonCharacter.exp_snapshot from before it).
_exp_undo: dict[int, list[tuple]] = {}


def _render_experience(character: DemonCharacter, refresh) -> None:
    """Where a player adds the exp the DM awards (DemonCharacter.award_exp), one stat at a time,
    with an undo for a typo."""
    c = character
    if c.current_demon_type is not None:
        hint(_DEMON_STATS_HINT.format(c.demon_type))
        return
    ui.label("When the DM awards experience, add it to the stat they name. Raising a stat by one costs "
             "its current value + 1 exp, and whatever's left over counts toward the next point.").style(
        "color: #888; font-size: 12px; margin-bottom: 8px;")
    undo = _exp_undo.setdefault(id(c), [])

    def add(stat: str, box) -> None:
        amount = box.value
        if amount is None or amount != int(amount) or amount < 1:
            ui.notify("Enter a whole number of exp, 1 or more.", type="warning")
            return
        attr = "max_health" if stat == "health" else stat
        before = (int(amount), c.exp_snapshot(stat))
        try:
            gained = c.award_exp(stat, int(amount))
        except ValueError as exc:
            ui.notify(str(exc), type="warning")
            return
        undo.append(before)
        name = t(stat)
        ui.notify(f"{name} +{int(amount)} exp" + (f": {name} went up {gained} to {getattr(c, attr)}!" if gained else ""),
                  type="positive")
        refresh()

    def undo_last() -> None:
        amount, snapshot = undo.pop()
        c.restore_exp(snapshot)
        stat = snapshot[0]
        ui.notify(f"Undid {t(stat)} +{amount} exp", type="info")
        refresh()

    if undo:
        amount, stat = undo[-1][0], undo[-1][1][0]
        ui.button(f"Undo {t(stat)} +{amount} exp", icon="undo", on_click=undo_last).classes("dnd-btn-ghost").style(
            "font-size: 12px; margin-bottom: 8px;")

    def row(stat: str) -> None:
        value, exp, needed = getattr(c, "max_health" if stat == "health" else stat), getattr(c, f"{stat}_exp"), \
            c.exp_needed(stat)
        with ui.element("div").style(
            "display: flex; align-items: center; gap: 8px; padding: 6px 0; border-bottom: 1px solid #111;"
        ):
            ui.label(t(stat)).style("color: white; font-size: 13px; width: 130px; flex-shrink: 0;")
            ui.label(str(value)).style("color: #cc2222; font-weight: bold; font-size: 13px; width: 40px;")
            with ui.element("div").classes("stat-bar").style("flex: 1; min-width: 80px;"):
                ui.element("div").classes("stat-bar-fill").style(f"width: {min(exp / needed, 1.0) * 100:.1f}%;")
            ui.label(f"{exp}/{needed} exp").style("color: #777; font-size: 11px; width: 80px; text-align: right;")
            box = ui.number(placeholder="exp", min=1, step=1, format="%d").style(
                "width: 90px; background: #1e1e1e; color: white;").props("dense outlined")
            box.on("keydown.enter", lambda stat=stat, box=box: add(stat, box))
            ui.button("Add", icon="add", on_click=lambda stat=stat, box=box: add(stat, box)).classes(
                "dnd-btn-ghost").style("font-size: 12px;")

    _group_label(t("battle_stats").upper())
    for stat in ("health", "strength", "defense", "speed", "technique", "support"):
        row(stat)
    _group_label(t("ability_scores").upper())
    for stat in ABILITY_SCORES:
        row(stat)


def _render_skills(character: DemonCharacter) -> None:
    """Every skill, with its total (ability bonus + proficiency + custom bonus), an editable rank
    (-1 = incompetent, 0 = untrained, ½ = half proficiency, 1 = proficient, 2 = expertise, ...) and an editable custom
    bonus (a feat, an item… — DemonCharacter.skill_bonuses)."""
    ui.label(f"Proficiency bonus: +{character.proficency_bonus} per rank (half proficiency adds half, rounded down). "
             "Bonus: a custom extra on top (a feat, an item…).").style(
        "color: #555; font-size: 11px; font-style: italic; margin-bottom: 6px;"
    )
    demon = character.current_demon_type is not None
    if demon:
        hint(_DEMON_STATS_HINT.format(character.demon_type))

    def set_rank(skill: str, value) -> None:
        # Assigning a fresh dict (rather than editing in place) is what triggers the autosave.
        character.proficencies = {**character.proficencies, skill: check_skill_rank(value or 0)}
        bonus_labels[skill].text = f"{character.get_skill_bonus(skill):+d}"

    def set_extra(skill: str, value) -> None:
        if value is None or value != int(value):
            return  # (mid-typing)
        character.skill_bonuses = {**character.skill_bonuses, skill: int(value)}  # fresh dict: autosaves
        bonus_labels[skill].text = f"{character.get_skill_bonus(skill):+d}"

    bonus_labels: dict[str, ui.label] = {}
    for skill in ALL_SKILLS:
        with ui.element("div").classes("dnd-card").style(
            "display: flex; align-items: center; gap: 10px; padding: 8px 14px; margin-bottom: 6px;"
        ):
            ui.label(skill).style("color: white; font-size: 13px; flex: 1;")
            ui.label(SKILL_ABILITIES[skill][:3].upper()).style("color: #666; font-size: 10px; width: 28px;")
            bonus_labels[skill] = ui.label(f"{character.get_skill_bonus(skill):+d}").style(
                "color: #cc2222; font-weight: bold; font-size: 13px; width: 32px; text-align: right;"
            )
            if demon:
                rank = character.proficencies[skill]
                ui.label(f"rank {skill_rank_text(rank)}" if rank else "").style("color: #666; font-size: 11px; width: 64px;")
                extra = character.skill_bonuses.get(skill, 0)
                ui.label(f"{extra:+d} bonus" if extra else "").style("color: #666; font-size: 11px; width: 64px;")
                continue
            ui.select(
                rank_options(character.proficencies[skill]), value=character.proficencies[skill],
                on_change=lambda e, skill=skill: set_rank(skill, e.value),
            ).style("width: 170px; background: #1e1e1e; color: white;").props("dense outlined").tooltip(
                "Rank: how many times the proficiency bonus it adds")
            ui.number(
                "bonus", value=character.skill_bonuses.get(skill, 0), step=1, format="%d",
                on_change=lambda e, skill=skill: set_extra(skill, e.value),
            ).style("width: 64px; background: #1e1e1e; color: white;").props("dense outlined").tooltip(
                f"A custom bonus added to {skill} on top of ability and proficiency"
            )


def _render_actions(character: DemonCharacter, refresh_tab) -> None:
    @ui.refreshable
    def forms_section() -> None:
        forms = [f for f in getattr(character, "known_forms", []) if isinstance(f, AttackForm)]
        if character.current_demon_type is not None:
            forms = character.attack_forms  # a Demon's two attacks come from its type, not known_forms
        ui.label("ATTACK FORMS").style(
            "color: #555; font-size: 10px; font-weight: bold; font-family: 'Cinzel', serif; margin-bottom: 6px;"
        )
        if not forms:
            ui.label(t("no_actions")).style("color: #555; font-style: italic; font-size: 12px;")
        for f in forms:
            with ui.element("div").classes("dnd-card").style("padding: 12px 14px; margin-bottom: 8px;"):
                ui.label(f.name + (" (melee)" if f.is_melee and not f.is_traversal else "")
                         + (" — always has it" if is_innate_for(f, character.species) else "")).style(
                    "color: white; font-size: 14px; font-weight: bold;"
                )
                ui.label(f.description).style("color: #888; font-size: 12px; margin-top: 4px;")
                with ui.row().style("gap: 12px; flex-wrap: wrap; margin-top: 6px;"):
                    if f.is_traversal:
                        badges = ["traversal — for getting around the map, not for attacking", traversal_effects(f)]
                    else:
                        badges = [
                            *([f"{f.type.lower()} form"] if hasattr(f, "type") else []),
                            *([f"always {f.element}"] if f.element else []),
                            f"range {f.range}", f"+{f.bonus}", f"dmg ×{f.damage_multiplier}",
                            *([f"×{f.melee_damage_multiplier} up close"] if f.melee_damage_multiplier != 1 else []),
                            f"heal ×{f.heal_multiplier}", f"{f.cost} attack(s)",
                        ]
                    for badge in badges:
                        ui.label(badge).style("color: #aaa; font-size: 11px;")
        _form_picker(character, forms_section.refresh)
        _traversal_picker(character, forms_section.refresh)
        _demon_type_picker(character, refresh_tab)  # a demon's type changes its elements and Actions too

    forms_section()
    _element_picker(character)
    _shapeshift_picker(character)

    actions_editor(character)  # desktop/actions_editor.py: honours the DM's lock


def _element_picker(character: DemonCharacter) -> None:
    """Toggleable list of every element besides BASIC (always available, never a
    weakness — nothing to "know") so a DM can actually set which ones a character
    can imbue an attack with, instead of only ever seeing a read-only list."""
    small_heading("KNOWN ELEMENTS")
    species = character.species_data
    if character.current_demon_type is not None:
        hint(f"A demon knows its type's elements ({character.demon_type}): they're set in its file in demons/.")
        with ui.row().style("gap: 8px; flex-wrap: wrap;"):
            for element in character.known_elements:
                chip(element, active=True, on_click=lambda: None)
        if not character.known_elements:
            hint("None.")
        if character.element_affinities:
            hint("Affinities: " + ", ".join(f"{e} {a}" for e, a in character.element_affinities.items()) + ".")
        return
    if species and species.innate_elements:
        hint(f"A {species.name} knows every element.")
    elif species:
        hint(f"Tap an element to toggle whether this character knows it. A {species.name} can know at most "
             f"{species.max_elements}.")
    else:
        hint("Tap an element to toggle whether this character knows it.")

    @ui.refreshable
    def chips() -> None:
        known = set(getattr(character, "known_elements", []))
        with ui.row().style("gap: 8px; flex-wrap: wrap;"):
            for element in KNOWABLE_ELEMENTS:
                def toggle(element=element, is_known=element in known) -> None:
                    if species and species.innate_elements:
                        return  # e.g. a Dragonborn always knows every element
                    wanted = [e for e in character.known_elements if e != element]
                    if not is_known:
                        wanted.append(element)
                    try:
                        character.set_known_elements(wanted)  # checks the species' rules; assigning saves
                    except ValueError as exc:
                        ui.notify(str(exc), type="warning")
                    chips.refresh()

                chip(element, active=element in known, on_click=toggle)

    chips()


def _form_picker(character: DemonCharacter, refresh_forms) -> None:
    """For species whose forms come from a constant table (core/species.py): tap a form to add or
    remove it. A Necrowitch is held to its weapon limit (one per 25 Strength, max 8)."""
    species = character.species_data
    if not (species and species.form_pool):
        return
    small_heading("KNOWN WEAPONS" if species.form_pool == "weapons" else "KNOWN FORMS")
    limit = character.form_limit
    owned = {f.name for f in character.known_forms}
    if limit is None:
        hint("Tap a form to add or remove it.")
    else:
        over = f" — over the limit by {len(owned) - limit}; remove some to add others" if len(owned) > limit else ""
        hint(f"A {species.name} with {character.strength} strength can have {limit} "
             f"(one per 25 strength, at most 8) — has {len(owned)}{over}.")
    with ui.row().style("gap: 8px; flex-wrap: wrap;"):
        for name, pool_form in available_forms(species.form_pool, species.name).items():
            def toggle(name=name, has=name in owned) -> None:
                try:
                    character.forget_form(name) if has else character.learn_form(name)
                except ValueError as exc:
                    ui.notify(str(exc), type="warning")
                refresh_forms()

            chip(name, active=name in owned, on_click=toggle, tooltip=form_tooltip(pool_form))


def _demon_type_picker(character: DemonCharacter, refresh_tab) -> None:
    """Demons only: which demon type it is (core/demons.py), which decides its two attacks, size,
    stats and Actions."""
    species = character.species_data
    if not (species and species.uses_demon_types):
        return
    small_heading("DEMON TYPE")
    hint(f"A {species.name}'s only attacks are its type's light one (uses 1 attack) and strong one (uses 2"
         f"{'' if character.attack_limit >= 2 else ' — with 1 attack per turn it can never use it'}). "
         f"Hover over a type to see its attacks.")
    if character.demon_type and character.current_demon_type is None:
        hint(f"{character.demon_type!r} isn't a demon type any more: it has no attacks until you pick one.")
    with ui.row().style("gap: 8px; flex-wrap: wrap;"):
        for name, demon_type in DEMON_TYPES.items():
            def pick(name=name) -> None:
                character.set_demon_type(name)
                refresh_tab()

            chip(name, active=character.demon_type == name, on_click=pick,
                 tooltip=f"{demon_type.description} {demon_type_summary(demon_type, sep="; ")}".strip())
    current = character.current_demon_type
    if current is not None:
        hint(f"{current.description} Body: {size_text(current)} (tiles across x tiles long x meters tall).".strip())


def _traversal_picker(character: DemonCharacter, refresh_forms) -> None:
    """Which traversal form the character is currently in (if it has any). In battle this can only
    change once per turn — see Battle.switch_traversal_form."""
    forms = character.traversal_forms
    if not forms:
        return
    small_heading("CURRENT TRAVERSAL FORM")
    hint("The form used for getting around the map. In a battle it can be changed once per turn.")
    with ui.row().style("gap: 8px; flex-wrap: wrap;"):
        for name in [None, *(f.name for f in forms)]:
            def pick(name=name) -> None:
                character.set_traversal_form(name)
                refresh_forms()

            chip(name or "None", active=character.traversal_form == name, on_click=pick)


def _shapeshift_picker(character: DemonCharacter) -> None:
    """Skinwalkers only: the shapeshift forms gained from kills (one per species — see
    core.shapeshifts.SHAPESHIFT_POOL), and which one it's in. Kills in a battle are recorded
    automatically; this is for one made out of battle, or a correction."""
    species = character.species_data
    if not (species and species.collects_shapeshifts):
        return

    @ui.refreshable
    def section() -> None:
        small_heading("SHAPESHIFT FORMS")
        hint("Gained by killing something; one form per species — the first one stays. Tap one to remove it.")
        with ui.row().style("gap: 8px; flex-wrap: wrap;"):
            if not character.shapeshift_forms:
                ui.label("None yet.").style("color: #555; font-style: italic; font-size: 12px;")
            for name in character.shapeshift_forms:
                shape = SHAPESHIFT_POOL.get(name)

                def remove(name=name) -> None:
                    character.forget_shapeshift(name)
                    section.refresh()

                chip(name, active=True, on_click=remove,
                     tooltip=shapeshift_summary(shape) if shape else "not in the shapeshift list any more")

        missing = {name: f"{name} ({shape.kind}, {size_text(shape)})"
                   for name, shape in SHAPESHIFT_POOL.items() if name not in character.shapeshift_forms}

        def add(e) -> None:
            if e.value:
                character.learn_shapeshift(e.value)
                section.refresh()

        ui.select(missing, label="Add a shapeshift…", with_input=True, on_change=add).style(
            "min-width: 280px; background: #1e1e1e; color: white; margin-top: 6px;"
        ).props("dense outlined")

        usable = [name for name in character.shapeshift_forms if name in SHAPESHIFT_POOL]
        if usable:
            small_heading("CURRENT SHAPE")
            hint("The shape it's in. In a battle it can be changed once per turn.")
            with ui.row().style("gap: 8px; flex-wrap: wrap;"):
                for name in [None, *usable]:
                    def pick(name=name) -> None:
                        character.set_shapeshift(name)
                        section.refresh()

                    chip(name or "Own body", active=character.shapeshift == name, on_click=pick)

    section()


def _render_locker(character: DemonCharacter) -> None:
    with ui.element("div").classes("dnd-card").style(
        "display: flex; align-items: center; gap: 10px; padding: 10px 14px; margin-bottom: 12px;"
        "width: 100%; max-width: 420px; box-sizing: border-box;"
    ):
        ui.icon("payments").style("color: #cc2222; font-size: 20px;")
        ui.label("Credits").style("color: white; font-size: 13px; font-weight: bold; flex: 1;")
        ui.label(f"{character.credits}¢").style("color: #cc2222; font-size: 16px; font-weight: bold;")
    items = [i for i in getattr(character, "locker", []) if isinstance(i, Item)]
    if not items:
        ui.label(t("empty_locker")).style("color: #555; font-style: italic;")
        return
    for item in items:
        with ui.element("div").classes("dnd-card").style(
            "display: flex; align-items: center; padding: 10px 14px; margin-bottom: 8px;"
        ):
            with ui.column().style("gap: 2px; flex: 1;"):
                ui.label(item.name).style("color: white; font-size: 13px; font-weight: bold;")
                ui.label(item.description).style("color: #888; font-size: 11px;")
            ui.label(f"{item.value}¢").style("color: #aaa; font-size: 12px;")
