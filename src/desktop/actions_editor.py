"""A character's Actions, and every way to change them: the ready-made ones its species can equip
(tap to add or remove), its own (create in the Action creator, import from JSON, edit, remove). Used by
the character sheet, where the player is locked out while the DM has set `actions_locked`, and by the DM
Operator screen, which always can (DemonCharacter.set_actions_locked is the DM's power, never the
player's)."""
from nicegui import ui

from core.describe import action_badges
from core.i18n import t
from core.models import Action, DemonCharacter
from desktop.action_creator import import_action_files, open_action_creator
from desktop.species_ui import chip, hint, small_heading

_LOCKED_TEXT = "The DM has locked changes to this character's Actions."


def actions_editor(character: DemonCharacter, *, dm: bool = False) -> None:
    """The ACTIONS section. `dm`: the DM's own copy, which ignores the lock."""

    def locked() -> bool:
        # Read on every click too, not just when drawn: the DM may lock it while the sheet is open.
        return not dm and character.actions_locked

    def guarded(change):
        def run() -> None:  # no parameters, so NiceGUI passes no event in (it would land in a default)
            if locked():
                ui.notify(_LOCKED_TEXT, type="warning")
                section.refresh()
                return
            change()
        return run

    @ui.refreshable
    def section() -> None:
        actions = [a for a in getattr(character, "actions", []) if isinstance(a, Action)]
        with ui.row().classes("items-center").style("gap: 6px; margin: 16px 0 6px;"):
            ui.label("ACTIONS").style(
                "color: #555; font-size: 10px; font-weight: bold; font-family: 'Cinzel', serif;")
            if locked():
                ui.icon("lock").style("color: #555; font-size: 14px;").tooltip(_LOCKED_TEXT)
        is_demon = character.current_demon_type is not None
        read_only = is_demon or locked()
        if not actions:
            ui.label(t("no_actions")).style("color: #555; font-style: italic; font-size: 12px;")
        for a in actions:
            custom = not is_demon and character.is_custom_action(a)
            with ui.element("div").classes("dnd-card").style("padding: 12px 14px; margin-bottom: 8px;"):
                with ui.row().classes("w-full items-center").style("gap: 8px; flex-wrap: nowrap;"):
                    ui.label(a.name).style("color: white; font-size: 14px; font-weight: bold; flex: 1;")
                    if custom:
                        ui.label("custom").style(
                            "color: #cc2222; font-size: 10px; border: 1px solid #cc2222; border-radius: 4px;"
                            "padding: 0 6px;"
                        ).tooltip("This character's own Action (made in the Action creator or imported)")
                    if custom and not read_only:
                        edit = guarded(lambda a=a: open_action_creator(character, section.refresh, existing=a))
                        remove = guarded(lambda a=a: (character.forget_action(a.name), section.refresh()))
                        ui.button(icon="edit", on_click=edit).props("flat round dense").style(
                            "color: #888;").tooltip("Edit this Action")
                        ui.button(icon="delete", on_click=remove).props("flat round dense").style(
                            "color: #888;").tooltip("Remove this Action")
                if a.description:
                    ui.label(a.description).style("color: #888; font-size: 12px; margin-top: 4px;")
                with ui.row().style("gap: 12px; flex-wrap: wrap; margin-top: 6px;"):
                    for badge in action_badges(a):
                        ui.label(badge).style("color: #aaa; font-size: 11px;")

        if is_demon:
            hint(f"A demon has its type's Actions ({character.demon_type}): they're set in its file in demons/.")
            return
        if locked():
            hint(_LOCKED_TEXT + " Ask them when you learn a new one.")
            return
        with ui.row().style("gap: 8px; flex-wrap: wrap; margin: 4px 0 4px;"):
            ui.button("Create an Action", icon="add",
                      on_click=guarded(lambda: open_action_creator(character, section.refresh))).classes(
                "dnd-btn-ghost").style("font-size: 12px;")
            ui.button("Import Action JSON", icon="upload",
                      on_click=guarded(lambda: import_action_files(character, section.refresh))).classes(
                "dnd-btn-ghost").style("font-size: 12px;").tooltip(
                "A .json file with an Action's fields (like a file in actions/), or a list of them")
        pool = character.equippable_actions()
        if not pool:
            return
        small_heading("ADD AN ACTION")
        hint("Tap an action to add or remove it. A multi-hit one can use a different element on each hit: "
             "the first element is free, each other different one costs 1 more AP.")
        owned = {a.name for a in actions}
        with ui.row().style("gap: 8px; flex-wrap: wrap;"):
            for name, pool_action in pool.items():
                def toggle(name=name, has=name in owned) -> None:
                    try:
                        character.forget_action(name) if has else character.learn_action(name)
                    except ValueError as exc:
                        ui.notify(str(exc), type="warning")
                    section.refresh()

                chip(name, active=name in owned, on_click=guarded(toggle), tooltip=", ".join(action_badges(pool_action)))

    section()
