"""A character's own Actions on the desktop sheet: the Action creator dialog (make one, or edit one it
made) and importing one from a JSON file (the same fields as a file in actions/, one Action or a list
of them). Either way the dictionary is copied onto the character by DemonCharacter.add_custom_action,
like an Action written out in a demon type's file: it isn't added to actions/ or to anyone else."""
from nicegui import ui

from core.actions import ACTION_ELEMENTS, AREAS, MOVE_DIRECTIONS, Action, action_to_dict
from core.ailments import ALL_AILMENTS
from core.characters import add_actions_from_files
from desktop.species_ui import chip, hint, small_heading

_FIELD = "background: #1e1e1e; color: white;"
_NO_AREA = "none"


def _blank() -> dict:
    return {"name": "", "description": "", "cost": 1, "attacks": 1, "hits": 1, "targets": 1, "range": 1, "bonus": 0,
            "damage_multiplier": 1.0, "heal_multiplier": 1.0, "available_elements": [],
            "inflict_ailments": [], "cure_ailments": [], "self_move": None, "target_move": None,
            "requires_form": None, "end_form": None, "area": None, "radius": None}


def _hits_text(hits) -> str:
    return "ALL" if hits == "ALL" else ", ".join(str(h) for h in hits)


def _parse_hits(text: str):
    """ "ALL" (or empty) → "ALL"; "0, 2" → [0, 2]. A ValueError for anything else."""
    text = (text or "").strip()
    if not text or text.upper() == "ALL":
        return "ALL"
    try:
        return [int(part) for part in text.replace(" ", "").split(",") if part]
    except ValueError:
        raise ValueError(f'which hits must be "ALL" or hit numbers like "0, 1", not {text!r}') from None


def open_action_creator(character, on_saved, existing: Action = None) -> None:
    """The Action creator: every field of an Action, saved onto `character` as one of its own. With
    `existing` (one of its custom Actions) it edits that one instead."""
    data = action_to_dict(existing) if existing else _blank()
    # The editable copy of each move as [distance, direction] (distance 0 = none) and each ailment's
    # hits as text, turned back into the Action's shape on saving.
    moves = {key: list(data[key]) if data[key] else [0, "forward"] for key in ("self_move", "target_move")}
    ailments = [[name, chance, _hits_text(hits)] for name, chance, hits in data["inflict_ailments"]]
    forms = character.possible_form_names()

    def set_key(key, cast=None):
        def handler(e) -> None:
            value = e.value
            if cast is not None:
                try:
                    value = cast(value)
                except (TypeError, ValueError):
                    return  # a half-typed number: keep the last good value
            data[key] = value
        return handler

    def number(label: str, key: str, *, step=1, minimum=None, cast=int, width=92, tip=None):
        field = ui.number(label, value=data[key], step=step, min=minimum, on_change=set_key(key, cast)).style(
            _FIELD + f"width: {width}px;").props("dense outlined")
        if tip:
            field.tooltip(tip)

    with ui.dialog().props("persistent") as dialog, ui.card().style(
        "background: #111111; border: 1px solid #333; width: 640px; max-width: 95vw; padding: 20px;"
    ):
        ui.label("Edit Action" if existing else "Create an Action").classes("cinzel text-red-accent").style(
            "font-size: 18px; font-weight: bold;")
        hint(f"Only {character.names.get('English') or 'this character'} gets it. Every field works like a file "
             "in actions/ (see actions/template/how actions work.txt).")

        ui.input("Name", value=data["name"], on_change=set_key("name")).style(_FIELD + "width: 100%;").props(
            "dense outlined")
        ui.textarea("Description", value=data["description"], on_change=set_key("description")).style(
            _FIELD + "width: 100%;").props("dense outlined autogrow stack-label")

        small_heading("COST AND SHAPE")
        with ui.row().style("gap: 8px; flex-wrap: wrap;"):
            number("AP cost", "cost", minimum=1, tip="Action points it costs (at least 1)")
            number("Attacks", "attacks", minimum=1, tip="How many of the turn's attacks it uses")
            number("Hits", "hits", minimum=1, tip="Hits on each target, each rolled on its own")
            number("Targets", "targets", minimum=1, tip="How many targets you pick (ignored by an area)")
            number("Range", "range", minimum=1, tip="Tiles it reaches (1 = next to you)")
            number("To-hit bonus", "bonus", tip="Added to each hit's d20 roll (the only bonus it gets; can be negative)")
        with ui.row().style("gap: 8px; flex-wrap: wrap;"):
            number("Damage ×", "damage_multiplier", step=0.1, cast=float, width=110,
                   tip="× Strength × d100/100 per hit to an enemy; negative heals the enemy, 0 = none")
            number("Heal ×", "heal_multiplier", step=0.1, cast=float, width=110,
                   tip="× Support × d100/100 per hit to a teammate; negative hurts the teammate, 0 = none")

        small_heading("ELEMENTS (AT LEAST ONE)")

        @ui.refreshable
        def elements() -> None:
            with ui.row().style("gap: 6px; flex-wrap: wrap;"):
                for element in ACTION_ELEMENTS:
                    def toggle(element=element) -> None:
                        chosen = data["available_elements"]
                        data["available_elements"] = ([e for e in chosen if e != element] if element in chosen
                                                      else [*chosen, element])
                        elements.refresh()
                    chip(element, active=element in data["available_elements"], on_click=toggle)
        elements()

        small_heading("AILMENTS IT INFLICTS")
        hint('Chance out of 100. Which hits: "ALL", or hit numbers counting from 0 ("0, 2").')

        @ui.refreshable
        def inflicted() -> None:
            for entry in ailments:
                with ui.row().style("gap: 8px; align-items: center; flex-wrap: nowrap;"):
                    ui.select(ALL_AILMENTS, value=entry[0], on_change=lambda e, entry=entry: entry.__setitem__(0, e.value)
                              ).style(_FIELD + "width: 190px;").props("dense outlined")
                    ui.number("Chance", value=entry[1], min=1, max=100, step=1,
                              on_change=lambda e, entry=entry: entry.__setitem__(1, int(e.value or 0))
                              ).style(_FIELD + "width: 90px;").props("dense outlined")
                    ui.input("Which hits", value=entry[2], on_change=lambda e, entry=entry: entry.__setitem__(2, e.value)
                             ).style(_FIELD + "width: 110px;").props("dense outlined")

                    def remove(entry=entry) -> None:
                        ailments.remove(entry)
                        inflicted.refresh()
                    ui.button(icon="close", on_click=remove).props("flat round dense").style("color: #888;")

            def add() -> None:
                ailments.append([ALL_AILMENTS[0], 30, "ALL"])
                inflicted.refresh()
            ui.button("Add an ailment", icon="add", on_click=add).classes("dnd-btn-ghost").style("font-size: 12px;")
        inflicted()

        small_heading("AILMENTS IT CURES")

        @ui.refreshable
        def cures() -> None:
            with ui.row().style("gap: 6px; flex-wrap: wrap;"):
                for name in ALL_AILMENTS:
                    def toggle(name=name) -> None:
                        chosen = data["cure_ailments"]
                        data["cure_ailments"] = [a for a in chosen if a != name] if name in chosen else [*chosen, name]
                        cures.refresh()
                    chip(name, active=name in data["cure_ailments"], on_click=toggle)
        cures()

        small_heading("MOVEMENT (TACTICS ONLY)")
        hint("Counted from the way the user faces. Distance 0 = no move.")
        for key, label in (("self_move", "Moves the user"), ("target_move", "Pushes each target hit")):
            with ui.row().style("gap: 8px; align-items: center;"):
                ui.label(label).style("color: #aaa; font-size: 12px; width: 150px;")
                ui.number("Distance", value=moves[key][0], min=0, step=1,
                          on_change=lambda e, key=key: moves[key].__setitem__(0, int(e.value or 0))
                          ).style(_FIELD + "width: 100px;").props("dense outlined")
                ui.select(list(MOVE_DIRECTIONS), value=moves[key][1],
                          on_change=lambda e, key=key: moves[key].__setitem__(1, e.value)
                          ).style(_FIELD + "width: 130px;").props("dense outlined")

        small_heading("AREA")
        hint('"user": a circle around you; "target": around a tile you aim at within range; "path": everyone '
             "within the radius along your self_move (needs one). Radius in meters.")
        with ui.row().style("gap: 8px; align-items: center;"):
            ui.select([_NO_AREA, *AREAS], value=data["area"] or _NO_AREA, label="Area",
                      on_change=lambda e: data.__setitem__("area", None if e.value == _NO_AREA else e.value)
                      ).style(_FIELD + "width: 140px;").props("dense outlined")
            ui.number("Radius", value=data["radius"], min=0, step=0.5,
                      on_change=lambda e: data.__setitem__("radius", e.value if e.value else None)
                      ).style(_FIELD + "width: 110px;").props("dense outlined")

        if forms:
            small_heading("FORMS")
            hint("The form the user must be in to use it, and the one it leaves the user in (empty = any / no change).")
            options = {"": "—", **{name: name for name in forms}}
            with ui.row().style("gap: 8px; flex-wrap: wrap;"):
                for key, label in (("requires_form", "Needs form"), ("end_form", "Ends in form")):
                    ui.select(options, value=data[key] or "", label=label, with_input=True,
                              on_change=lambda e, key=key: data.__setitem__(key, e.value or None)
                              ).style(_FIELD + "width: 220px;").props("dense outlined")

        def save() -> None:
            try:
                result = {**data,
                          "inflict_ailments": [[name, chance, _parse_hits(hits)] for name, chance, hits in ailments]}
                for key in ("self_move", "target_move"):
                    result[key] = moves[key] if moves[key][0] else None
                character.add_custom_action(result, replacing=existing.name if existing else None)
            except (ValueError, TypeError) as exc:
                ui.notify(str(exc), type="warning", multi_line=True)
                return
            dialog.close()
            ui.notify(f"Saved {result['name'].strip()}", type="positive")
            on_saved()

        with ui.row().style("gap: 8px; justify-content: flex-end; width: 100%; margin-top: 12px;"):
            ui.button("Cancel", on_click=dialog.close).classes("dnd-btn-ghost").style("color: #888;")
            ui.button("Save Action", icon="check", on_click=save).classes("dnd-btn-ghost")
    dialog.open()


def import_action_files(character, on_saved) -> None:
    """Pick .json files of Actions (each one Action, or a list of them) and copy each onto `character`."""
    pick_and_import("Import Action JSON", lambda paths: add_actions_from_files(character, paths), on_saved)


def pick_and_import(title: str, add, on_saved) -> None:
    """Pick .json files and hand their paths to `add`, which returns (names added, problems)."""
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            paths = filedialog.askopenfilenames(title=title, filetypes=[("JSON files", "*.json")])
        finally:
            root.destroy()
    except Exception as exc:
        ui.notify(f"Couldn't open a file dialog: {exc}", type="negative")
        return
    added, problems = add(paths)
    if added:
        ui.notify(f"Imported {', '.join(added)}", type="positive")
        on_saved()
    for problem in problems:
        ui.notify(problem, type="warning", multi_line=True)

