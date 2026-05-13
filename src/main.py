import flet as ft
import flet_audio as fa
import asyncio
from custom_widgets import Music
from modifiables import *
from title import *
from tables import *
from characters import *


async def main(page: ft.Page):
    page.title = "Demons & Despair"
    page.vertical_alignment = ft.MainAxisAlignment.CENTER
    page.horizontal_alignment = ft.CrossAxisAlignment.CENTER
    page.fonts = {
        "Cinzel": "/fonts/Cinzel.ttf"
    }
    page.bgcolor = "#000000"

    bg_music = Music(
        src="/audio/background.mp3",
        loop_start=29650,
        loop_end=108002,
        title="Background Music",
        volume=options["music_volume"],
        autoplay=True,
    )

    def route_change():
        page.views.clear()

        match (page.route):
            case "/tables":
                page.views.append(TablesScreen(page))
            case "/characters":
                page.views.append(CharactersScreen(page))
            case "/character_detail":
                page.views.append(CharacterDetailScreen(page))
            case "/character_creator":
                page.views.append(CharacterCreatorScreen(page))
            case _:
                page.views.append(TitleScreen(page, bg_music))
                page.run_task(demons.animate_text_loop)
                page.run_task(despair.animate_text_loop)
                page.run_task(bg_music.music_loop)
        page.update()

    async def view_pop(view):
        page.views.pop()
        top_view = page.views[-1]
        await page.push_route(top_view.route)

    page.on_route_change = route_change
    page.on_view_pop = view_pop
    route_change()

ft.run(main)