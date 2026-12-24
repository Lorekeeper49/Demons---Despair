"""The enemy speed setting: how long the desktop's battle screen waits after each thing a CPU does, and
what it says the CPU just did."""
import asyncio
import json
import unittest
from unittest import mock

from tests.support import ROOT, foe, make  # first: it puts src/ on the path

import desktop.state as state
from core.battle import Battle, BattleType
from core.battle_setup import DEFAULT_ENEMY_SPEED, ENEMY_SPEEDS, enemy_speed, enemy_step_delay, step_report
from core.i18n import options
from core.models import CPUEnemy, set_roll_prompt
from desktop.pages import battle as screen

set_roll_prompt(None)  # importing the screen registers its dice pop-up, which would wait for a click forever


class Setting(unittest.TestCase):
    def test_every_speed_and_its_wait(self):
        for speed, (_, delay) in ENEMY_SPEEDS.items():
            with mock.patch.dict(options, enemy_speed=speed):
                self.assertEqual((enemy_speed(), enemy_step_delay()), (speed, delay))
        delays = [ENEMY_SPEEDS[s][1] for s in ("fast", "normal", "slow")]
        self.assertEqual(delays, sorted(set(delays)))
        self.assertIsNone(ENEMY_SPEEDS["click"][1])

    def test_a_missing_or_broken_setting_is_the_default(self):
        for bad in ("warp", None, 3, ["slow"]):
            with mock.patch.dict(options, enemy_speed=bad):
                self.assertEqual(enemy_speed(), DEFAULT_ENEMY_SPEED)
        with mock.patch.dict(options):
            options.pop("enemy_speed", None)
            self.assertEqual(enemy_speed(), DEFAULT_ENEMY_SPEED)

    def test_every_language_names_it(self):
        for language, words in json.loads((ROOT / "translations.json").read_text(encoding="utf-8")).items():
            self.assertIn("enemy_speed", words, language)

    def test_the_report_is_what_was_logged_since_without_turn_lines(self):
        battle = mock.Mock(log=["old", "Imp moves to (1, 2).", "-- Round 2: Hero's turn --", "Hero takes 3 damage."])
        self.assertEqual(step_report(battle, 1), ["Imp moves to (1, 2).", "Hero takes 3 damage."])
        self.assertEqual(step_report(battle, 4), [])


class Waiting(unittest.TestCase):
    """_wait_for_next_step, with a clock that only moves when it sleeps."""

    def setUp(self):
        self.slept, self.during = 0.0, None
        self.battle = mock.Mock(current_is_ai=True)
        self.battle.is_over.return_value = False
        for name, value in {"current_battle": self.battle, "cpu_waiting": False, "cpu_next": False,
                            "battle_screen": (mock.Mock(is_deleted=False), None)}.items():
            patch = mock.patch.object(state, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    async def _sleep(self, seconds):
        self.slept += seconds
        self.assertLess(self.slept, 60, "it would have waited forever")
        if self.during:
            self.during()

    def wait(self, speed):
        with mock.patch.dict(options, enemy_speed=speed), mock.patch.object(screen.asyncio, "sleep", self._sleep), \
                mock.patch.object(screen, "time", mock.Mock(monotonic=lambda: self.slept)):
            asyncio.run(screen._wait_for_next_step(self.battle))

    def test_waits_as_long_as_the_speed_says(self):
        for speed in ("fast", "normal", "slow"):
            self.slept = 0.0
            self.wait(speed)
            self.assertAlmostEqual(self.slept, ENEMY_SPEEDS[speed][1], delta=0.15)
            self.assertFalse(state.cpu_waiting)

    def test_click_waits_for_next(self):
        def click():
            state.cpu_next = self.slept > 20
        self.during = click
        self.wait("click")
        self.assertGreater(self.slept, 20)
        self.assertFalse(state.cpu_next)  # used up: the step after waits again

    def test_next_also_cuts_a_timed_wait_short(self):
        self.during = lambda: setattr(state, "cpu_next", True)
        self.wait("slow")
        self.assertLess(self.slept, 0.5)

    def test_changing_the_speed_counts_at_once(self):
        self.during = lambda: options.update(enemy_speed="fast") if self.slept > 10 else None
        self.wait("click")
        self.assertLess(self.slept, 11)

    def test_no_wait_on_a_persons_turn_or_once_its_over(self):
        self.battle.current_is_ai = False
        self.wait("click")
        self.battle.current_is_ai = True
        self.battle.is_over.return_value = True
        self.wait("click")
        self.assertEqual(self.slept, 0)

    def test_leaving_the_screen_stops_it_still_waiting(self):
        self.during = lambda: setattr(state.battle_screen[0], "is_deleted", True)
        with self.assertRaises(screen._ScreenGone):
            self.wait("click")
        self.assertTrue(state.cpu_waiting)  # so coming back waits before the CPU's next step


class Loop(unittest.TestCase):
    def test_each_step_is_reported_with_who_did_it(self):
        cpu, hero = make(CPUEnemy, "Imp"), foe("Hero", health=500)
        battle = Battle(BattleType.STRATEGY, [hero], [cpu])
        asyncio.run(battle.start())
        while not battle.current_is_ai:
            battle.pass_turn(battle.current.character)
        reports = []

        async def no_wait(_):
            reports.append(state.cpu_report)

        client = mock.MagicMock()
        with mock.patch.object(screen, "_wait_for_next_step", no_wait), \
                mock.patch.object(screen, "_redraw_battle_screen", lambda b: None), \
                mock.patch.object(state, "cpu_waiting", False), mock.patch.object(state, "cpu_report", None):
            asyncio.run(screen._run_cpu_turns(battle, client))
        self.assertTrue(reports)
        self.assertEqual({who for _, who, _, _ in reports}, {"Imp"})
        said = [line for _, _, lines, _ in reports for line in lines]
        self.assertTrue(any("Imp" in line for line in said))
        self.assertEqual(len(said), len(set(map(id, said))))  # nothing's told twice
        self.assertFalse(any(line.startswith("-- Round") for line in said))


if __name__ == "__main__":
    unittest.main()
