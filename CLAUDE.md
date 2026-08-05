# Demons & Despair — Project Notes

## Stack

- **Desktop**: NiceGUI (Python local GUI via pywebview) + FastAPI under the hood
- **Server/API**: FastAPI + WebSockets (future)
- **Mobile**: Kivy (deferred — not yet started)
- **Build**: PyInstaller (desktop), Buildozer via WSL (Android), kivy-ios on macOS (iOS)

## Key directories

```
src/
  core/           — shared models, store, audio resolution, i18n, constants
  desktop/        — NiceGUI pages, audio, theme, state
    pages/        — one file per route
  mobile/         — Kivy app (stub, not started)
assets/           — fonts, images, audio/{music,ambience,sounds,voicelines}
translations.json — i18n strings (project root, NOT src/)
build distributions.bat — interactive build menu
```

## Conventions

- `DemonCharacter` uses `object.__setattr__` in `__init__` to avoid triggering `save_characters()` on every field assignment.
- Stored attribute spellings are intentional typos that must be preserved: `proficency_bonus`, `proficencies`.
- `proficencies` is `dict[str, int]` (skill → rank multiplier, e.g. `{"Stealth": 2}`).
- `_animate_word` and `animate_roulette` are infinite/finite async coroutines — wrap in `asyncio.create_task` and cancel/throw to stop.
- `animate_roulette` stops via `task.throw(StopTaskWithValue(index_or_string))`.
- NiceGUI pages target `.q-page` (not `body`) for flex column layout.
- Audio elements are injected once per client session via `app.on_connect` → `setup_persistent_audio(client)` so they survive SPA navigation.

## Pending tasks

- [ ] **Fix music persistence across navigation** — audio elements still get destroyed on page change because `title.py` still calls `setup_audio_elements()` (injects page-scoped HTML) and `main.py` is missing the `@app.on_connect` hook. Move setup to `app.on_connect` using `setup_persistent_audio(client)` from `audio.py`.
- [ ] **Character creator** (`src/desktop/pages/character_creator.py:21`) — page exists but shows a placeholder label. Needs full implementation.
- [ ] **Kivy mobile app** (`src/mobile/`) — directory is a stub. Entire mobile version not yet started.
- [ ] **`buildozer.spec`** — required for Android builds via `build distributions.bat`. Does not exist yet.
