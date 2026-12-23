"""The desktop's roll prompt: the roulette dialog core.models.prompt_roll shows a person rolling. Importing
this module installs it (desktop/main.py does)."""
import asyncio
import random
from contextvars import ContextVar

from nicegui import ui

from core.models import animate_roulette, roulette_values, set_roll_prompt, typed_roll_result

# How long the roulette stays stopped on the result before the dialog closes, so everyone sees what the
# roll came to (0 = close at once).
RESULT_HOLD_SECONDS = 1.5


# Set (in the task asking for the roll) to offer a "Call it off" button that does this: only for a roll
# nothing has to wait for, which is one the DM called for on their own screen (desktop/roll_calls.py).
call_off: ContextVar = ContextVar("call_off", default=None)


async def nicegui_roll_prompt(sides: int, bonus: int, names: str, title_suffix: str = "", *,
                              describe=None) -> int:
    """One roulette dialog, stopped either by manual entry or 'Roll for me' (core.models.prompt_roll's
    roll prompt on the desktop; it needs a page with a live client, since it opens a dialog there).
    `describe(result)`, if given, is shown under the result while it's held: how the roll came about
    and what it means (core.models.prompt_roll builds it)."""
    values = roulette_values(sides, bonus)
    bonus_str = f" {bonus:+d}" if bonus else ""

    done = asyncio.Event()
    result: dict = {}

    # Persistent: closing it with Escape or a click outside would leave whatever's waiting for the roll
    # (the battle, the DM) waiting forever.
    with ui.dialog().props("persistent") as dialog, ui.card().style(
        "background: #111111; border: 1px solid #333; min-width: 280px; padding: 24px;"
        "align-items: center; display: flex; flex-direction: column;"
    ):
        ui.label(f"Rolling d{sides}{bonus_str} — {names}{title_suffix}").style(
            "color: #888; font-size: 12px; text-align: center;"
        )
        roulette_label = ui.label(str(values[0])).classes("cinzel").style(
            "color: #cc2222; font-size: 40px; font-weight: 900; margin: 8px 0;"
        )
        breakdown_label = ui.label("").style(
            "color: #cccccc; font-size: 12px; text-align: center; white-space: pre-line; max-width: 320px;")
        breakdown_label.set_visibility(False)
        task = asyncio.create_task(animate_roulette(roulette_label, *values, hold=0.03, rand=True))
        stopping: list = []  # once a result's in, the buttons and the field do nothing more

        async def _stop(value: int) -> None:
            if stopping:
                return
            stopping.append(value)
            task.cancel()
            roulette_label.text = str(value)
            roulette_label.style("color: #ff4444; transform: scale(1.25); transition: transform 0.2s;")
            error_label.set_visibility(False)
            if describe is not None:
                breakdown_label.set_text(describe(value))
                breakdown_label.set_visibility(True)
            for control in controls:
                control.disable()
            # Hold the result on screen, then hand it back -- the battle goes on only once it closes.
            await asyncio.sleep(RESULT_HOLD_SECONDS)
            result["value"] = value
            dialog.close()
            done.set()

        manual_input = ui.number(
            label="Rolled physically?  Input natural", min=1, max=sides, step=1
        ).style("width: 250px; max-width: 100%;").props("dense outlined dark")
        error_label = ui.label("").style("color: #ff5555; font-size: 11px; text-align: center;")
        error_label.set_visibility(False)

        async def _use_typed() -> None:
            # The natural number from a real die counts as its roulette entry: + the bonus, and a
            # natural 1/20 on a d20 is the -20/50 extreme. Nothing typed says so instead of doing nothing.
            try:
                value = typed_roll_result(sides, bonus, manual_input.value)
            except ValueError as exc:
                error_label.set_text(str(exc))
                error_label.set_visibility(True)
                return
            await _stop(value)

        manual_input.on("keydown.enter", _use_typed)

        with ui.row().style("gap: 8px; margin-top: 8px;"):
            use_button = ui.button("Use that roll", on_click=_use_typed).classes("dnd-btn").style(
                "font-size: 12px; padding: 4px 12px;")
            roll_button = ui.button(
                "Roll for me", on_click=lambda: _stop(random.choice(values))
            ).classes("dnd-btn-ghost").style("font-size: 12px; padding: 4px 12px; color: #666;")
        controls = [manual_input, use_button, roll_button]
        if call_off.get() is not None:
            controls.append(ui.button("Call it off", on_click=call_off.get()).classes("dnd-btn-ghost").style(
                "font-size: 11px; padding: 2px 10px;"))

    dialog.open()
    try:
        await done.wait()
    finally:  # (also when the DM calls the roll off)
        task.cancel()
        dialog.close()
    return result["value"]


set_roll_prompt(nicegui_roll_prompt)
