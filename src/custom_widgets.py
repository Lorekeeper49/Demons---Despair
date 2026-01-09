import flet as ft

class RandomizedText(ft.Text):
    def __init__(self, text:str, others:list[str], **kwargs):
        super().__init__(value=text, **kwargs)
        self._text = text
        self.others = others

    def update_text(self, text:str):
        self._text = text
        self.value = text
        super().update()

    def animate_text(self):
        import random
        import time

        # Wait for a randomized amount of time with the text normal, then switch it to a random choice from the others list for a brief moment and then switch back, then loop
        while True:
            self.update_text(self._text)
            time.sleep(random.uniform(0.5, 1.5))
            self.update_text(random.choice(self.others))
            time.sleep(random.uniform(0.5, 1.5))