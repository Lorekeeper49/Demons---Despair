"""Small building blocks for the mobile screens: wrapping text, buttons, toggle chips, pickers, cards,
and layouts that grow to fit what's in them (so a screen can just stack them in a ScrollView)."""
from __future__ import annotations

from kivy.graphics import Color, Line, Rectangle, RoundedRectangle
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.spinner import Spinner, SpinnerOption
from kivy.uix.stacklayout import StackLayout
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget

from mobile import theme


def paint(widget: Widget, color, *, radius: float = 0, border=None) -> Widget:
    """Give a widget a (rounded) background, and optionally a border, that follow it around."""
    with widget.canvas.before:
        fill = Color(*color)
        shape = RoundedRectangle(radius=[radius]) if radius else Rectangle()
        if border is not None:
            edge_color = Color(*border)
            edge = Line(width=1)

    def follow(*_):
        shape.pos, shape.size = widget.pos, widget.size
        if border is not None:
            edge.rounded_rectangle = (*widget.pos, *widget.size, radius or 0.01)

    widget.bind(pos=follow, size=follow)
    follow()
    widget._paint = (fill, edge_color if border is not None else None)
    return widget


class Text(Label):
    """A label that wraps to its width and is as tall as its text."""

    def __init__(self, text: str = "", *, color=theme.TEXT, size=theme.BODY, bold=False, italic=False,
                 align="left", font=None, markup=False, **kw):
        # markup=True reads [b], [color=...] etc. in the text — escape anything put in it (escape_markup).
        super().__init__(text=text, color=color, font_size=size, bold=bold, italic=italic, halign=align,
                         valign="middle", size_hint_y=None, height=0, markup=markup,
                         **({"font_name": font} if font else {}),
                         **kw)
        self.bind(width=lambda *_: setattr(self, "text_size", (self.width, None)),
                  texture_size=lambda *_: setattr(self, "height", self.texture_size[1] + dp(2)))


def heading(text: str) -> Text:
    """A section heading, like the desktop's small grey caps."""
    return Text(text.upper(), color=theme.DIMMER, size=theme.SMALL, bold=True, font=theme.TITLE_FONT,
                padding=(0, dp(8), 0, 0))


def hint(text: str) -> Text:
    return Text(text, color=theme.DIMMER, size=theme.SMALL, italic=True)


class Btn(Button):
    def __init__(self, text: str, on_press=None, *, primary: bool = True, width=None, color=None, **kw):
        super().__init__(text=text, size_hint=(None if width else 1, None), height=theme.ROW,
                         background_normal="", background_down="",
                         background_color=theme.CARD_DARK if primary else (0, 0, 0, 0),
                         color=color or (theme.TEXT if primary else theme.DIM), font_size=theme.BODY, **kw)
        if width:
            self.width = width
        if primary:
            with self.canvas.after:
                Color(*theme.BORDER_LIGHT)
                self._edge = Line(width=1)
            self.bind(pos=self._draw_edge, size=self._draw_edge)
        if on_press is not None:
            self.bind(on_release=lambda *_: on_press())

    def _draw_edge(self, *_):
        self._edge.rounded_rectangle = (*self.pos, *self.size, dp(6))

    def set_enabled(self, enabled: bool) -> "Btn":
        self.disabled = not enabled
        self.opacity = 1 if enabled else 0.4
        return self


def fit_width(button: Button) -> Button:
    """Size a button to its text."""
    button.size_hint_x = None
    button.bind(texture_size=lambda *_: setattr(button, "width", button.texture_size[0] + dp(24)))
    button.texture_update()
    return button


class Chip(Button):
    """A tap-to-toggle chip, like the desktop's element/form chips."""

    def __init__(self, text: str, *, active: bool, on_press=None, **kw):
        super().__init__(text=text, size_hint=(None, None), height=dp(36), font_size=theme.SMALL + 1,
                         background_normal="", background_down="",
                         background_color=theme.RED_DARK if active else theme.CARD,
                         color=theme.TEXT if active else theme.DIM, **kw)
        with self.canvas.after:
            Color(*(theme.RED if active else theme.BORDER_LIGHT))
            self._edge = Line(width=1)
        self.bind(pos=self._draw_edge, size=self._draw_edge)
        fit_width(self)
        if on_press is not None:
            self.bind(on_release=lambda *_: on_press())

    def _draw_edge(self, *_):
        self._edge.rounded_rectangle = (*self.pos, *self.size, dp(6))


class _Option(SpinnerOption):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.background_normal, self.background_color = "", theme.CARD_DARK
        self.height = theme.ROW


class Picker(Spinner):
    """A drop-down choice over a {value: label} dict; calls on_change(value)."""

    def __init__(self, choices: dict, value, on_change=None, *, label: str = "", **kw):
        self._by_label = {str(text): key for key, text in choices.items()}
        self._prefix = f"{label}: " if label else ""
        shown = choices.get(value, next(iter(choices.values()), ""))
        super().__init__(text=self._prefix + str(shown), values=[str(v) for v in choices.values()],
                         size_hint=(1, None), height=theme.ROW, option_cls=_Option,
                         background_normal="", background_color=theme.CARD_DARK, font_size=theme.BODY,
                         shorten=True, shorten_from="right", **kw)
        self.value = value
        self._on_change = on_change
        self.bind(text=self._picked)

    def _picked(self, _spinner, text):
        label = text[len(self._prefix):] if text.startswith(self._prefix) else text
        if label not in self._by_label:
            return
        if self._prefix and not text.startswith(self._prefix):
            self.text = self._prefix + label  # comes back through here once, with the prefix
            return
        self.value = self._by_label[label]
        if self._on_change is not None:
            self._on_change(self.value)


class Column(BoxLayout):
    """A vertical stack as tall as what's in it."""

    def __init__(self, *, spacing=theme.GAP, padding=0, **kw):
        super().__init__(orientation="vertical", size_hint_y=None, height=0, spacing=spacing, padding=padding,
                         **kw)
        self.bind(minimum_height=self.setter("height"))


class Row(BoxLayout):
    """A horizontal row of fixed height (default: one tap target)."""

    def __init__(self, *, height=theme.ROW, spacing=theme.GAP, **kw):
        super().__init__(orientation="horizontal", size_hint_y=None, height=height, spacing=spacing, **kw)


class Flow(StackLayout):
    """Things side by side, wrapping onto new lines, as tall as it needs to be."""

    def __init__(self, *, spacing=theme.GAP, **kw):
        super().__init__(orientation="lr-tb", size_hint_y=None, height=0, spacing=spacing, **kw)
        self.bind(minimum_height=self.setter("height"))


def card(*, padding=theme.PAD, spacing=dp(4), color=theme.CARD, border=theme.BORDER) -> Column:
    return paint(Column(padding=padding, spacing=spacing), color, radius=dp(8), border=border)


class Bar(Widget):
    """A thin progress bar (0..1), like the desktop's stat bars."""

    def __init__(self, fraction: float, *, color=theme.RED, **kw):
        super().__init__(size_hint_y=None, height=dp(6), **kw)
        with self.canvas:
            Color(*theme.BORDER)
            self._back = RoundedRectangle(radius=[dp(3)])
            Color(*color)
            self._fill = RoundedRectangle(radius=[dp(3)])
        self.fraction = max(0.0, min(1.0, fraction))
        self.bind(pos=self._draw, size=self._draw)

    def _draw(self, *_):
        self._back.pos, self._back.size = self.pos, self.size
        self._fill.pos, self._fill.size = self.pos, (self.width * self.fraction, self.height)


def search_box(hint_text: str, on_text) -> TextInput:
    box = TextInput(hint_text=hint_text, multiline=False, size_hint_y=None, height=theme.ROW,
                    background_color=theme.CARD_DARK, foreground_color=theme.TEXT, cursor_color=theme.TEXT,
                    hint_text_color=theme.DIMMER, font_size=theme.BODY, padding=(dp(10), dp(12)))
    box.bind(text=lambda _box, text: on_text(text))
    return box
