"""The phone's player for what the DM plays (mobile/table_audio.py): going round the loops and on through a
song's parts. Needs Kivy, so it only runs under py -3.11."""
import unittest

import tests.support  # noqa: F401  (keeps the real save out of it)

PARTS = [[0, 0.0, 10.0, False], [0, 10.0, 30.0, True], [0, 30.0, 35.0, False]]


def play(**changes) -> dict:
    return {"region": 0, "pos": 0.0, "playing": True, "paused": False, "loop": None, "volume": 1.0, "rate": 1.0,
            "pitch": 1.0, **changes}


try:
    import kivy  # noqa: F401
except ImportError:
    kivy = None


@unittest.skipIf(kivy is None, "the phone's player needs Kivy")
class OnThePhone(unittest.TestCase):
    """The phone's player on a pretend clock and pretend files, 35 seconds long."""

    def setUp(self):
        from mobile.table_audio import _Stream
        test = self
        self.time, self.log = 0.0, []

        class Track:
            length = 35.0

            def __init__(self, path, *, stream):
                self.path, self.start, self.since, self.native = path, 0.0, None, False
                test.log.append(("open", path))

            def play(self, pos):
                test.log.append(("play", round(pos, 1)))
                self.start, self.since = pos, test.time

            def pause(self):
                self.start, self.since = self.pos, None

            @property
            def pos(self):
                pos = self.start + (test.time - self.since if self.since is not None else 0)
                return pos % self.length if self.native else min(pos, self.length)

            @property
            def playing(self):
                return self.since is not None and (self.native or self.pos < self.length)

            def loop(self, on): self.native = on
            def volume(self, volume): self.loud = volume
            def speed(self, rate, pitch): self.rate = rate
            def release(self): test.log.append(("release", self.path))
        self.stream = _Stream(Track, True)

    def run_for(self, seconds):
        for _ in range(round(seconds / 0.03)):
            self.time += 0.03
            self.stream.tick()

    def test_intro_loop_and_outro_in_one_file(self):
        self.stream.follow(["a"], PARTS, play())
        self.run_for(29)
        self.assertEqual(self.log, [("open", "a"), ("play", 0.0)])  # straight through from the intro
        self.run_for(5)
        self.assertEqual(self.log[2:], [("play", 10.0)])
        self.stream.follow(["a"], PARTS, play(region=2, pos=30.0))
        self.run_for(6)
        self.assertIsNone(self.stream.play)

    def test_a_small_drift_is_left_alone(self):
        self.stream.follow(["a"], PARTS, play())
        self.run_for(5)
        self.stream.follow(["a"], PARTS, play(pos=5.1, volume=0.2))
        self.assertEqual((self.log[-1], self.stream.track.loud), (("play", 0.0), 0.2))
        self.stream.follow(["a"], PARTS, play(pos=8.0))
        self.assertEqual(self.log[-1], ("play", 8.0))

    def test_separate_files_and_a_whole_file_loop(self):
        parts = [[0, 0.0, 35.0, False], [1, 0.0, 35.0, True]]
        self.stream.follow(["a", "b"], parts, play())
        self.run_for(200)
        self.assertEqual(self.log, [("open", "a"), ("play", 0.0), ("release", "a"), ("open", "b"), ("play", 0.0)])

    def test_pausing_and_ambience_with_no_known_end(self):
        self.stream.follow(["a"], [[0, 0.0, None, True]], play())
        self.run_for(100)
        self.assertEqual(len(self.log), 2)
        self.stream.follow(["a"], [[0, 0.0, None, True]], play(paused=True))
        self.assertFalse(self.stream.track.playing)


if __name__ == "__main__":
    unittest.main()
