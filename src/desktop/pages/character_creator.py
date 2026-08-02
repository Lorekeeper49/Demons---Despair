from nicegui import ui
from core.i18n import t
from desktop.theme import apply_global_styles


@ui.page("/character_creator")
def character_creator_page() -> None:
    apply_global_styles()
    ui.query("body").style("margin: 0;")

    with ui.row().classes("w-full items-center").style("padding: 8px 16px 8px 8px; gap: 4px;"):
        ui.button(icon="arrow_back", on_click=lambda: ui.navigate.to("/characters")).props(
            "flat round"
        ).style("color: white;")
        ui.label(t("character_creator")).classes("cinzel").style(
            "font-size: 24px; font-weight: bold; color: #cc2222;"
        )

    ui.separator().style("border-color: #2a2a2a;")

    ui.label("TODO: Implement character creator").style(
        "color: #555; font-style: italic; padding: 32px;"
    )
