# Demons & Despair

**Demons & Despair** is a custom **Tactics/Strategy** tabletop-style RPG, and this repo is
its dedicated online interface: a multiplatform app for building characters and
running battles — solo, at the table with a DM, or eventually online with friends (and
possibly strangers).

The full ruleset lives in [`READABLE_RULES.md`](READABLE_RULES.md) (player-facing) and
[`BATTLE_RULES.md`](BATTLE_RULES.md) (the technical spec the engine actually implements).
This README covers what the *interface* — the app itself — lets you do.

## What the app is built on

A single-page [NiceGUI](https://nicegui.io/) app (Python, running in a real browser engine
under the hood), which can run either as a native desktop window (via `pywebview`) or as an
ordinary web app served over HTTP. There's also a small separate FastAPI/WebSocket server
for the multiplayer chat/session features. See **Running it** below.

## What you can do

### Build and manage characters

- **Character roster** — a grid of every saved character (icon, name, species), with a
  one-click way to add a new one either by importing a character JSON file or by opening
  the character creator.
- **Character creator** — build a brand-new character from scratch: identity (name,
  species, background, appearance, optional portrait/icon), the six battle stats
  (health, strength, defense, speed, technique, support), the six ability scores (vigor,
  dexterity, constitution, intelligence, wisdom, charisma), a rank for each of the 18
  skills, battle settings (initiative bonus, attacks per turn, proficiency bonus, starting
  credits), which elements they start knowing, and — the interesting part — what **kind**
  of character this is: a **player character**, a **DM ally**, an **enemy**, a **CPU
  enemy**, or a **CPU ally** (the CPU kinds get a difficulty dial; enemies get a toggle for
  whether their health bar should be visible in battle).
- **Character sheet** — a tabbed detail view per character:
  - *Overview* — portrait, species/background/appearance, what kind of character it is,
    and (for CPU characters) its difficulty and (for enemies) health-bar-visibility
    settings.
  - *Stats* — the six battle stats and six ability scores with progress bars, plus
    attacks-per-turn.
  - *Skills* — all 18 skills with their bonus, and an editable rank for each.
  - *Actions* — known weapon/attack forms, known multi-hit Actions (with all their
    battle-facing details: range, multipliers, forced movement, ailments, etc.), and a
    tap-to-toggle picker for which elements the character can imbue attacks with.
  - *Locker* — carried items.
  - *Species* — there are no classes: a character's **primary species** determines what it
    can do and a **secondary species** is optional lineage. Six species are built in
    (Human, Dragonborn, Necrowitch, Origin, Puppeteer, Skinwalker — lore in `species/`);
    anything else is a plain creature with no special rules.
  - The DM can individually **lock** any tab of a player character's sheet from the DM
    Operator screen; a player can't open a locked tab and can't unlock it themselves.

### Run battles

- **Two battle modes**: **Tactics**, a full grid-based battle with positioning, movement,
  and facing; and **Strategy**, the same ruleset with the grid stripped out — no
  positioning, everything's always in range — for faster, more abstract fights.
- **Test battles** — from the DM Operator's "Test Battle…" button: pick any characters for
  either team (even the same one on both) and fight it out on temporary copies, so nothing
  that happens is saved to your real characters.
- **Battle setup screen** — pick the mode, pick who's fighting on each side from your
  roster, and (for Tactics) the grid size, then start.
- **In-battle screen** — turn/round tracker, HP and status-effect chips for every
  combatant, a clickable grid (Tactics) showing position and facing, and panels for every
  action a turn can take:
  - **Attack** with a known weapon form, optionally imbuing it with a known element.
  - **Actions** — special multi-hit moves, some of which force movement on the user
    and/or their target(s).
  - **Items** — cure or inflict ailments, buff or debuff stats.
  - **Guard** — trade your evasion for damage resistance.
  - **Pass** — end your turn early, at any point, for free.
  - A live battle log of everything that's happened.
- **Full dice-rolling system** — every roll pops an on-screen roulette that can be spun
  automatically or answered manually if you're rolling a physical die at the table, with
  proper natural-1/natural-20 handling and advantage/disadvantage support throughout.
- **Elemental affinities**, Persona-style — every character can be weak, resistant,
  immune, or absorbent to any of nine elements, discovered in real time as you hit (or get
  hit by) each one.
- **Defense** — whatever damage a character takes is reduced by their Defense stat.
- **CPU-controlled combatants** — a `CPUEnemy` (or a `CPUAlly` fighting for the party)
  plays its own turns automatically: it picks targets and attacks intelligently based on a configurable difficulty (higher means
  it goes after known weaknesses and finishes off low-health targets instead of acting
  randomly), and knows when to guard instead of swinging.

### Run the table (DM tools)

- **DM Operator screen** — a private control panel for the person running the game, with
  panels to: read a manuscript file (`.docx`/`.md`/`.txt`) on-screen, play a video file,
  play voice-line clips (with live subtitles, if provided), see the whole party/enemy
  roster and jump straight into a battle, push text/images to the player-facing display,
  and control background music, ambience, and one-shot sound effects.
- **DM Display** — a second, separate full-screen window meant for a spare monitor or
  projector: a blank display that the DM can push text, an image, or both to at any time,
  for the players to see.
- **Tables (online sessions)** — connect to a multiplayer server by URL, see who else is
  connected, send chat messages (broadcast or to specific people), and push content to any
  open DM Display windows from here too. This is the foundation for the "play with friends
  (and strangers) online" side of the project.

### Everything else

- **Title screen** with an animated logo, background music, and quick links into
  Characters, Tables, and the DM Operator.
- **Persistent settings** — music/ambience/SFX/voice volume and interface language
  (English and Japanese, currently), saved between sessions.
- **A single dark, in-theme visual style** across the whole app.

## What's not built yet

- **Mobile app** — a Kivy-based mobile client is planned but hasn't been started, will start after desktop playtesting has been completed
  (`src/mobile/` is an empty stub).
- **Difficult/dangerous terrain** — the grid supports marking tiles as difficult or
  dangerous, but nothing currently paints a battle grid with them or enforces their
  effects in combat — flat, ordinary tiles only, for now.
- **Actions and Items for CPU enemies** — the battle AI currently only attacks or guards;
  it doesn't use special Actions or Items yet.
- See [`CLAUDE.md`](CLAUDE.md)'s "Pending tasks" for the full up-to-date list.

## Downloading a release

Prebuilt install archives for Windows, macOS, and Linux (and eventually Android) are
published under [`releases/`](releases/) — one subfolder per version, each with its own
`notes.md` and the archives for that version. Every push of a `vX.Y.Z` git tag builds and
publishes a new one automatically via `.github/workflows/release.yml`.

## Running it

Requires Python 3.10+. Install the dependencies listed in `pyproject.toml` (e.g.
`pip install .`), then:

```bash
python src/desktop/main.py
```

opens it as a native desktop window. To run it as an ordinary web app instead (e.g. to
deploy it, or to open it in a plain browser):

```bash
python src/desktop/main.py --web
```

(or set the `DND_WEB=1` environment variable). Note that a few features — native file
pickers for importing characters, manuscripts, or videos — only work in the desktop build.

On Windows, `run_desktop.bat` does the native launch for you, and `build distributions.bat`
walks through packaging a desktop build (via PyInstaller) or a web build for deployment.

### Multiplayer server

The Tables page's online session features talk to a small separate FastAPI/WebSocket
server in `src/server/`. Run it locally with:

```bash
pip install -r requirements-server.txt
python src/server/main.py
```

`render.yaml` describes deploying both the server and a web build of the app to
[Render](https://render.com/).

## Credits

- **Title theme** — "Atmosphere Cave (Loop)" by Julius Galla, from [freesound.org](https://freesound.org).
  It plays on the title screen, which also shows this credit (the text comes from the `credits`
  field of `src/assets/audio/music/title_theme/title_theme.json`).
