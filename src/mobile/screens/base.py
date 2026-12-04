"""What every mobile screen shares: a top bar (back button + title) over a scrolling body that's
rebuilt by refresh() — the Kivy version of the desktop's @ui.refreshable."""
from __future__ import annotations

from kivy.app import App
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.screenmanager import Screen
from kivy.uix.scrollview import ScrollView

from mobile import theme
from mobile.widgets import Btn, Column, Row, Text


class Page(Screen):
    title_text = ""
    title_color = theme.RED
    show_back = True

    def __init__(self, **kw):
        super().__init__(**kw)
        outer = BoxLayout(orientation="vertical")
        self.top_bar = Row(height=dp(52), padding=(dp(4), dp(4)))
        if self.show_back:
            back = Btn("←", self.go_back, primary=False, width=dp(48), color=theme.TEXT, font_name=theme.SYMBOL_FONT)
            back.font_size = theme.HEADING + sp(4)
            self.top_bar.add_widget(back)
        self.title_label = Text("", color=self.title_color, size=theme.HEADING, bold=True, font=theme.TITLE_FONT)
        self.title_label.size_hint_y = 1
        self.top_bar.add_widget(self.title_label)
        outer.add_widget(self.top_bar)
        self.scroll = ScrollView(do_scroll_x=False, bar_width=dp(4))
        self.body = Column(padding=(theme.PAD, 0, theme.PAD, dp(80)), spacing=theme.GAP)
        self.scroll.add_widget(self.body)
        outer.add_widget(self.scroll)
        self.add_widget(outer)

    @property
    def app(self):
        return App.get_running_app()

    def go_back(self) -> None:
        self.app.back()

    def refresh(self) -> None:
        """Rebuild the body from scratch (keeping the scroll position)."""
        self.title_label.text = self.title_text
        scroll_y = self.scroll.scroll_y
        self.body.clear_widgets()
        self.build_body(self.body)
        self.scroll.scroll_y = scroll_y

    def build_body(self, body: Column) -> None:
        raise NotImplementedError
