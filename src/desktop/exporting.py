"""Exporting characters to JSON files from the desktop app: a native Save As dialog for one, a folder
picker for the whole roster (the same kind of tkinter dialog the Characters screen's Import uses).
The files are core.characters.export_character's: exactly what Import reads back."""
from nicegui import ui

from core.characters import export_character, export_roster


def _dialog(ask, **options):
    """Run a tkinter file dialog on top of everything; None if cancelled or unavailable."""
    try:
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            return ask(**options) or None
        finally:
            root.destroy()
    except Exception as exc:
        ui.notify(f"Couldn't open a file dialog: {exc}", type="negative")
        return None


def export_one(character, name: str) -> None:
    """Ask where to save `character` and write it there."""
    from tkinter import filedialog
    path = _dialog(filedialog.asksaveasfilename, title=f"Export {name}", defaultextension=".json",
                   initialfile=f"{character.file_id or 'character'}.json", filetypes=[("JSON files", "*.json")])
    if not path:
        return
    try:
        export_character(character, path)
    except Exception as exc:
        ui.notify(f"Export failed: {exc}", type="negative")
        return
    ui.notify(f"Exported {name} to {path}", type="positive")


def export_all(roster) -> None:
    """Ask for a folder and write every character in `roster` into it, one file each."""
    if not roster:
        ui.notify("There are no characters to export.", type="warning")
        return
    from tkinter import filedialog
    folder = _dialog(filedialog.askdirectory, title="Export every character to a folder")
    if not folder:
        return
    try:
        written = export_roster(roster, folder)
    except Exception as exc:
        ui.notify(f"Export failed: {exc}", type="negative")
        return
    ui.notify(f"Exported {len(written)} character(s) to {folder}", type="positive")
