"""The mobile app's look: the desktop app's colours (desktop/theme.py), sizes and the Cinzel font."""
from kivy.core.text import LabelBase
from kivy.metrics import dp, sp
from kivy.utils import get_color_from_hex

from core.paths import ASSETS_DIR


def rgba(hex_color: str, alpha: float | None = None) -> list[float]:
    color = get_color_from_hex(hex_color)
    if alpha is not None:
        color[3] = alpha
    return color


BACKGROUND = rgba("#000000")
CARD = rgba("#111111")
CARD_DARK = rgba("#1e1e1e")
BORDER = rgba("#2a2a2a")
BORDER_LIGHT = rgba("#333333")
TEXT = rgba("#ffffff")
DIM = rgba("#888888")
DIMMER = rgba("#555555")
RED = rgba("#cc2222")
RED_DARK = rgba("#2a0000")
ALLY = rgba("#77dd77")
ENEMY = rgba("#ff8888")
BLUE = rgba("#4488cc")
SKY = rgba("#66aadd")
GOLD = rgba("#d4a017")
AMBER = rgba("#cc8844")
PURPLE = rgba("#aa66cc")

TOAST_COLORS = {"negative": rgba("#8a1c1c"), "positive": rgba("#2e6b2e"), "info": rgba("#333333"),
                "warning": rgba("#7a5a10")}

TITLE_FONT = "Cinzel"
SYMBOL_FONT = "DejaVuSans"  # ships with Kivy; has the arrows and × that Roboto lacks

PAD = dp(12)
GAP = dp(8)
ROW = dp(44)        # a comfortable tap target
SMALL = sp(11)
BODY = sp(14)
HEADING = sp(20)


def register_fonts() -> None:
    LabelBase.register(name=TITLE_FONT, fn_regular=str(ASSETS_DIR / "fonts" / "Cinzel.ttf"))
