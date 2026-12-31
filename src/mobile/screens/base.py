"""What every mobile screen shares: a top bar (back button + title) over a scrolling body that's
rebuilt by refresh() — the Kivy version of the desktop's @ui.refreshable."""
from __future__ import annotations

from kivy.app import App
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.screenmanager import Screen
from kivy.uix.scrollview import ScrollView

from core.network import network
from mobile import theme
from mobile.widgets import Btn, Column, Row, Text


class Page(Screen):
    title_text = ""
    title_color = theme.RED
    show_back = True

    def __init__(self, **kw):
        super().__init__(**kw)
        outer = self.outer = BoxLayout(orientation="vertical")
        self.top_bar = Row(height=dp(52), padding=(dp(4), dp(4)))
        if self.show_back:
            back = Btn("←", self.go_back, primary=False, width=dp(48), color=theme.TEXT, font_name=theme.SYMBOL_FONT)
            back.font_size = theme.HEADING + sp(4)
            self.top_bar.add_widget(back)
        self.title_label = Text("", color=self.title_color, size=theme.HEADING, bold=True, font=theme.TITLE_FONT)
        self.title_label.size_hint_y = 1
        self.top_bar.add_widget(self.title_label)
        self.chat_button = Btn("Chat", lambda: self.app.go("tables"), primary=False, width=0, color=theme.GOLD)
        self.chat_button.size_hint_x = None  # (width=0 alone would make it share the title's room)
        self.top_bar.add_widget(self.chat_button)
        self.battle_button = Btn("Battle", lambda: self.app.go("table_battle"), width=0)  # back to the DM's battle
        self.battle_button.size_hint_x = None
        self.top_bar.add_widget(self.battle_button)
        # The whole page as a picture: Android's own scrolling screenshot can't see past a Kivy window.
        self.screenshot_button = Btn("Shot", self.save_screenshot, primary=False, width=dp(52), color=theme.DIM)
        self.screenshot_button.font_size = theme.SMALL
        self.top_bar.add_widget(self.screenshot_button)
        self.show_unread()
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

    def save_screenshot(self) -> str | None:
        """Save the whole scrolling body as a PNG (the phone's gallery on Android); returns where."""
        from mobile.screenshots import save_page
        try:
            where = save_page(self.body, self.name or "page")
        except Exception as exc:  # (a graphics or Android error: say so, don't crash the app)
            self.app.notify(f"Couldn't save the screenshot: {exc or type(exc).__name__}", "negative")
            return None
        self.app.notify(f"Screenshot saved: {where}", "positive")
        return where

    def show_unread(self) -> None:
        """The ways to the table's chat and the DM's battle, on every other screen while there are any."""
        shown = network.connected and self.name != "tables"
        self.chat_button.text = f"Chat ({network.unread})" if network.unread else "Chat"
        self.chat_button.width = dp(84) if shown else 0
        self.chat_button.opacity = 1 if shown else 0
        self.chat_button.disabled = not shown
        joined = getattr(self.app, "joined", None)
        battle = joined is not None and joined.battle is not None and self.name != "table_battle"
        self.battle_button.width = dp(72) if battle else 0
        self.battle_button.opacity = 1 if battle else 0
        self.battle_button.disabled = not battle

    def refresh(self) -> None:
        """Rebuild the body from scratch (keeping the scroll position)."""
        self.title_label.text = self.title_text
        scroll_y = self.scroll.scroll_y
        self.body.clear_widgets()
        self.build_body(self.body)
        self.scroll.scroll_y = scroll_y

    def build_body(self, body: Column) -> None:
        raise NotImplementedError
