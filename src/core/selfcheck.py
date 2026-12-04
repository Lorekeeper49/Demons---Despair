"""Does this build have its game data (and the assets it needs to start)? `data_report()` counts what loaded from DATA_DIR (core/paths.py);
`main()` prints it and returns 1 if anything is missing. The desktop build runs it with
`--self-check` (release.yml does, right after building), and so can anyone with a build in hand."""
from core.paths import ASSETS_DIR, DATA_DIR, DATA_FILES, DATA_FOLDERS, data_path

# Assets both apps need to start (the desktop app serves ASSETS_DIR; both use the title font).
REQUIRED_ASSETS = ("fonts/Cinzel.ttf",)


def data_report() -> dict[str, int]:
    """How many of each kind of thing loaded (0 = missing)."""
    from core.actions import ACTION_POOL
    from core.attack_forms import ATTACK_FORM_POOL, ORIGIN_FORM_POOL
    from core.demons import DEMON_TYPES
    from core.i18n import TRANSLATIONS
    from core.shapeshifts import SHAPESHIFT_POOL

    return {
        "actions": len(ACTION_POOL),
        "attack forms": len(ATTACK_FORM_POOL),
        "origin forms": len(ORIGIN_FORM_POOL),
        "demon types": len(DEMON_TYPES),
        "shapeshifts": len(SHAPESHIFT_POOL),
        "species lore": len(list(data_path("species").glob("*.md"))),
        "translations": len(TRANSLATIONS),
    }


def missing() -> list[str]:
    """Data folders/files that aren't where DATA_DIR says, and kinds of thing that loaded none."""
    gone = [name for name in (*DATA_FOLDERS, *DATA_FILES) if not data_path(name).exists()]
    gone += [f"assets/{name}" for name in REQUIRED_ASSETS if not (ASSETS_DIR / name).is_file()]
    return gone + [kind for kind, count in data_report().items() if count == 0]


def main() -> int:
    print(f"Game data in {DATA_DIR}, assets in {ASSETS_DIR}")
    try:
        for kind, count in data_report().items():
            print(f"  {kind}: {count}")
        problems = missing()
    except Exception as exc:  # a data file that's there but broken
        print(f"FAILED: {exc}")
        return 1
    if problems:
        print("MISSING: " + ", ".join(problems))
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
