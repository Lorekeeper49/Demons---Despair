import flet as ft
import flet_audio as fa
# import flet_video as fv  # uncomment when ready (pip install flet-video)
import json
from custom_widgets import *
from CONSTANTS import TITLE_WORDS
from modifiables import *

demons = RandomizedText(
                "Demons",
                others=TITLE_WORDS,
                size=60, color="red",
                weight="bold",
                font_family="Cinzel"
            )

despair = RandomizedText(
                "Despair",
                others=TITLE_WORDS,
                size=60, color="red",
                weight="bold",
                font_family="Cinzel"
            )


def TitleScreen(page: ft.Page, bg_music: Music):
    async def access_tables(e):
        await page.push_route("/tables")

    async def access_characters(e):
        await page.push_route("/characters")

    def close_options(e):
        options_dialog.open = False
        page.update()
    
    def on_language_change(e):
        options["language"] = e.control.value
        with open("options.json", "w", encoding="utf-8") as f:
            json.dump(options, f, ensure_ascii=False, indent=4)
        # page.go(page.route)  # Rebuild the view so all strings update.  Commented because this doesn't fricking work!

    options_dialog = ft.AlertDialog(
        title=RandomizedText("OPTIONS", ["OBJECTS"], page=page, spans=[ft.TextSpan(t("options"), style=ft.TextStyle(size=15, color="#ff000084"))], font_family="Cinzel", color="red", weight="bold"),
        bgcolor="#111111",
        content=ft.Column(
            [
                ft.Text(t("music_volume"), color="white", size=14),
                ft.Slider(
                    min=0, max=1, value=options["music_volume"], divisions=20,
                    active_color="red",
                    on_change=on_music_volume_change,
                    width=280,
                ),
                ft.Text(t("sound_effects_volume"), color="white", size=14),
                ft.Slider(
                    min=0, max=1, value=options["sound_effects_volume"], divisions=20,
                    active_color="red",
                    width=280,
                    on_change=on_sound_effects_volume_change,
                ),
                ft.Text(t("voice_volume"), color="white", size=14),
                ft.Slider(
                    min=0, max=1, value=options["voice_volume"], divisions=20,
                    active_color="red",
                    width=280,
                    on_change=on_voice_volume_change,
                ),
                ft.Container(height=8),
                ft.Text(t("language"), color="white", size=14),
                ft.Dropdown(
                    width=200,
                    hint_text=t("language"),
                    value=options["language"],
                    options=[
                        ft.dropdown.Option(language) for language in get_language_options()
                    ],
                    on_select=on_language_change,
                ),
            ],
            tight=True,
            spacing=4,
        ),
        actions=[
            ft.TextButton(
                t("close"),
                on_click=close_options,
                style=ft.ButtonStyle(color="red"),
            )
        ],
    )
    page.overlay.append(options_dialog)

    def open_options(e):
        options_dialog.open = True
        page.update()

    top_bar = ft.Row(
        [
            ft.Text(
                f"♪ {bg_music.title}",
                color="#888888",
                size=12,
                italic=True,
            ),
            ft.TextButton(
                t("options"),
                on_click=open_options,
                style=ft.ButtonStyle(color="white"),
            ),
        ],
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
    )

    return ft.View(
        [
            ft.Stack(
                [
                    # --- Video background ---
                    # Place your video at: src/assets/video/background.mp4
                    # Then uncomment the import at the top and the block below.
                    # fv.Video(
                    #     playlist=[fv.VideoMedia("/video/background.mp4")],
                    #     playlist_mode=fv.PlaylistMode.LOOP,
                    #     volume=0,
                    #     autoplay=True,
                    #     fullscreen=True,
                    #     muted=True,
                    # ),
                    # --- End video background ---
                    ft.Column(
                        [
                            top_bar,
                            ft.Container(
                                expand=True,
                                content=ft.Column(
                                    [
                                        ft.Stack(
                                            [
                                                ft.Text("&", size=120, color="red", opacity=0.5, font_family="Cinzel", offset=ft.Offset(x=0, y=0.03)),
                                                ft.Column([demons, despair], horizontal_alignment="center", spacing=-25),
                                            ],
                                            alignment=ft.Alignment.CENTER
                                        ),
                                        ft.Container(height=40),
                                        ft.Row(
                                            [
                                                ft.Button(t("tables"), width=120, on_click=access_tables),
                                                ft.Button(t("characters"), width=120, on_click=access_characters),
                                            ],
                                            alignment=ft.MainAxisAlignment.CENTER,
                                            spacing=20,
                                        ),
                                    ],
                                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                                    expand=True,
                                ),
                                alignment=ft.Alignment.CENTER,
                            ),
                        ],
                        expand=True,
                    ),
                ],
                expand=True,
            )
        ],
        "/"
    )
