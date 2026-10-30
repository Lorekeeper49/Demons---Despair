"""The CPU level field, shared by the character creator and the character sheet: a number, the name
of the level it plays at, and a tooltip saying what that level does (core/cpu/levels.py). Going
above the top level is allowed, but only after saying yes to a pop-up."""
from typing import Callable

from nicegui import ui

from core.cpu.levels import MAX_CPU_LEVEL, level_for

_ABOVE_MAX_TEXT = (
    "A CPU level higher than the max of 10 won't actually do anything fundementally, "
    "do you wish to still keep this?"
)


def cpu_level_picker(value: int, on_change: Callable[[int], None], *, style: str = "") -> None:
    """`on_change` is called with each level that's actually kept."""
    kept = {"value": value}

    def describe(number: int) -> str:
        name = level_for(number).name
        return f"{name} (plays as level {MAX_CPU_LEVEL})" if number > MAX_CPU_LEVEL else name

    def keep(number: int) -> None:
        kept["value"] = number
        on_change(number)
        description.refresh()

    def ask_about(number: int) -> None:
        def answer(keep_it: bool) -> None:
            dialog.close()
            if keep_it:
                keep(number)
            else:
                field.value = kept["value"]

        with ui.dialog().props("persistent") as dialog, ui.card().style(
            "background: #111111; border: 1px solid #333; max-width: 420px; padding: 20px;"
        ):
            ui.label(_ABOVE_MAX_TEXT).style("color: white; font-size: 14px;")
            with ui.row().style("gap: 8px; margin-top: 8px;"):
                ui.button("Yes", on_click=lambda: answer(True)).classes("dnd-btn").style("padding: 4px 16px;")
                ui.button("No", on_click=lambda: answer(False)).classes("dnd-btn-ghost").style("padding: 4px 16px;")
        dialog.open()

    def changed(e) -> None:
        number = max(1, int(e.value or 1))
        if number == kept["value"]:
            return
        if number > MAX_CPU_LEVEL:
            ask_about(number)
        else:
            keep(number)

    @ui.refreshable
    def description() -> None:
        ui.label(describe(kept["value"])).style("color: #cc8844; font-size: 12px; font-weight: bold;").tooltip(
            level_for(kept["value"]).summary
        )

    with ui.row().classes("items-center").style("gap: 8px;"):
        field = ui.number("CPU level", value=value, min=1, step=1, on_change=changed).style(
            f"width: 110px; {style}"
        ).props("dense outlined")
        description()
