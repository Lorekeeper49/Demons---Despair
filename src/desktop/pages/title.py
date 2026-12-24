import asyncio
import random
from nicegui import ui, context, Client

from core.constants import TITLE_WORDS
from core.battle_setup import ENEMY_SPEEDS, enemy_speed
from core.i18n import options, t, get_language_options, save_options
from desktop.audio import set_music_volume, title_theme_credit
from desktop.lifecycle import cancel_on_unmount
from core.models import _animate_word


async def title_view() -> None:
    client = context.client
    ui.query("body").style("overflow: hidden; margin: 0;")

    credit = title_theme_credit()

    # ── Top bar ──────────────────────────────────────────────────────────────────
    with ui.row().classes("w-full items-center justify-between px-4 py-2").style(
        "position: absolute; top: 0; left: 0; right: 0; z-index: 10;"
    ):
        # The title theme's title and credits (from its song JSON).
        ui.label(f"♪  {credit}" if credit else "").style(
            "color: #444444; font-size: 11px; font-style: italic;"
        )
        ui.button("Options", on_click=lambda: _show_options_dialog(client)).classes("dnd-btn").style(
            "font-size: 12px; padding: 4px 14px;"
        )

    # ── Centered title ────────────────────────────────────────────────────────────
    with ui.column().classes("items-center justify-center").style(
        "position: absolute; inset: 0; gap: 0;"
    ):
        # ── Commented-out video background scaffold ──────────────────────────────
        # ui.add_body_html(
        #     '<video id="bg-video" src="/assets/video/background.mp4" '
        #     'autoplay muted loop playsinline '
        #     'style="position:fixed;inset:0;width:100%;height:100%;'
        #     'object-fit:cover;z-index:-1;opacity:0.25;"></video>'
        # )

        demons  = ui.label("DEMONS").classes("cinzel").style(
            "font-size: clamp(48px, 10vw, 96px); color: #cc2222; font-weight: 900;"
            "letter-spacing: 0.15em; line-height: 1; position: relative; z-index: 1; margin-bottom: -100px;"
        )
        ui.label("&").style(
            "font-size: clamp(100px, 25vw, 200px); color: #CC22224D; line-height: 1;"
            "position: relative; z-index: 0;"
        )
        despair = ui.label("DESPAIR").classes("cinzel").style(
            "font-size: clamp(48px, 10vw, 96px); color: #cc2222; font-weight: 900;"
            "letter-spacing: 0.15em; line-height: 1; position: relative; z-index: 1; margin-top: -100px;"
        )

    # ── Bottom nav buttons ────────────────────────────────────────────────────────
    with ui.row().classes("items-center justify-center gap-4").style(
        "position: absolute; bottom: 48px; left: 0; right: 0;"
    ):
        ui.button(t("tables"),      on_click=lambda: ui.navigate.to("/tables")).classes("dnd-btn").style("padding: 10px 28px;")
        ui.button(t("characters"),  on_click=lambda: ui.navigate.to("/characters")).classes("dnd-btn").style("padding: 10px 28px;")
        ui.button(t("dm_operator"), on_click=lambda: ui.navigate.to("/dm_operator")).classes("dnd-btn").style("padding: 10px 28px;")

    # ── Kick off tasks ────────────────────────────────────────────────────────────
    demons_task  = asyncio.create_task(_animate_word(demons,  "DEMONS",  *TITLE_WORDS))
    despair_task = asyncio.create_task(_animate_word(despair, "DESPAIR", *TITLE_WORDS))
    cancel_on_unmount(demons_task, despair_task)


def _show_options_dialog(client: Client) -> None:
    with ui.dialog() as dialog, ui.card().style(
        "background: #111111; border: 1px solid #333; min-width: 320px; padding: 24px;"
    ):
        ui.label(t("options")).classes("cinzel text-red-accent").style(
            "font-size: 20px; font-weight: bold; margin-bottom: 16px;"
        )

        # Music volume
        ui.label(t("music_volume")).style("color: #888; font-size: 12px; margin-bottom: 4px;")
        music_slider = ui.slider(min=0, max=1, step=0.05, value=options["music_volume"]).style("width: 100%;")

        async def on_music_change(e) -> None:
            await set_music_volume(client, e.value)  # sets options["music_volume"]...
            save_options()                            # ...so save after, not before

        music_slider.on_value_change(on_music_change)

        ui.element("div").style("height: 12px;")

        # Ambience volume
        ui.label(t("ambience_volume")).style("color: #888; font-size: 12px; margin-bottom: 4px;")
        ambience_slider = ui.slider(min=0, max=1, step=0.05, value=options.get("ambience_volume", 0.5)).style("width: 100%;")

        async def on_ambience_change(e) -> None:
            options["ambience_volume"] = e.value
            save_options()
            await client.run_javascript(
                f"(function(){{var a=document.getElementById('ambience');if(a)a.volume={e.value:.3f};}})()"
            )

        ambience_slider.on_value_change(on_ambience_change)

        ui.element("div").style("height: 12px;")

        # SFX volume
        ui.label(t("sfx_volume")).style("color: #888; font-size: 12px; margin-bottom: 4px;")
        sfx_slider = ui.slider(min=0, max=1, step=0.05, value=options["sound_effects_volume"]).style("width: 100%;")

        def on_sfx_change(e) -> None:
            options["sound_effects_volume"] = e.value
            save_options()

        sfx_slider.on_value_change(on_sfx_change)

        ui.element("div").style("height: 12px;")

        # Voice volume
        ui.label(t("voice_volume")).style("color: #888; font-size: 12px; margin-bottom: 4px;")
        voice_slider = ui.slider(min=0, max=1, step=0.05, value=options.get("voice_volume", 0.5)).style("width: 100%;")

        def on_voice_change(e) -> None:
            options["voice_volume"] = e.value
            save_options()

        voice_slider.on_value_change(on_voice_change)

        ui.element("div").style("height: 12px;")

        # Enemy speed (on the battle screen too)
        ui.label(t("enemy_speed")).style("color: #888; font-size: 12px; margin-bottom: 4px;")

        def on_speed_change(e) -> None:
            options["enemy_speed"] = e.value
            save_options()

        ui.select(
            {key: label for key, (label, _) in ENEMY_SPEEDS.items()}, value=enemy_speed(), on_change=on_speed_change,
        ).style("background: #1e1e1e; color: white; width: 100%;")

        ui.element("div").style("height: 12px;")

        # Language
        ui.label(t("language")).style("color: #888; font-size: 12px; margin-bottom: 4px;")
        ui.select(
            get_language_options(),
            value=options.get("language", "English"),
            on_change=lambda e: _set_language(e.value),
        ).style("background: #1e1e1e; color: white; width: 100%;")

        ui.element("div").style("height: 16px;")
        ui.button(t("close"), on_click=dialog.close).classes("dnd-btn").style("width: 100%;")

    dialog.open()


def _set_language(lang: str) -> None:
    options["language"] = lang
    save_options()
