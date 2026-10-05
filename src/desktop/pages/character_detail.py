from nicegui import ui

import desktop.state as state
from core.constants import ABILITY_SCORES, ALL_ELEMENTS, ALL_SKILLS, SKILL_ABILITIES
from core.i18n import options, t
from core.models import DemonCharacter, Action, AttackForm, Item
from core.store import save_characters

_DETAIL_TABS = ["overview", "stats", "skills", "actions", "locker"]


def character_detail_view() -> None:
    ui.query("body").style("margin: 0;")

    character: DemonCharacter = state.selected_character
    if character is None:
        ui.label(t("no_character_selected")).style("color: #888; padding: 32px;")
        ui.button(t("back"), on_click=lambda: ui.navigate.to("/characters")).classes("dnd-btn")
        return

    lang = options.get("language", "English")
    keys = list(character.names.keys())
    char_name = character.names.get(lang, character.names[keys[0]] if keys else "—")

    if state.page_subroute not in _DETAIL_TABS:
        state.page_subroute = "overview"

    # ── Lock helpers ──────────────────────────────────────────────────────────────

    def get_locked() -> list:
        return list(getattr(character, "locked_tabs", []))

    def is_locked(tab: str) -> bool:
        return tab in get_locked()

    def toggle_lock(tab: str) -> None:
        locked = get_locked()
        if tab in locked:
            locked.remove(tab)
        else:
            locked.append(tab)
        object.__setattr__(character, "locked_tabs", locked)
        save_characters()
        # Re-render the tab bar
        tab_bar_ref.refresh()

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

    # ── Tab bar ───────────────────────────────────────────────────────────────────

    @ui.refreshable
    def tab_bar_ref() -> None:
        with ui.row().style(
            "padding: 0 12px 8px; gap: 6px; border-bottom: 1px solid #2a2a2a;"
            "overflow-x: auto; flex-wrap: nowrap;"
        ):
            for tab in _DETAIL_TABS:
                _make_tab(tab, state.page_subroute, is_locked, toggle_lock, select_tab)

    tab_bar_ref()

    # ── Tab content panel ─────────────────────────────────────────────────────────

    @ui.refreshable
    def content_ref() -> None:
        _render_content(state.page_subroute, character)

    with ui.scroll_area().style("flex: 1; padding: 16px 16px;"):
        content_ref()


def _make_tab(tab: str, active: str, is_locked_fn, toggle_lock_fn, select_tab_fn) -> None:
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
        elif is_active:
            icon_label = "lock_open"
            ui.button(icon=icon_label, on_click=lambda t=tab: toggle_lock_fn(t)).props(
                "flat round dense"
            ).style("color: #888; font-size: 14px; width: 20px; height: 20px;").tooltip(
                t("lock_tab")
            )


def _render_content(active: str, character: DemonCharacter) -> None:
    match active:
        case "stats":
            _render_stats(character)
        case "skills":
            _render_skills(character)
        case "actions":
            _render_actions(character)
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


def _stat_row(label: str, value: int, exp: int, current: int | None = None) -> None:
    progress = min(exp / value, 1.0) if value > 0 else 0.0
    val_text = f"{current}/{value}" if current is not None else str(value)

    with ui.element("div").style(
        "display: flex; align-items: center; gap: 8px;"
        "padding: 6px 0; border-bottom: 1px solid #111;"
    ):
        ui.label(label).style("color: white; font-size: 13px; width: 130px; flex-shrink: 0;")
        ui.label(val_text).style("color: #cc2222; font-weight: bold; font-size: 13px; width: 52px;")
        with ui.element("div").classes("stat-bar").style("flex: 1;"):
            ui.element("div").classes("stat-bar-fill").style(f"width: {progress*100:.1f}%;")
        ui.label(f"{exp}/{value}").style("color: #555; font-size: 10px; width: 60px; text-align: right;")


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
            ui.number(
                "CPU difficulty", value=character.CPU_diff, min=1, step=1,
                on_change=lambda e: setattr(character, "CPU_diff", max(1, int(e.value or 1))),
            ).style("width: 140px; background: #1e1e1e; color: white; margin-top: 6px;").props("dense outlined")
        if not character.ally:
            ui.checkbox(
                "Health bar visible in battle", value=character.veins_shown,
                on_change=lambda e: setattr(character, "veins_shown", bool(e.value)),
            ).style("color: white; margin-bottom: 8px;")

    _section(t("species"),    getattr(character, "species", ""))
    _section(t("background"), getattr(character, "background", ""))
    _section(t("appearance"), getattr(character, "appearance", ""))
    _attack_limit_editor(character)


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


def _render_stats(character: DemonCharacter) -> None:
    c = character
    _group_label(t("battle_stats").upper())
    _stat_row(t("health"),       c.max_health,   c.health_exp,       current=c.health)
    _stat_row(t("strength"),     c.strength,     c.strength_exp)
    _stat_row(t("defense"),      c.defense,      c.defense_exp)
    _stat_row(t("speed"),        c.speed,        c.speed_exp)
    _stat_row(t("technique"),    c.technique,    c.technique_exp)
    _stat_row(t("support"),      c.support,      c.support_exp)
    _group_label(t("ability_scores").upper())
    for stat in ABILITY_SCORES:
        _stat_row(t(stat), getattr(c, stat), getattr(c, f"{stat}_exp"))


def _render_skills(character: DemonCharacter) -> None:
    """Every skill, with its ability's bonus plus proficiency, and an editable rank (0 =
    untrained, 1 = proficient, 2 = expertise, ...)."""
    ui.label(f"Proficiency bonus: +{character.proficency_bonus} per rank").style(
        "color: #555; font-size: 11px; font-style: italic; margin-bottom: 6px;"
    )

    def set_rank(skill: str, value) -> None:
        # Assigning a fresh dict (rather than editing in place) is what triggers the autosave.
        character.proficencies = {**character.proficencies, skill: int(value or 0)}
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
            ui.number(
                value=character.proficencies[skill], min=0, step=1,
                on_change=lambda e, skill=skill: set_rank(skill, e.value),
            ).style("width: 64px; background: #1e1e1e; color: white;").props("dense outlined").tooltip("Rank")


def _render_actions(character: DemonCharacter) -> None:
    forms = [f for f in getattr(character, "known_forms", []) if isinstance(f, AttackForm)]
    actions = [a for a in getattr(character, "actions", []) if isinstance(a, Action)]

    ui.label("ATTACK FORMS").style(
        "color: #555; font-size: 10px; font-weight: bold; font-family: 'Cinzel', serif; margin-bottom: 6px;"
    )
    if not forms:
        ui.label(t("no_actions")).style("color: #555; font-style: italic; font-size: 12px;")
    for f in forms:
        with ui.element("div").classes("dnd-card").style("padding: 12px 14px; margin-bottom: 8px;"):
            ui.label(f.name + (" (melee)" if f.is_melee else "")).style(
                "color: white; font-size: 14px; font-weight: bold;"
            )
            ui.label(f.description).style("color: #888; font-size: 12px; margin-top: 4px;")
            with ui.row().style("gap: 12px; flex-wrap: wrap; margin-top: 6px;"):
                for badge in [
                    f"range {f.range}", f"+{f.bonus}", f"dmg ×{f.damage_multiplier}",
                    f"heal ×{f.heal_multiplier}", f"{f.cost} attack(s)",
                ]:
                    ui.label(badge).style("color: #aaa; font-size: 11px;")

    _element_picker(character)

    ui.label("ACTIONS").style(
        "color: #555; font-size: 10px; font-weight: bold; font-family: 'Cinzel', serif;"
        "margin: 16px 0 6px;"
    )
    if not actions:
        ui.label(t("no_actions")).style("color: #555; font-style: italic; font-size: 12px;")
    for a in actions:
        with ui.element("div").classes("dnd-card").style("padding: 12px 14px; margin-bottom: 8px;"):
            ui.label(a.name).style("color: white; font-size: 14px; font-weight: bold;")
            if a.description:
                ui.label(a.description).style("color: #888; font-size: 12px; margin-top: 4px;")
            with ui.row().style("gap: 12px; flex-wrap: wrap; margin-top: 6px;"):
                for badge in [
                    f"{a.hits} hit(s)", f"dmg ×{a.damage_multiplier}", f"heal ×{a.heal_multiplier}",
                    f"{a.cost} AP", f"{a.attacks} attack(s)", f"{a.targets} target(s)", f"range {a.range}",
                    *([f"elements: {', '.join(a.available_elements)}"] if a.available_elements else []),
                    *([f"ailments: {', '.join(x[0] for x in a.ailments)}"] if a.ailments else []),
                    *([f"pushes self {a.self_move[0]} {a.self_move[1]}"] if a.self_move else []),
                    *([f"pushes target {a.target_move[0]} {a.target_move[1]}"] if a.target_move else []),
                ]:
                    ui.label(badge).style("color: #aaa; font-size: 11px;")


def _element_picker(character: DemonCharacter) -> None:
    """Toggleable list of every element besides BASIC (always available, never a
    weakness — nothing to "know") so a DM can actually set which ones a character
    can imbue an attack with, instead of only ever seeing a read-only list."""
    ui.label("KNOWN ELEMENTS").style(
        "color: #555; font-size: 10px; font-weight: bold; font-family: 'Cinzel', serif;"
        "margin: 16px 0 2px;"
    )
    ui.label("Tap an element to toggle whether this character knows it.").style(
        "color: #555; font-size: 11px; font-style: italic; margin-bottom: 6px;"
    )

    @ui.refreshable
    def chips() -> None:
        known = set(getattr(character, "known_elements", []))
        with ui.row().style("gap: 8px; flex-wrap: wrap;"):
            for element in ALL_ELEMENTS:
                if element == "BASIC":
                    continue
                is_known = element in known

                def toggle(element=element, is_known=is_known) -> None:
                    known_list = list(getattr(character, "known_elements", []))
                    if is_known:
                        known_list.remove(element)
                    else:
                        known_list.append(element)
                    character.known_elements = known_list  # normal assignment -> saves
                    chips.refresh()

                style = "padding: 4px 10px; font-size: 12px; cursor: pointer; border-radius: 6px;"
                style += (
                    "background: #2a0000; border: 1px solid #cc2222; color: white;"
                    if is_known else
                    "background: #111111; border: 1px solid #333; color: #666;"
                )
                ui.label(element).style(style).on("click", toggle)

    chips()


def _render_locker(character: DemonCharacter) -> None:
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
