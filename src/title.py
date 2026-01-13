import flet as ft
from custom_widgets import RandomizedText
from CONSTANTS import TITLE_WORDS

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


def TitleScreen(page: ft.Page):
    async def access_tables():
        await page.push_route("/tables")

    language_dropdown = ft.Row(
        [
            ft.Dropdown(
                width=150,
                hint_text="Language",
                options=[
                    ft.dropdown.Option("English"),
                    ft.dropdown.Option("日本語"),
                ],
            )
        ],
        alignment=ft.MainAxisAlignment.END,
    )

    return ft.View(
        [
            language_dropdown,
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
                        ft.Button("Tables", width=120, on_click=access_tables),
                    ],
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    expand=True,
                ),
                alignment=ft.Alignment.CENTER,
            )
        ],
        "/"
    )