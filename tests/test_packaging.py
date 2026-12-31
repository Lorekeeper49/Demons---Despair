"""
Every build has to ship the game data — actions/, demons/, forms/, shapeshifts/, species/ and translations.json
(core/paths.py's DATA_FOLDERS / DATA_FILES) — and find it when it runs:

- the desktop build (PyInstaller, in `build distributions.bat` and .github/workflows/release.yml) needs an
  --add-data line for each, and finds them in the bundle (sys._MEIPASS);
- the Android build (buildozer.spec) packages the project folder minus what the spec leaves out, so the
  spec mustn't leave any of them out — checked here by running the spec through the same file-picking
  rules Buildozer 1.6 uses (Buildozer._copy_application_sources).
"""
import configparser
import fnmatch
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.support import ROOT

from core.paths import DATA_FILES, DATA_FOLDERS

SPEC = ROOT / "buildozer.spec"
BAT = ROOT / "build distributions.bat"
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"
ANDROID_WORKFLOW = ROOT / ".github" / "workflows" / "android.yml"


def _spec() -> configparser.SectionProxy:
    config = configparser.ConfigParser()
    config.read(SPEC, encoding="utf-8")
    return config["app"]


def _spec_list(app, key: str) -> list[str]:
    return [item.strip().lower() for item in app.get(key, "").split(",") if item.strip()]


def buildozer_files() -> set[str]:
    """The files (relative, with /) Buildozer would package, by its own rules: skip hidden folders and
    files, the exclude_dirs (prefix match on the lowercased path), anything matching an exclude pattern,
    and files whose extension isn't in include_exts (files with no extension always go in)."""
    app = _spec()
    source_dir = (ROOT / app.get("source.dir", ".")).resolve()
    include_exts = _spec_list(app, "source.include_exts")
    exclude_exts = _spec_list(app, "source.exclude_exts")
    exclude_dirs = [d if d.endswith("/") else d + "/" for d in _spec_list(app, "source.exclude_dirs")]
    exclude_patterns = _spec_list(app, "source.exclude_patterns")
    include_patterns = _spec_list(app, "source.include_patterns")

    packaged = set()
    for root, _dirs, files in os.walk(source_dir):
        rel = Path(root).relative_to(source_dir).as_posix()
        rel = "" if rel == "." else rel
        if rel and any(part.startswith(".") for part in rel.split("/")):
            continue
        filtered_root = rel.lower() + "/" if rel else ""
        if filtered_root:
            excluded = any(filtered_root.startswith(d) for d in exclude_dirs)
            if not excluded:
                excluded = any(fnmatch.fnmatchcase(filtered_root, p) for p in exclude_patterns)
            if any(fnmatch.fnmatchcase(filtered_root, p) for p in include_patterns):
                excluded = False
            if excluded:
                continue
        for name in files:
            if name.startswith("."):
                continue
            matched = filtered_root + name if filtered_root else name.lower()
            excluded = any(fnmatch.fnmatchcase(matched, p) for p in exclude_patterns)
            if any(fnmatch.fnmatchcase(matched, p) for p in include_patterns):
                excluded = False
            if excluded:
                continue
            ext = os.path.splitext(name)[1][1:].lower()
            if ext and ((include_exts and ext not in include_exts) or ext in exclude_exts):
                continue
            packaged.add(f"{rel}/{name}" if rel else name)
    return packaged


class AndroidPackageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = buildozer_files()

    def test_every_data_file_is_packaged(self):
        for folder in DATA_FOLDERS:
            on_disk = {p.relative_to(ROOT).as_posix() for p in (ROOT / folder).rglob("*")
                       if p.is_file() and not p.name.startswith(".")}
            self.assertTrue(on_disk, f"{folder}/ is empty")
            self.assertEqual(on_disk - self.files, set(), f"left out of the APK from {folder}/")
        for name in DATA_FILES:
            self.assertIn(name, self.files)

    def test_the_code_and_what_it_needs_are_packaged(self):
        self.assertIn("main.py", self.files)
        for package in ("core", "mobile"):
            for path in (ROOT / "src" / package).rglob("*.py"):
                self.assertIn(path.relative_to(ROOT).as_posix(), self.files)
        self.assertIn("src/assets/fonts/Cinzel.ttf", self.files)
        app = _spec()
        for key in ("icon.filename", "presplash.filename"):
            self.assertTrue((ROOT / app[key].replace("./", "", 1)).is_file(), key)

    def test_saves_and_desktop_only_things_are_left_out(self):
        for name in ("README.md", "CLAUDE.md"):
            self.assertNotIn(name, self.files)
        for prefix in ("src/desktop/", "src/server/", "tests/", "releases/", "src/assets/audio/",
                       "src/assets/video/", "build/", "saves/"):
            self.assertFalse([f for f in self.files if f.startswith(prefix)], prefix)

    def test_the_package_asks_for_what_the_phone_app_needs(self):
        requirements = _spec_list(_spec(), "requirements")
        self.assertEqual(sorted(r.split("=")[0] for r in requirements), ["certifi", "kivy", "python3", "websockets"])
        self.assertIn("INTERNET", _spec().get("android.permissions", ""))  # to join a table


class DesktopBuildTest(unittest.TestCase):
    def test_both_builds_add_every_data_folder_and_file(self):
        bat = BAT.read_text(encoding="utf-8")
        workflow = WORKFLOW.read_text(encoding="utf-8")
        for name in DATA_FOLDERS:
            self.assertIn(f'--add-data "{name};{name}"', bat)
            self.assertIn(f'--add-data "{name};{name}"', workflow)  # Windows
            self.assertIn(f'--add-data "{name}:{name}"', workflow)  # macOS / Linux
        for name in DATA_FILES:
            self.assertIn(f'--add-data "{name};."', bat)
            self.assertIn(f'--add-data "{name};."', workflow)
            self.assertIn(f'--add-data "{name}:."', workflow)

    def test_a_rebuild_never_touches_the_built_apps_saves(self):
        """PyInstaller deletes its output folder, so it mustn't be the one the app is used from."""
        bat = BAT.read_text(encoding="utf-8")
        self.assertIn('--distpath "build\\desktop"', bat)
        self.assertNotRegex(bat, r'(?i)/MIR\b(?<!_internal" /MIR)|\brmdir\b|\brd\b')

    def test_the_builds_run_the_self_check(self):
        self.assertIn("--self-check", BAT.read_text(encoding="utf-8"))
        self.assertIn("--self-check", WORKFLOW.read_text(encoding="utf-8"))
        # The APK's data check is in android.yml, which the release runs.
        self.assertIn("assets/private.tar", ANDROID_WORKFLOW.read_text(encoding="utf-8"))
        self.assertIn("uses: ./.github/workflows/android.yml", WORKFLOW.read_text(encoding="utf-8"))


def _run_python(code: str, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, **env},
                          capture_output=True, text=True, timeout=300)


class FindingTheDataTest(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.user = Path(self.scratch.name) / "user"  # so nothing here touches the real options/saves

    def tearDown(self):
        self.scratch.cleanup()

    def test_self_check_passes_from_source(self):
        result = _run_python("import sys; sys.path.insert(0, 'src'); from core.selfcheck import main; "
                             "raise SystemExit(main())", {"DND_USER_DIR": str(self.user)})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("OK", result.stdout)

    def test_assets_come_from_src_assets_when_run_from_source(self):
        from core.paths import ASSETS_DIR
        self.assertEqual(ASSETS_DIR, ROOT / "src" / "assets")
        self.assertTrue((ASSETS_DIR / "fonts" / "Cinzel.ttf").is_file())

    def test_self_check_fails_without_the_assets(self):
        """A frozen build whose bundle has the data but not assets/ (the desktop app can't start)."""
        bundle = Path(self.scratch.name) / "bundle"
        for name in DATA_FOLDERS:
            shutil.copytree(ROOT / name, bundle / name)
        for name in DATA_FILES:
            shutil.copy(ROOT / name, bundle / name)
        code = (f"import sys; sys.path.insert(0, 'src'); sys.frozen = True; sys._MEIPASS = {str(bundle)!r}; "
                "from core.selfcheck import main; raise SystemExit(main())")
        result = _run_python(code, {"DND_USER_DIR": str(self.user)})
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("assets/fonts/Cinzel.ttf", result.stdout)

    def test_self_check_fails_without_the_data(self):
        empty = Path(self.scratch.name) / "empty"
        empty.mkdir()
        result = _run_python("import sys; sys.path.insert(0, 'src'); from core.selfcheck import main; "
                             "raise SystemExit(main())", {"DND_USER_DIR": str(self.user), "DND_DATA_DIR": str(empty)})
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)

    def test_a_frozen_build_reads_the_data_from_its_bundle(self):
        """What a PyInstaller build sees: sys.frozen set and the data under sys._MEIPASS."""
        bundle = Path(self.scratch.name) / "bundle"
        for name in DATA_FOLDERS:
            shutil.copytree(ROOT / name, bundle / name)
        for name in DATA_FILES:
            shutil.copy(ROOT / name, bundle / name)
        shutil.copytree(ROOT / "src" / "assets" / "fonts", bundle / "assets" / "fonts")  # --add-data "src/assets;assets"
        code = (
            "import sys; sys.path.insert(0, 'src'); sys.frozen = True; "
            f"sys._MEIPASS = {str(bundle)!r}; "
            "import core.paths, core.actions; "
            f"assert core.paths.DATA_DIR == __import__('pathlib').Path({str(bundle)!r}), core.paths.DATA_DIR; "
            "assert core.actions._ACTIONS_DIR.parent == core.paths.DATA_DIR; "
            f"assert core.paths.ASSETS_DIR == __import__('pathlib').Path({str(bundle)!r}) / 'assets'; "
            "from core.selfcheck import main; raise SystemExit(main())"
        )
        result = _run_python(code, {"DND_USER_DIR": str(self.user)})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class MobileSourceTest(unittest.TestCase):
    def test_the_mobile_app_compiles(self):
        """Compiled here even without Kivy installed (Kivy needs Python 3.11 for now); the app itself
        is exercised by tests/test_mobile.py under a Python that has it."""
        sources = [ROOT / "main.py", *(ROOT / "src" / "mobile").rglob("*.py")]
        with tempfile.TemporaryDirectory() as out:
            for i, path in enumerate(sources):
                py_compile.compile(str(path), cfile=str(Path(out) / f"{i}.pyc"), doraise=True)

    def test_core_never_imports_a_ui(self):
        """core/ is shared by the desktop (NiceGUI) and mobile (Kivy) apps, so it can import neither."""
        for path in (ROOT / "src" / "core").rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            for ui in ("nicegui", "kivy", "desktop.", "mobile."):
                self.assertNotIn(f"import {ui}", text, path)
                self.assertNotIn(f"from {ui}", text, path)


if __name__ == "__main__":
    unittest.main()
