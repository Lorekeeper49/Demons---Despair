"""The mobile app's entry point for Buildozer (Android) and kivy-ios (iOS), which both run a main.py at
the top of the package. The app itself is src/mobile; the desktop app is src/desktop/main.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from mobile.main import run  # noqa: E402

if __name__ == "__main__":
    run()
