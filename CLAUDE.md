# Demons & Despair — Project Notes

## Stack

- **Desktop**: NiceGUI (Python local GUI via pywebview) + FastAPI under the hood
- **Server/API**: FastAPI + WebSockets (future)
- **Mobile**: Kivy (deferred — not yet started)
- **Build**: PyInstaller (desktop), Buildozer via WSL (Android), kivy-ios on macOS (iOS)

## Key directories

```
src/
  core/           — shared models, store, battle engine, ailment rules, audio resolution, i18n, constants
  desktop/        — NiceGUI pages, audio, theme, state, lifecycle
    pages/        — one view per route, mounted as ui.sub_pages() by app_shell.py
  mobile/         — Kivy app (stub, not started)
  assets/         — fonts, images, video, audio/{music,ambience,sounds,voicelines} (under
                    src/, NOT project root — main.py resolves it via Path(__file__).parent.parent)
translations.json — i18n strings (project root, NOT src/)
BATTLE_RULES.md   — the technical combat ruleset core/battle.py implements (project root)
READABLE_RULES.md — the same ruleset, player-facing prose (project root); the authoritative
                    source when the two disagree — BATTLE_RULES.md gets corrected to match
build distributions.bat — interactive build menu (desktop/Android/iOS/web)
.github/workflows/release.yml — pushing a tag like v1.2.0 builds desktop install archives
                    (Windows/macOS/Linux via PyInstaller, mirroring this .bat file's Desktop
                    step) plus an Android APK once buildozer.spec exists, and commits them
                    into releases/<tag>/ on main along with an auto-generated notes.md
releases/         — one subfolder per released version (notes.md + install archives),
                    committed to the repo by the release workflow; releases/TEMPLATE.md is
                    a hand-written notes.md starting point if you'd rather not use the
                    auto-generated commit-log one for a given release
```

## Conventions

- `DemonCharacter` uses `object.__setattr__` in `__init__` to avoid triggering `save_characters()` on every field assignment. Battle-transient fields (`ally`, `action_points`, `action_meter`, `evasion_class`, `attacks_remaining`, `guarding`, `ailments`, `stat_modifiers`, `discovered_elements`) follow the same pattern when `core.battle.Battle` mutates them, and are excluded from `__iter__`'s export. `attack_limit` (attacks per turn) and `DemonEnemy`'s `CPU_diff` are NOT battle-transient — they're permanent settings edited via normal assignment (so they save) despite being set with `object.__setattr__` inside `__init__` itself (that part's only to dodge the redundant save on construction, same as every other field there).
- `DemonEnemy(DemonCharacter)` (`core/models.py`) is a CPU-controlled combatant — requires `CPU_diff` (a small positive int, roughly 1..5+, higher = smarter), and has `veins_shown` (bool, default `True`, purely cosmetic — whether its health bar should be visible to players; the engine never reads it). `core.battle.Battle.take_ai_turn()` plays its turns automatically; `core.models.prompt_roll()` detects it via `isinstance` and rolls off the RNG instead of opening a dialog. See BATTLE_RULES.md's "AI (CPU-controlled enemies)" section — it's explicitly a v1 heuristic (attacks/guard/movement only, no Actions or Items), not a spec'd system.
- `Battle.pass_turn(character)` ends a turn unconditionally at any point (unlike `guard()`, which only works before you've acted) — the desktop battle UI's "End Turn" button calls this rather than `next_turn()` directly, so it goes through the same not-your-turn validation and logging every other action does.
- `core/ailments.py` is a static lookup table (`AILMENT_RULES: dict[str, AilmentRule]`) that `core.battle.Battle` reads from — adding a new ailment's *behavior* means adding/editing an `AilmentRule` entry there, not touching `battle.py`'s hit-resolution code. See BATTLE_RULES.md's "Ailments" and "Technical moves" sections for what each field does. `DemonCharacter.taunted_by` is the one ailment that needs character-level state beyond the plain `(name, turns)` tuple (TAUNTED's forced target) — it's battle-transient, kept in sync by `Battle._add_ailment`/`_remove_ailment`, which every ailment add/remove path should go through rather than mutating `character.ailments` directly.
- Stored attribute spellings are intentional typos that must be preserved: `proficency_bonus`, `proficencies`.
- `proficencies` is `dict[str, int]` (skill → rank multiplier, e.g. `{"Stealth": 2}`).
- `_animate_word` is an infinite async coroutine — wrap in `asyncio.create_task` and `task.cancel()` to stop; under the SPA (see below), pair it with `desktop.lifecycle.cancel_on_unmount()` or it leaks when the view is navigated away from.
- `animate_roulette` is the same pattern, also stopped via `task.cancel()` — **not** `task.throw()`, which `asyncio.Task` doesn't actually support (this was documented wrong for a while; nothing called it until `prompt_roll` did). The caller sets `label.text` to the final value itself after cancelling — see `core.models.prompt_roll` for the pattern.
- NiceGUI pages target `.q-page` (not `body`) for flex column layout.
- The app is a single page (`desktop/pages/app_shell.py`'s `ui.sub_pages()`); everything under `desktop/pages/` except `dm_display.py` is a plain view function, not a `@ui.page`. `ui.navigate.to("/whatever")` already detects `ui.sub_pages()` and routes client-side. `dm_display.py` stays a real separate page since it's meant to open in its own window on a second monitor.
- Audio elements are injected once per real session via `app.on_connect` → `setup_persistent_audio(client)`; since the app is single-page, "once per session" now really does mean once.
- **Segmented/looping "song" music system** (`core/music_song.py`, `core/music_library.py`, `desktop/music_player.py`) is a second, separate music system from the simple looping `bg-music` channel in `desktop/audio.py` (still used by the title screen) — see `src/assets/audio/music/template/how the music works.txt` for the format it implements. A "song" is a JSON file (parsed by `core.music_song.load_song`) describing 1+ audio segments living alongside it; segments/loop-regions are referenced in place (not copied — `core.music_library` just remembers the JSON path) and served through a token-gated route (`desktop/music_player.register_song_file_route`, called once from `desktop/main.py`) rather than a raw-path query param, since exposing "serve any filesystem path" would be a path-traversal hole once the app runs in `--web` mode. Playback itself is real Web Audio API (not `<audio>` tags) — `AudioBufferSourceNode`s precisely `.start(when)`/`.stop(when)` scheduled for gapless segment transitions and frame-accurate loop points, all routed through one persistent `SoundTouchNode` (from `@soundtouchjs/audio-worklet`, loaded off jsDelivr at `https://cdn.jsdelivr.net/npm/@soundtouchjs/audio-worklet@2.1.1/+esm` + its `.dist/soundtouch-processor.js` worklet) so pitch and speed are fully independent of each other and of each other's effect on gaplessness (verified live — see the JS engine class `DndMusicPlayer` in `desktop/music_player.py`'s `_ENGINE_JS`). Every control (`play_segment`, `toggle_pause`, `stop`, `continue_to_segment`, `set_loop`, `stop_looping`, `set_volume`, `set_pitch`, `set_speed`) is a plain importable async function, not just a button handler — that's the entire "events" system the format doc mentions; an external script fires the same "buttons" by calling these directly. `music_library.json` (project root, gitignored like `options.json`) persists the list of known song JSON paths.

## Pending tasks

- [x] **Character creator** (`src/desktop/pages/character_creator.py`) — v1 implemented: identity, the 10 base stats, battle-config fields (`initiative_bonus`, `speed`, `attack_limit`, `proficiency_bonus`, `credits`), player-vs-CPU-controlled (`DemonEnemy` + `CPU_diff`), known elements. Does NOT yet build `known_forms`/`actions`/`locker`/`attachments` — those still only arrive via JSON import or hand-editing a save; add dedicated builder UIs for them later.
- [x] **Attacks-per-turn** — resolved: it's each character's own `attack_limit` stat (default 1), not a battle-wide setting. Editable on the character sheet (Overview tab) and in the character creator.
- [x] **Battle AI** (`Battle.take_ai_turn()`, `DemonEnemy`) — v1 implemented per BATTLE_RULES.md's "AI (CPU-controlled enemies)" section. Attacks and guards only; doesn't use Actions or Items yet. Revisit the heuristic (targeting, guard threshold, element choice) if it plays badly.
- [ ] **Kivy mobile app** (`src/mobile/`) — directory is a stub. Entire mobile version not yet started.
- [ ] **`buildozer.spec`** — required for Android builds via `build distributions.bat`. Does not exist yet.
- [x] **Counter mechanic** — resolved by READABLE_RULES.md: a miss always gives one counter attempt (still true), and a natural-1 miss specifically gives that counter **advantage** rather than skipping it — corrected from an earlier wrong assumption that natural 1 meant no counter at all.
- [ ] **JSON character import doesn't handle `DemonEnemy`** — `desktop/pages/characters.py`'s `_pick_and_import` always constructs a plain `DemonCharacter(**data)`; importing an exported `DemonEnemy` (which has a `CPU_diff` key) will raise a `TypeError`. Not hit yet since nothing exports `DemonEnemy` to JSON either, but worth fixing before that's a real workflow.
- [x] **Segmented/looping music system** — implemented per `how the music works.txt` (see the Conventions entry above). The song-format parsing (`core/music_song.py`) has full unit test coverage, and the Web Audio engine's scheduling/looping/pitch/speed/pause logic was verified live end-to-end (including gapless loop-boundary handoffs) via the browser tool, as was every control in the DM Operator's rebuilt Music panel. **Not verified**: the actual native-file-dialog import click (that's an OS dialog, unreachable from the same tooling used to test everything else — the same limitation every other native picker in this app already has); a real perceptual listen-test of pitch/speed quality (SoundTouchNode is a real, working library, but I can't judge audio fidelity myself); and the "best-effort" boundary-time correction when speed is changed mid-playback of an already-scheduled segment (documented in `_applySpeed`'s comment; a full reschedule would be more correct but wasn't necessary for the cases tested).
