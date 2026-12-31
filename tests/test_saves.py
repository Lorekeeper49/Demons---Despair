"""The saves folder, and bringing over what older versions left loose in the user folder. Each check is
its own Python run, since the files are found as core is imported."""
import json
import os
import pickle
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).parent.parent


class SavesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.user = Path(folder.name)
        self.saves = self.user / "saves"

    def run_app(self, code: str) -> str:
        result = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, 'src'); " + code], cwd=ROOT,
                                env={**os.environ, "DND_USER_DIR": str(self.user)}, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout.strip()

    def files(self) -> set:
        return {p.relative_to(self.user).as_posix() for p in self.user.rglob("*") if p.is_file()}

    def test_everything_new_is_saved_in_the_folder(self):
        self.run_app("from core import i18n, music_library, party; from core.models import DemonCharacter; "
                     "i18n.save_options(); music_library.remember_song('a.json', 'A'); party.set_party_d20_bonus(2); "
                     "DemonCharacter(names={'English': 'Ann'}, species='Human', health=9, "
                     "strength=1, defense=0, speed=1, technique=1, support=1)")
        self.assertEqual(self.files(), {"saves/characters.pkl", "saves/options.pkl", "saves/music_library.pkl",
                                        "saves/party.json"})

    def test_old_files_are_brought_over(self):
        songs = [{"title": "A", "json_path": "a.json"}]
        (self.user / "options.json").write_text(json.dumps({"music_volume": 0.25}), encoding="utf-8")
        (self.user / "music_library.json").write_text(json.dumps(songs), encoding="utf-8")
        (self.user / "party.json").write_text(json.dumps({"d20_bonus": 3}), encoding="utf-8")
        (self.user / "characters.pkl").write_bytes(pickle.dumps(["someone"]))
        seen = self.run_app("from core import i18n, music_library, party, store; store.ensure_loaded(); "
                            "print([i18n.options['music_volume'], i18n.options['language'], "
                            "music_library.list_songs(), party.party_d20_bonus(), store.characters])")
        self.assertEqual(seen, str([0.25, "English", songs, 3, ["someone"]]))
        self.assertEqual(self.files(), {"saves/characters.pkl", "saves/options.pkl", "saves/music_library.pkl",
                                        "saves/party.json"})
        self.assertEqual(pickle.loads((self.saves / "options.pkl").read_bytes()), {"music_volume": 0.25})

    def test_a_file_already_there_wins(self):
        self.saves.mkdir()
        (self.saves / "options.pkl").write_bytes(pickle.dumps({"music_volume": 0.75}))
        (self.user / "options.json").write_text(json.dumps({"music_volume": 0.25}), encoding="utf-8")
        self.assertEqual(self.run_app("from core import i18n; print(i18n.options['music_volume'])"), "0.75")
        self.assertIn("options.json", self.files())

    def test_unreadable_files_dont_stop_the_app(self):
        self.saves.mkdir()
        (self.saves / "music_library.pkl").write_bytes(b"not a pickle")
        (self.user / "options.json").write_text("{", encoding="utf-8")
        self.assertEqual(self.run_app("from core import i18n, music_library; "
                                      "print(i18n.options['music_volume'], music_library.list_songs())"), "0.5 []")
        self.assertIn("options.json", self.files())  # kept


if __name__ == "__main__":
    unittest.main()
