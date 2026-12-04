"""The desktop's roll prompt: the roulette dialog core.models.prompt_roll shows a person rolling. Importing
this module installs it (desktop/main.py does)."""
import asyncio
import random

from nicegui import ui

from core.models import animate_roulette, roulette_values, set_roll_prompt


async def nicegui_roll_prompt(sides: int, bonus: int, names: str, title_suffix: str = "") -> int:
    """One roulette dialog, stopped either by manual entry or 'Roll for me' (core.models.prompt_roll's
    roll prompt on the desktop; it needs a page with a live client, since it opens a dialog there)."""
    values = roulette_values(sides, bonus)
    bonus_str = f" {bonus:+d}" if bonus else ""

    done = asyncio.Event()
    result: dict = {}

    with ui.dialog() as dialog, ui.card().style(
        "background: #111111; border: 1px solid #333; min-width: 280px; padding: 24px;"
        "align-items: center; display: flex; flex-direction: column;"
    ):
        ui.label(f"Rolling d{sides}{bonus_str} — {names}{title_suffix}").style(
            "color: #888; font-size: 12px; text-align: center;"
        )
        roulette_label = ui.label(str(values[0])).classes("cinzel").style(
            "color: #cc2222; font-size: 40px; font-weight: 900; margin: 8px 0;"
        )
        task = asyncio.create_task(animate_roulette(roulette_label, *values, hold=0.03, rand=True))

        def _stop(value: int) -> None:
            task.cancel()
            roulette_label.text = str(value)
            result["value"] = value
            done.set()
            dialog.close()

        manual_input = ui.number(
            label="Rolled physically?  Input natural", min=min(values), max=max(values), step=1
        ).style("width: 160px;").props("dense outlined dark")

        with ui.row().style("gap: 8px; margin-top: 8px;"):
            ui.button(
                "Use that roll",
                on_click=lambda: _stop(int(manual_input.value)) if manual_input.value is not None else None,
            ).classes("dnd-btn").style("font-size: 12px; padding: 4px 12px;")
            ui.button(
                "Roll for me", on_click=lambda: _stop(random.choice(values))
            ).classes("dnd-btn-ghost").style("font-size: 12px; padding: 4px 12px; color: #666;")

    dialog.open()
    await done.wait()
    return result["value"]


set_roll_prompt(nicegui_roll_prompt)
