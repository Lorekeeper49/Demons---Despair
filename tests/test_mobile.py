"""
The mobile app, run for real: tests/mobile_walkthrough.py opens it in a Kivy window on a throwaway save
folder and plays through every screen. Needs Kivy, which for now means Python 3.11:

    py -3.11 -m unittest tests.test_mobile

Skipped under a Python without Kivy (the rest of the suite runs on the desktop's Python). The mobile
code is still compiled by tests/test_packaging.py everywhere.
"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipIf(importlib.util.find_spec("kivy") is None, "Kivy isn't installed for this Python (use py -3.11)")
class MobileWalkthroughTest(unittest.TestCase):
    def test_walkthrough(self):
        with tempfile.TemporaryDirectory() as user:
            env = {**os.environ, "KIVY_NO_CONSOLELOG": "1"}
            env.pop("DND_DATA_DIR", None)
            result = subprocess.run([sys.executable, str(ROOT / "tests" / "mobile_walkthrough.py"), user],
                                    cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)
        self.assertEqual(result.returncode, 0, result.stdout[-4000:] + result.stderr[-4000:])
        self.assertIn("WALKTHROUGH OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
