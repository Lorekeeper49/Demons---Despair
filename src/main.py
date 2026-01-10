import flet as ft
import asyncio
from title import *
from tables import *


async def main(page: ft.Page):
    page.title = "Demons & Despair"
    page.vertical_alignment = ft.MainAxisAlignment.CENTER
    page.horizontal_alignment = ft.CrossAxisAlignment.CENTER
    page.fonts = {
        "Cinzel": "/fonts/Cinzel/Cinzel-VariableFont_wght.ttf"
    }
    page.bgcolor = "#000000"

    def route_change():
        page.views.clear()
        
        match (page.route):
            case "/tables":
                page.views.append(TablesScreen(page))
            case _:
                page.views.append(TitleScreen(page))
                page.run_task(demons.animate_text_loop)
                page.run_task(despair.animate_text_loop)
        page.update()

    async def view_pop(view):
        page.views.pop()
        top_view = page.views[-1]
        await page.push_route(top_view.route)

    page.on_route_change = route_change
    page.on_view_pop = view_pop
    route_change()

ft.run(main)