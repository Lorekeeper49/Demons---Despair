"""A character's attack forms, and changing its own ones: create a custom weapon form (or its own version of
one that's built in), import one from JSON, edit, remove. Used by the character sheet, where the DM's
`actions_locked` keeps the player from changing them, and by the DM Operator, which always can."""
from nicegui import ui

from core.attack_forms import AttackForm, innate_form, is_custom_form
from core.characters import add_forms_from_files
from core.constants import ALL_ELEMENTS
from core.describe import traversal_effects
from core.i18n import t
from core.models import DemonCharacter
from desktop.action_creator import pick_and_import
from desktop.species_ui import hint

_FIELD = "background: #1e1e1e; color: white;"
_LOCKED_TEXT = "The DM has locked changes to this character's attack forms and Actions."


def form_badges(f) -> list[str]:
    if f.is_traversal:
        return ["traversal — for getting around the map, not for attacking", traversal_effects(f)]
    return [
        *([f"{f.type.lower()} form"] if hasattr(f, "type") else []),
        *([f"always {f.element}"] if f.element else []),
        f"range {f.range}", f"{f.bonus:+d} to hit", f"dmg ×{f.damage_multiplier}",
        *([f"×{f.melee_damage_multiplier} up close"] if f.melee_damage_multiplier != 1 else []),
        f"heal ×{f.heal_multiplier}", f"{f.cost} attack(s)",
    ]


def forms_editor(character: DemonCharacter, refresh, *, dm: bool = False) -> None:
    """The ATTACK FORMS section. `refresh` redraws it; `dm`: the DM's own copy, which ignores the lock."""
    is_demon = bool(character.species_data and character.species_data.uses_demon_types)

    def guarded(change):
        def run() -> None:  # (checked on every click: the DM may lock it while the sheet is open)
            if not dm and character.actions_locked:
                ui.notify(_LOCKED_TEXT, type="warning")
                refresh()
                return
            change()
        return run

    # A Demon's come from its type, not known_forms.
    forms = character.attack_forms if is_demon else [f for f in character.known_forms if isinstance(f, AttackForm)]
    can_change = not is_demon and (dm or not character.actions_locked)
    ui.label("ATTACK FORMS").style(
        "color: #555; font-size: 10px; font-weight: bold; font-family: 'Cinzel', serif; margin-bottom: 6px;")
    if not forms:
        ui.label(t("no_actions")).style("color: #555; font-style: italic; font-size: 12px;")
    for f in forms:
        built_in = innate_form(f.name, character.species) is not None
        custom = not is_demon and is_custom_form(f)
        with ui.element("div").classes("dnd-card").style("padding: 12px 14px; margin-bottom: 8px;"):
            with ui.row().classes("w-full items-center").style("gap: 8px; flex-wrap: nowrap;"):
                ui.label(f.name + (" (melee)" if f.is_melee and not f.is_traversal else "")).style(
                    "color: white; font-size: 14px; font-weight: bold;")
                if built_in and not custom:
                    ui.label("built in").style("color: #666; font-size: 11px;")
                if custom:
                    ui.label("own version" if built_in else "custom").style(
                        "color: #cc2222; font-size: 10px; border: 1px solid #cc2222; border-radius: 4px; padding: 0 6px;")
                ui.element("div").style("flex: 1;")
                if can_change and not hasattr(f, "type") and (custom or built_in):
                    ui.button(icon="edit", on_click=guarded(lambda f=f: open_form_creator(character, refresh, f))).props(
                        "flat round dense").style("color: #888;").tooltip(
                        "Edit this form" if custom else "Give this character its own version of it")
                if can_change and custom:
                    ui.button(icon="undo" if built_in else "delete", on_click=guarded(
                        lambda f=f: (character.forget_form(f.name), refresh()))).props("flat round dense").style(
                        "color: #888;").tooltip("Back to the ordinary one" if built_in else "Remove this form")
            if f.description:
                ui.label(f.description).style("color: #888; font-size: 12px; margin-top: 4px;")
            with ui.row().style("gap: 12px; flex-wrap: wrap; margin-top: 6px;"):
                for badge in form_badges(f):
                    ui.label(badge).style("color: #aaa; font-size: 11px;")
    if can_change:
        with ui.row().style("gap: 8px; flex-wrap: wrap; margin: 4px 0;"):
            ui.button("Create a weapon form", icon="add",
                      on_click=guarded(lambda: open_form_creator(character, refresh))).classes(
                "dnd-btn-ghost").style("font-size: 12px;")
            ui.button("Import form JSON", icon="upload", on_click=guarded(lambda: pick_and_import(
                "Import form JSON", lambda paths: add_forms_from_files(character, paths), refresh))).classes(
                "dnd-btn-ghost").style("font-size: 12px;").tooltip(
                "A .json file with a form's fields (like a file in forms/), or a list of them")
    elif not is_demon:
        hint(_LOCKED_TEXT)


def open_form_creator(character, on_saved, existing: AttackForm = None) -> None:
    """Every field of an attack form, saved onto `character` as its own. `existing`: the form to edit; for
    one that's built in, saving makes this character's own version of it."""
    data = {"name": "", "description": "", "range": 1, "bonus": 0, "damage_multiplier": 1.0, "heal_multiplier": 1.0,
            "cost": 1, "element": None, "melee_damage_multiplier": 1.0}
    if existing:
        data = {key: getattr(existing, key) for key in data}
    editing = existing is not None and is_custom_form(existing)

    def set_key(key):
        return lambda e: data.__setitem__(key, e.value)

    with ui.dialog().props("persistent") as dialog, ui.card().style(
        "background: #111111; border: 1px solid #333; width: 560px; max-width: 95vw; padding: 20px;"
    ):
        ui.label("Edit weapon form" if existing else "Create a weapon form").classes("cinzel text-red-accent").style(
            "font-size: 18px; font-weight: bold;")
        who = character.names.get("English") or "this character"
        hint(f"Only {who} gets it. Give it the name of a form that's built in to make {who}'s own version of that one.")
        name = ui.input("Name", value=data["name"], on_change=set_key("name")).style(
            _FIELD + "width: 100%;").props("dense outlined")
        if existing and not editing:
            name.disable()  # (it's their version of this one; another name is what Create is for)
        ui.textarea("Description", value=data["description"], on_change=set_key("description")).style(
            _FIELD + "width: 100%;").props("dense outlined autogrow stack-label")
        with ui.row().style("gap: 8px; flex-wrap: wrap;"):
            for key, label, step, least, tip in (
                ("range", "Range", 1, 1, "Tiles it reaches (1 = melee)"),
                ("cost", "Attacks", 1, 1, "How many of the turn's attacks one use spends"),
                ("bonus", "To-hit bonus", 1, None, "Added to the d20 roll to hit; can be negative"),
                ("damage_multiplier", "Damage ×", 0.05, None, "× Strength × d100/100; negative heals the enemy"),
                ("heal_multiplier", "Heal ×", 0.05, None, "× Support × d100/100, on a teammate; negative hurts them"),
                ("melee_damage_multiplier", "Up close ×", 0.05, 0,
                 "Extra damage multiplier within 1 tile (Tactics only; 1 = none)"),
            ):
                ui.number(label, value=data[key], step=step, min=least, on_change=set_key(key)).style(
                    _FIELD + "width: 160px;").props("dense outlined").tooltip(tip)
            ui.select({"": "Any (imbue it as usual)", **{e: e for e in ALL_ELEMENTS if e != "BASIC"}},
                      value=data["element"] or "", label="Always this element",
                      on_change=lambda e: data.__setitem__("element", e.value or None)).style(
                _FIELD + "width: 240px;").props("dense outlined").tooltip(
                "A form with its own element always hits with it, for no action points")

        def save() -> None:
            try:
                form = character.add_custom_form(data, replacing=existing.name if editing else None)
            except (ValueError, TypeError) as exc:
                ui.notify(str(exc), type="warning", multi_line=True)
                return
            dialog.close()
            ui.notify(f"Saved {form.name}", type="positive")
            on_saved()

        with ui.row().style("gap: 8px; justify-content: flex-end; width: 100%; margin-top: 12px;"):
            ui.button("Cancel", on_click=dialog.close).classes("dnd-btn-ghost").style("color: #888;")
            ui.button("Save form", icon="check", on_click=save).classes("dnd-btn-ghost")
    dialog.open()
