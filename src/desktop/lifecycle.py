"""Helpers for tying background work to a sub_pages view's lifetime."""
from __future__ import annotations

import asyncio
from nicegui import ui


def cancel_on_unmount(*tasks: asyncio.Task) -> None:
    """
    Cancel the given asyncio tasks when the current view is torn down.

    Under the SPA architecture (see desktop/pages/app_shell.py), navigating
    away from a view clears its elements rather than reloading the page, so
    a task started with asyncio.create_task() (e.g. core.models._animate_word)
    would otherwise keep running forever instead of being cleaned up along
    with the client it used to belong to. Call this right after creating
    such a task.
    """
    marker = ui.element("div").style("display: none;")
    original_handle_delete = marker._handle_delete

    def _handle_delete() -> None:
        for task in tasks:
            task.cancel()
        original_handle_delete()

    marker._handle_delete = _handle_delete
