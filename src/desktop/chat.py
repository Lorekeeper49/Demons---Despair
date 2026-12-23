"""The table's chat: who's there, each with a tick for whether they get your messages (everyone, to begin
with), the log, and the line to write in. chat_panel() is on the Tables screen; chat_window() puts the
same thing behind a button in the corner of every other screen, for as long as you're at a table.

Who gets a message is decided in core/network.py (`tick`) and kept to by the server (server/manager.py)."""
from __future__ import annotations

from nicegui import context, ui

from core.network import MAX_CHAT, network
from desktop.roll_calls import live_client

_FIELD = "background: #1e1e1e; color: white;"
_SHOWN = 200  # how much of the log a panel starts with
_views: list = []  # what's to be kept up to date, on every page open: _Panel and _Window


class _View:
    """Something on a page that follows the connection."""

    def __init__(self) -> None:
        self.client = context.client
        _views.append(self)

    @property
    def alive(self) -> bool:
        return not self.client.is_deleted and not self.root.is_deleted

    def update(self) -> None:
        raise NotImplementedError

    def add(self, msg: dict) -> None:
        pass


class _Panel(_View):
    def __init__(self, height: str) -> None:
        super().__init__()
        self.showing = True
        with ui.column().style(f"width: 100%; height: {height}; gap: 8px; flex-wrap: nowrap;") as self.root:
            with ui.element("div").style("width: 100%; max-height: 40%; overflow-y: auto; flex-shrink: 0;"):
                self.people()
            self.scroll = ui.scroll_area().style(
                "flex: 1; min-height: 60px; width: 100%; background: #0a0a0a; border: 1px solid #1e1e1e; border-radius: 6px;"
            )
            with self.scroll:
                self.log = ui.column().style("gap: 4px; width: 100%;")
            with self.log:
                for msg in network.messages[-_SHOWN:]:
                    _message(msg)
            with ui.row().classes("w-full items-center").style("gap: 8px; flex-wrap: nowrap; flex-shrink: 0;"):
                self.input = ui.input(placeholder="Message…").style(_FIELD + "flex: 1; min-width: 0;").props(
                    f'outlined dense maxlength={MAX_CHAT} aria-label="Message"')
                # Not while an input method (Japanese, say) is still composing: that Enter picks a word.
                self.input.on("keydown.enter", self.send, js_handler="(e) => { if (!e.isComposing) emit(); }")
                self.button = ui.button("Send", on_click=self.send).classes("dnd-btn").style("padding: 6px 20px;")
        self.enable()
        self.to_bottom()

    @ui.refreshable_method
    def people(self) -> None:
        if not network.connected:
            ui.label("You're not at a table.").style("color: #888; font-size: 12px; font-style: italic;")
            return
        ui.label("WHO GETS YOUR MESSAGES").style(
            "color: #888; font-size: 10px; font-weight: bold; letter-spacing: 0.1em;")
        with ui.row().classes("items-center").style("gap: 2px 12px;"):
            _tick("Everyone", network.to_all, lambda e: network.tick_everyone(e.value))
            for name in network.people:
                note = " (DM)" if name == network.dm else ""
                note += " (offline)" if name not in network.available_clients else ""
                _tick(name + note, network.is_ticked(name), lambda e, name=name: network.tick(name, e.value))
            ui.label(f"{network.name}{' (DM)' if network.is_dm else ''} — you").style("color: #666; font-size: 12px;")
        if not network.people:
            text, color = "Nobody else is at the table yet.", "#888"
        elif network.to_all:
            text, color = "Goes to everyone at the table.", "#888"
        elif network.recipients:
            text, color = f"Only {', '.join(n for n in network.people if n in network.recipients)} will see it.", "#d4a017"
        else:
            text, color = "Nobody's ticked: tick who should get it.", "#d4a017"
        ui.label(text).style(f"color: {color}; font-size: 11px; font-style: italic; overflow-wrap: anywhere;")

    def enable(self) -> None:
        for element in (self.input, self.button):
            element.set_enabled(network.connected)

    def update(self) -> None:
        self.people.refresh()
        self.enable()

    def add(self, msg: dict) -> None:
        with self.log:
            _message(msg)
        self.to_bottom()

    def to_bottom(self) -> None:
        self.scroll.scroll_to(percent=1.0)

    async def send(self) -> None:
        text = self.input.value or ""
        if not text.strip():
            return
        self.input.value = ""  # before sending, so a second Enter can't send it twice
        error = await network.send_chat(text)
        if error and not self.root.is_deleted:
            self.input.value = self.input.value or text
            with self.root:
                ui.notify(f"Not sent: {error}.", type="negative")


class _Window(_View):
    """The button in the corner, and the panel it opens. Not on the Tables screen, which has its own."""

    def __init__(self) -> None:
        super().__init__()
        self.path = self.client.sub_pages_router.current_path
        self.client.sub_pages_router.on_path_changed(self._moved)
        with ui.element("div").style("position: fixed; right: 14px; bottom: 14px; z-index: 1500;") as self.root:
            self.box = ui.element("div").classes("dnd-card").style(
                "position: absolute; right: 0; bottom: 52px; width: 400px; max-width: calc(100vw - 28px); padding: 12px;"
                "border-color: #cc2222; box-shadow: 0 4px 24px #000;")
            with self.box:
                with ui.row().classes("w-full items-center justify-between").style("margin-bottom: 4px;"):
                    ui.label("Table chat").classes("cinzel").style("color: #cc2222; font-size: 16px; font-weight: bold;")
                    ui.button(icon="close", on_click=lambda: self.open(False)).props(
                        'flat round dense aria-label="Close the chat"').style("color: #888;")
                self.panel = _Panel("min(460px, calc(100vh - 150px))")
            with ui.button(icon="chat", on_click=lambda: self.open(not self.panel.showing)).props(
                    'round aria-label="Table chat"').classes("dnd-btn").tooltip("Table chat"):
                self.badge = ui.badge("").props("floating color=red-9")
        self.open(False)

    def _moved(self, path: str) -> None:
        self.path = path
        self.update()

    def open(self, showing: bool) -> None:
        self.panel.showing = showing
        self.box.set_visibility(showing)
        if showing:
            network.unread = 0
            self.panel.to_bottom()
            self.panel.input.run_method("focus")
        _update()

    def update(self) -> None:
        here = self.path.split("?")[0].rstrip("/") != "/tables"
        # (it stays after losing the connection, so what was said can still be read)
        self.root.set_visibility(here and (network.connected or bool(network.messages)))
        if not here and self.panel.showing:
            self.panel.showing = False
            self.box.set_visibility(False)
        self.badge.text = str(min(network.unread, 99))
        self.badge.set_visibility(network.unread > 0)


def chat_panel(height: str) -> None:
    network.unread = 0
    _Panel(height)
    _update()


def chat_window() -> None:
    """In the shell, around every screen."""
    _Window().update()


def _tick(text: str, on: bool, change) -> None:
    ui.checkbox(text, value=on, on_change=change).props("dense size=sm color=red-9").style(
        f"color: {'white' if on else '#888'}; font-size: 13px; padding: 3px 0; overflow-wrap: anywhere;")


def _message(msg: dict) -> None:
    if msg.get("type") != "chat":
        ui.label(f"◦  {msg.get('content', '')}").style(
            "color: #777; font-size: 11px; font-style: italic; overflow-wrap: anywhere;")
        return
    private = bool(msg.get("to"))
    with ui.element("div").style(
        "padding: 4px 8px; border-radius: 4px; width: 100%;"
        f"background: {'#1a0d0d' if msg.get('_sent') else '#0d1a0d'};"
        + ("border-left: 3px solid #d4a017;" if private else "")
    ):
        sender = "You" if msg.get("_sent") else msg.get("from", "?")
        ui.label(f"{msg.get('timestamp', '')}  {sender} → {network.addressed(msg)}").style(
            f"color: {'#d4a017' if private else '#cc4444'}; font-size: 11px; font-weight: bold; overflow-wrap: anywhere;")
        ui.label(str(msg.get("content", ""))).style(
            "color: #dddddd; font-size: 13px; white-space: pre-wrap; overflow-wrap: anywhere;")


def _live_views() -> list:
    _views[:] = [view for view in _views if view.alive]
    return list(_views)


def _update() -> None:
    for view in _live_views():
        view.update()


def _on_message(msg: dict) -> None:
    views = _live_views()
    for view in views:
        view.add(msg)
    if msg.get("type") != "chat" or msg.get("_sent"):
        return
    if any(isinstance(view, _Panel) and view.showing and view.client.has_socket_connection for view in views):
        network.unread = 0
        return
    client = live_client()
    if client is not None:
        text = str(msg.get("content", ""))
        with client.content:
            ui.notify(f"{msg.get('from')} → {network.addressed(msg)}: {text[:120]}{'…' if len(text) > 120 else ''}",
                      position="bottom-left", timeout=6000)
    _update()  # (the count on the button)


network.message_watchers.append(_on_message)
network.watchers.append(_update)
