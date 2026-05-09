import flet as ft
import flet_audio as fa
import asyncio
import random

class RandomizedText(ft.Text):
    def __init__(self, text:str, others:list[str], *, start_min=0.5, start_max=3.0, end_min=0.1, end_max=0.3, **kwargs):
        super().__init__(value=text, **kwargs)
        self.original_text = text
        self.others = others
        self.running = False
        self.start_min = start_min
        self.start_max = start_max
        self.end_min = end_min
        self.end_max = end_max

    async def animate_text_loop(self):
        self.running = True
        while self.running:
            # Show original text
            self.value = self.original_text
            self.update()
            await asyncio.sleep(random.uniform(self.start_min, self.start_max))

            # Show a random "glitch" choice
            if self.others:
                self.value = random.choice(self.others)
                self.update()
                await asyncio.sleep(random.uniform(self.end_min, self.end_max))
    
    def stop(self):
        self.running = False
    
    def will_unmount(self):
        self.stop()
        super().will_unmount()

class Music(fa.Audio):
    def __init__(self, src, loop_start: ft.DurationValue, loop_end: ft.DurationValue, title: str, **kwargs):
        super().__init__(src=src, **kwargs)
        self.loop_start = loop_start
        self.loop_end = loop_end
        self.title = title
    
    async def music_loop(self):
        while True:
            try:
                current = await self.get_current_position()
                if current.in_milliseconds >= self.loop_end:
                    # await self.pause()
                    await self.seek(self.loop_start)
                    self.update()
            except:
                pass
    
    def change_music(self, src: str, title: str):
        self.src = src
        self.title = title
        self.update()
    
    def change_loop(self, loop_start: ft.DurationValue, loop_end: ft.DurationValue):
        self.loop_start = loop_start
        self.loop_end = loop_end
