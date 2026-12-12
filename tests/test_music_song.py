"""core.music_song: finding a song's audio files from its JSON (see
src/assets/audio/music/template/how the music works.txt), including .opus files."""
import json
import tempfile
import unittest
from pathlib import Path

import tests.support  # noqa: F401  (puts src/ on the path)
from core.music_song import SUPPORTED_EXTENSIONS, load_song


class LoadingSongs(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.folder = Path(self._dir.name)

    def song(self, data: dict, *files: str):
        for name in files:
            (self.folder / name).write_bytes(b"")
        path = self.folder / "song.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return load_song(path)

    def test_opus_is_supported(self):
        self.assertIn("opus", SUPPORTED_EXTENSIONS)

    def test_a_single_opus_file_with_loop_points(self):
        song = self.song({"title": "Names", "credits": "ACE+", "loop_starts": [760.333], "loop_ends": [1676.1]},
                         "audio.opus")
        self.assertEqual([s.path.name for s in song.segments], ["audio.opus"])
        self.assertFalse(song.segments[0].is_loop)
        self.assertEqual((song.title, song.loop_starts, song.loop_ends), ("Names", [760.333], [1676.1]))

    def test_a_looping_opus_file(self):
        song = self.song({"title": "Loop"}, "audio-loop.opus")
        self.assertTrue(song.segments[0].is_loop)

    def test_opus_segments_in_order(self):
        song = self.song({"file_count": 2}, "audio-0.opus", "audio-1-loop.opus")
        self.assertEqual([(s.path.name, s.is_loop) for s in song.segments],
                         [("audio-0.opus", False), ("audio-1-loop.opus", True)])

    def test_mixed_formats_still_work(self):
        song = self.song({"file_count": 2}, "audio-0.wav", "audio-1.opus")
        self.assertEqual([s.path.suffix for s in song.segments], [".wav", ".opus"])

    def test_unequal_loop_lists_are_refused(self):
        with self.assertRaises(ValueError):
            self.song({"loop_starts": [1.0, 2.0], "loop_ends": [3.0]}, "audio.opus")

    def test_no_audio_file_is_refused(self):
        with self.assertRaises(FileNotFoundError):
            self.song({"title": "Silent"})


if __name__ == "__main__":
    unittest.main()
