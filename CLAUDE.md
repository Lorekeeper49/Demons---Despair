# Demons & Despair — Project Notes

## Stack

- **Desktop**: NiceGUI (Python local GUI via pywebview) + FastAPI under the hood
- **Server/API**: FastAPI + WebSockets (future)
- **Mobile**: Kivy (deferred — not yet started)
- **Build**: PyInstaller (desktop), Buildozer via WSL (Android), kivy-ios on macOS (iOS)

## Key directories

```
src/
  core/           — shared models, store, battle engine, audio resolution, i18n, constants
  desktop/        — NiceGUI pages, audio, theme, state, lifecycle
    pages/        — one view per route, mounted as ui.sub_pages() by app_shell.py
  mobile/         — Kivy app (stub, not started)
assets/           — fonts, images, audio/{music,ambience,sounds,voicelines}
translations.json — i18n strings (project root, NOT src/)
BATTLE_RULES.md   — the combat ruleset core/battle.py implements (project root)
build distributions.bat — interactive build menu (desktop/Android/iOS/web)
```

## Conventions

- `DemonCharacter` uses `object.__setattr__` in `__init__` to avoid triggering `save_characters()` on every field assignment. Battle-transient fields (`ally`, `action_points`, `action_meter`, `evasion_class`, `attacks_remaining`, `guarding`, `ailments`, `stat_modifiers`, `discovered_elements`) follow the same pattern when `core.battle.Battle` mutates them, and are excluded from `__iter__`'s export.
- Stored attribute spellings are intentional typos that must be preserved: `proficency_bonus`, `proficencies`.
- `proficencies` is `dict[str, int]` (skill → rank multiplier, e.g. `{"Stealth": 2}`).
- `_animate_word` is an infinite async coroutine — wrap in `asyncio.create_task` and `task.cancel()` to stop; under the SPA (see below), pair it with `desktop.lifecycle.cancel_on_unmount()` or it leaks when the view is navigated away from.
- `animate_roulette` is the same pattern, also stopped via `task.cancel()` — **not** `task.throw()`, which `asyncio.Task` doesn't actually support (this was documented wrong for a while; nothing called it until `prompt_roll` did). The caller sets `label.text` to the final value itself after cancelling — see `core.models.prompt_roll` for the pattern.
- NiceGUI pages target `.q-page` (not `body`) for flex column layout.
- The app is a single page (`desktop/pages/app_shell.py`'s `ui.sub_pages()`); everything under `desktop/pages/` except `dm_display.py` is a plain view function, not a `@ui.page`. `ui.navigate.to("/whatever")` already detects `ui.sub_pages()` and routes client-side. `dm_display.py` stays a real separate page since it's meant to open in its own window on a second monitor.
- Audio elements are injected once per real session via `app.on_connect` → `setup_persistent_audio(client)`; since the app is single-page, "once per session" now really does mean once.

## Pending tasks

- [ ] **Character creator** (`src/desktop/pages/character_creator.py`) — page exists but shows a placeholder label. Needs full implementation.
- [ ] **Kivy mobile app** (`src/mobile/`) — directory is a stub. Entire mobile version not yet started.
- [ ] **`buildozer.spec`** — required for Android builds via `build distributions.bat`. Does not exist yet.
- [ ] **Attacks-per-turn** — how many attacks a combatant gets per turn is explicitly undecided (see BATTLE_RULES.md); the engine treats it as a configurable number rather than a hard-coded guess.
- [ ] **Counter mechanic** — BATTLE_RULES.md flags this as an interpretation (trigger chance, form/bonus used) since the source rules didn't fully pin it down; revisit if it turns out wrong.
