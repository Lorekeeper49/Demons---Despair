"""The DM's manuscript loader, and the roster staying the same objects once it's loaded."""
import tempfile
import unittest
from pathlib import Path

import markdown2
from docx import Document

from tests.support import make
import core.store as store
from core.manuscript import load_manuscript
from core.models import DemonCharacter


class Manuscript(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def html(self, document) -> str:
        document.save(self.folder / "m.docx")
        return markdown2.markdown(load_manuscript(self.folder / "m.docx"), extras=["fenced-code-blocks", "tables"])

    def test_headings_lists_and_looks(self):
        document = Document()
        document.add_heading("The Class", 0)
        document.add_heading("Library", 2)
        document.add_paragraph("A thing", style="List Bullet")
        paragraph = document.add_paragraph("Shaya ")
        paragraph.add_run("shouts ").bold = True
        paragraph.add_run("loudly").bold = True
        html = self.html(document)
        for wanted in ("<h1>The Class</h1>", "<h2>Library</h2>", "<li>A thing</li>", "Shaya <strong>shouts loudly</strong>"):
            self.assertIn(wanted, html)

    def test_what_was_typed_shows_as_typed(self):
        document = Document()
        for text in ("*Snap fingers* [IMPROV] <look confused> a_b_c # & ~", "1. not a list", "- nor this", "x | y"):
            document.add_paragraph(text)
        html = self.html(document)
        self.assertIn("*Snap fingers* [IMPROV] &lt;look confused&gt; a_b_c # &amp; ", html)
        for tag in ("<em>", "<li>", "<look", "<table"):
            self.assertNotIn(tag, html)

    def test_tables_arent_dropped(self):
        document = Document()
        table = document.add_table(1, 2)
        table.cell(0, 0).text, table.cell(0, 1).text = "Waffles", "5 fedons"
        self.assertIn("Waffles — 5 fedons", self.html(document))

    def test_text_files_from_any_editor(self):
        (self.folder / "a.txt").write_bytes("\ufeffIt’s".encode("utf-8"))
        (self.folder / "b.txt").write_bytes("It’s".encode("cp1252"))
        self.assertEqual([load_manuscript(self.folder / name) for name in ("a.txt", "b.txt")], ["It’s", "It’s"])


class Roster(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        original, state = store._SAVE_FILE, dict(store._state)
        self.addCleanup(lambda: (setattr(store, "_SAVE_FILE", original), store._state.update(state), store.characters.clear()))
        store._SAVE_FILE = Path(folder.name) / "save.pkl"
        store.characters.clear()

    def test_going_back_to_a_screen_keeps_the_same_characters(self):
        """Reloading them would leave a battle in progress changing characters nobody saves."""
        make(DemonCharacter, "Hero")
        store.save_characters()
        store.characters.clear()
        self.assertIsNone(store.ensure_loaded())
        [hero] = store.characters
        self.assertIsNone(store.ensure_loaded())
        self.assertIs(store.characters[0], hero)

    def test_a_save_that_cant_be_read_is_kept(self):
        store._SAVE_FILE.write_bytes(b"not a pickle")
        self.assertTrue(store.ensure_loaded())
        self.assertTrue(store.ensure_loaded())  # still says so the next time it's asked
        store.save_characters()
        [kept] = store._SAVE_FILE.parent.glob("*.unreadable-*")
        self.assertEqual(kept.read_bytes(), b"not a pickle")


if __name__ == "__main__":
    unittest.main()
