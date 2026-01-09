import flet as ft
from custom_widgets import RandomizedText
from CONSTANTS import TITLE_WORDS


def main(page: ft.Page):
    page.title = "Title Screen"
    page.vertical_alignment = ft.MainAxisAlignment.CENTER
    page.horizontal_alignment = ft.CrossAxisAlignment.CENTER
    page.fonts = {
        "Cinzel": "/fonts/Cinzel/Cinzel-VariableFont_wght.ttf"
    }
    page.bgcolor = "#000000"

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

    page.add(
        language_dropdown,
        ft.Container(
            expand=True,
            content=ft.Column(
                [
                    ft.Stack(
                        [
                            ft.Text("&", size=120, color="red", opacity=0.5, font_family="Cinzel"),
                            ft.Column([demons, despair], horizontal_alignment="center", spacing=-25),
                        ],
                        alignment=ft.Alignment.CENTER
                    ),
                    ft.Container(height=40),
                    ft.Button("Tables", width=120)
                ],
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                expand=True,
            ),
            alignment=ft.Alignment.CENTER,
        )
    )

    page.run_task(demons.animate_text_loop)
    page.run_task(despair.animate_text_loop)


ft.run(main)
