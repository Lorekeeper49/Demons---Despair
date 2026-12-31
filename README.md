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
for the multiplayer chat/session features, and a phone app (Android/iOS) built with
[Kivy](https://kivy.org/) that shares the same game engine. See **Running it** below.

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
  enemy**, or a **CPU ally** (the CPU kinds get a level from 1 to 10; enemies get a toggle for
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
    can do and a **secondary species** is optional lineage. Seven species are built in
    (Human, Dragonborn, Necrowitch, Origin, Puppeteer, Skinwalker — lore in `species/` — and
    **Demon**, which only the computer plays); anything else is a plain creature with no special
    rules. A demon is one **type** of demon (`demons/`), which gives it its only two attacks — a
    light one and a strong one that uses two attacks — and it has Actions no one else can learn.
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
- **Terrain** — paint Difficult, Dangerous and void tiles onto the map when setting up a Tactics
  battle. Difficult tiles cost extra movement, Dangerous ones hurt to enter, and characters route
  around void and each other.
- **CPU-controlled combatants** — a `CPUEnemy` (or a `CPUAlly` fighting for the party)
  plays its own turns automatically, at a level from 1 (Random) to 10 (Adaptive Oracle). Each level
  is defined by what it's allowed to know about the party: it learns by watching, from affinities
  and Actions up to approximate stats and health, never exactly, and never the party's items. From
  level 4 they work as a team. Every step a CPU takes is paced so you can follow it: the
  **Enemy Speed** setting picks how long it waits, or has it wait for your click.

### Run the table (DM tools)

- **DM Operator screen** — a private control panel for the person running the game, with
  panels to: read a manuscript file (`.docx`/`.md`/`.txt`) on-screen, play a video file,
  play voice-line clips (with live subtitles, if provided), see the whole party/enemy
  roster and jump straight into a battle, push text/images to the player-facing display,
  and control background music, ambience, and one-shot sound effects.
- **Call a roll** — also on the DM Operator screen: pick a check (a skill, an ability, initiative or a
  plain die), tick who makes it, give anyone advantage or disadvantage, and press *Call roll*. Each
  player gets the roll prompt on their own computer if you're both connected in Tables (otherwise on
  yours), and results come back marked against your DC, which players never see.
- **DM Display** — a second, separate full-screen window meant for a spare monitor or
  projector: a blank display that the DM can push text, an image, or both to at any time,
  for the players to see.
- **Tables (online sessions)** — connect to a multiplayer server by URL, see who else is
  connected (tick *I'm the DM* when joining if you are), and push content to any open DM Display
  windows from here too. Once you're connected it shows a QR code: scan it with a phone's camera to
  open the phone app with the table's address filled in. This is the foundation for the "play with friends
  (and strangers) online" side of the project.

- **Your characters at a table** — on the Tables screen (computer or phone), players tick which of their
  characters they're using, and can open each one's sheet from there. The DM Operator then lists them
  under *At the table*. Nobody's in the party until the DM presses *Add to party*; battles and rolls use
  that party. Tab locks, Action changes and what happens in a battle reach the player's own app and are
  saved there, and the player makes their own rolls on it.
- **Battles at a table** — when the DM starts a battle, it opens by itself on every player's phone or
  computer. Players put their characters in the start zone and play their own turns there (moving, attacks,
  Actions, items, guarding, changing form), and watch everyone else's as they happen. They see only what the
  table would: no enemy stats, affinities once they're found out, and no health for an enemy whose bar is
  hidden. The DM can press *Play it here instead* to take a turn for a player, and plays the turns of
  anyone who's lost their connection. Test battles stay on the DM's screen.
- **Sound at a table** — what the DM plays in the DM Operator (music, ambience, sound effects, voice lines) is
  heard on every player's phone or computer too, in step with the DM's. The files go through the table's
  server (up to 100 MB each) and are kept by the players' apps, so a song is only sent once. Players can turn it
  off on the Tables screen; the Music panel shows whether each player's app is ready.
- **Chat** — while you're at a table, everyone in it can write to everyone else, from any screen:
  press the chat button in the corner (on a phone, *Chat* at the top). The list shows the DM and all
  the players, each with a tick. Everyone is ticked to begin with; untick anyone, the DM included, and
  they don't get what you send. After that it stays between the people ticked: someone who joins later
  isn't in it until you tick them. Whoever gets a private message sees who else got it.

### Everything else

- **Title screen** with an animated logo, background music, and quick links into
  Characters, Tables, and the DM Operator.
- **Persistent settings** — music/ambience/SFX/voice volume and interface language
  (English and Japanese, currently), saved between sessions.
- **A single dark, in-theme visual style** across the whole app.

### On a phone

The phone app (`src/mobile/`, Kivy) runs the same engine and rules as the desktop app, laid out
for a touch screen:

- **Character roster** and **character sheets** — every tab (tabs the DM has locked stay locked),
  with the same pickers for weapons/forms, traversal form, known elements, shapeshifts (searchable)
  and Actions.
- **Battles and test battles**, laid out like the desktop's: an Attack / Action / Item / Take control
  / Guard button each opens its own panel; on a Tactics map (paint the terrain when setting up) your
  movement ring is always lit, so tap a lit tile to move there (it only counts once you attack or use
  an Action), tap someone to make them your target (their card, with the affinities you know, shows
  under the panel) and hold on anyone to see their affinities. Hits, heals, ailments and misses float
  over whoever they happen to. Strategy battles work the same without the map. Actions take per-hit
  elements and several targets, area ones are aimed on the map, and items, traversal forms,
  shapeshifts, taking control, sprinting, flying and guarding are all there. CPU turns play out step
  by step at the enemy speed you pick (or tap Next), and every person's roll comes up in a roulette
  popup you can answer with a physical die.
- **Tables & chat** — join a table by scanning the QR code on the DM's Tables screen with the phone's
  camera (Android), or by its address, and chat with everyone in it. When the DM calls for
  a roll, its prompt comes up on the phone, whatever screen is showing. When the DM starts a battle, the phone
  goes to it, and you play your characters' turns there (*Battle* at the top takes you back to it).
- **Importing characters** — on the computer, press *Export* on a character's sheet and send the
  `.json` file to the phone (email, a chat app, a cloud drive). Then, on the phone, go to *Characters*,
  then *Import characters*, and pick the file or paste what's in it.
- Characters are kept in the phone's own storage for the app.

## What's not built yet

- **The rest of the phone app** — it has the roster, sheets, battles, importing characters, table
  chat and the DM's roll calls; the DM Operator, the character creator and music are desktop-only for
  now. Characters go from a computer to a phone through an exported file, but not back yet.
- See [`CLAUDE.md`](CLAUDE.md)'s "Pending tasks" for the full up-to-date list.

## Downloading a release

Prebuilt install archives for Windows, macOS, and Linux (and an Android APK) are
published under [`releases/`](releases/) — one subfolder per version, each with its own
`notes.md` and the archives for that version. Every push of a `vX.Y.Z` git tag builds and
publishes a new one automatically via `.github/workflows/release.yml`.

## Running it

Requires Python 3.10+. Install the dependencies listed in `pyproject.toml` with
`pip install .` (this installs only the dependencies — the app runs from this folder), then:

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
walks through packaging a desktop build (via PyInstaller), an Android build or a web build.

Every build carries the game data (`actions/`, `demons/`, `forms/`, `shapeshifts/`, `species/`
and `translations.json`) along with the code. A desktop build checks it has all of it with
`"Demons and Despair.exe" --self-check` (`build distributions.bat` and the release workflow run
this after every build; it exits 1 and says what's missing if anything is). The release
workflow checks the Android package the same way.

### The phone app

Kivy needs Python 3.11 for now (it isn't out for 3.14/3.15 yet). Try it on a computer in a
phone-sized window:

```bash
py -3.11 -m pip install kivy websockets
py -3.11 src/mobile/main.py
```

On a computer it uses the same `saves` folder as the desktop app. Builds:

- **Android** — `buildozer.spec` at the project root. Pushing a `vX.Y.Z` tag builds the APK on
  GitHub; locally, Buildozer needs Linux (on Windows, WSL: option 2 of `build distributions.bat`).
- **iOS** — on a Mac with [kivy-ios](https://github.com/kivy/kivy-ios):
  `toolchain build python3 kivy` and `toolchain pip install websockets certifi`, then `toolchain create DemonsAndDespair .` in the project root.

### Multiplayer server

The Tables page's online session features talk to a small separate FastAPI/WebSocket
server in `src/server/`. Run it locally with:

```bash
pip install -r requirements-server.txt
python src/server/main.py
```

**On your own Wi-Fi:** with that running, connect the desktop app to `localhost:8765` as the DM, and
scan the QR code it shows with a phone on the same network (let Python through the Windows firewall
on private networks if it asks).

**On Render**, so people can join from anywhere:

1. Push the project to GitHub, sign in at [render.com](https://render.com/) and choose *New → Web Service*,
   then this repository (Render asks GitHub for access to it if it's private).
2. Pick a name (it becomes the address), branch `main`, language *Python 3* and the *Free* instance type.
   - Build command: `pip install -r requirements-server.txt`
   - Start command: `python -m uvicorn server.main:app --host 0.0.0.0 --port $PORT`
   - Environment variables: `PYTHON_VERSION` = `3.12.8`, `PYTHONPATH` = `src`
3. Once it's live, opening its address shows `{"status":"ok","clients":[]}`. Type that address into
   Tables, tick *I'm the DM*, and connect.

A free server sleeps after 15 minutes with nobody connected and takes about a minute to wake: the apps
keep trying for two minutes. While anyone's at the table it stays awake, though Render may restart a free
one at any time, and then everyone has to connect again. **Anyone with the address can join**, and opening
it shows the names of who's connected, so only give it to your players.

`render.yaml` describes the same server for Render's Blueprints, along with a web build of the app. A
Blueprint makes both, and they share one allowance of free hours.

### Tests

```bash
python -m unittest discover -s tests -t .
py -3.11 -m unittest tests.test_mobile
```

The first runs everything except the phone app, which is skipped without Kivy; the second plays
through the phone app in a real window (it never touches your saved characters).

## Credits

- **Title theme** — "Atmosphere Cave (Loop)" by Julius Galla, from [freesound.org](https://freesound.org).
  It plays on the title screen, which also shows this credit (the text comes from the `credits`
  field of `src/assets/audio/music/title_theme/title_theme.json`).
