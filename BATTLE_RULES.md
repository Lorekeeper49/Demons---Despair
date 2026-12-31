# Battle Rules

This document is the source of truth for combat. Where the implementation had to make a
judgment call on something not fully pinned down, that's called out explicitly as an
**Assumption** — flag it if it's wrong and it gets corrected in one place.

Everything below describes a **Tactics** battle. A **Strategy** battle is the same battle
with the grid removed: there is no movement, no positions, and every action is always
considered in range. Anywhere a rule below depends on position, distance, or movement, it
simply doesn't apply in Strategy.

How many attacks a combatant gets per turn is each character's own `attack_limit` stat
(defaults to 1) — not a battle-wide setting. It's edited on the character sheet.

## Characters

Every combatant is a `DemonCharacter` or one of its four subclasses. The class fixes two things
and nothing else: **which side the character fights for**, and **who makes its decisions**.

| Class | Side | Decisions made by |
|---|---|---|
| `DemonCharacter` | party | the player — rolls their own dice in a dialog |
| `DemonAlly` | party | the DM — the DM rolls through the same dialog |
| `DemonEnemy` | enemy | the DM |
| `CPUEnemy` (a `DemonEnemy`) | enemy | the CPU — `Battle.take_ai_turn()`, at level `CPU_diff` |
| `CPUAlly` (a `CPUEnemy`) | party | the CPU, same AI, fighting for the party |

Ask a character its side with `.ally` and its control with `.controller` / `.is_cpu`, never with
`isinstance` — `CPUAlly` is a `DemonEnemy` by inheritance yet fights for the party. A battle's
`allies` list must contain only party-side characters and its `enemies` list only enemy-side
ones; `Battle` refuses anything else rather than reassigning someone's side.

**Ability scores** (roleplay; they play no part in combat resolution except Dexterity, below):
`vigor` (DnD's Strength, renamed so it isn't confused with the battle stat `strength`),
`dexterity`, `constitution`, `intelligence`, `wisdom`, `charisma`. Every skill (the usual DnD
set, with Arcana renamed **Ethereal**) is based on one of them, and a character holds a rank for
every skill (−1 = incompetent, 0 = untrained, ½ = half proficiency, 1 = proficient, 2 = expertise):
`skill bonus = ability bonus + ⌊proficiency_bonus × rank⌋ + custom bonus` (rounded down, so half
proficiency on a +3 proficiency bonus adds 1), where the custom bonus
(`skill_bonuses`, 0 unless set) is a per-skill extra for anything else that adds to it (a
feat, an item, a blessing), and `ability bonus = (score − 10) // 2`,
so incompetence subtracts the proficiency bonus.

**Battle stats**: `health` (the max-health stat; current HP is a separate value, always kept
between 0 and max), `strength`, `defense`, `speed`, `technique`, `support`. Each stat, ability
or battle, has its own exp and levels up the same way (`increase_stat`: raising a stat by one
costs its current value + 1 exp, leftovers carry over; raising `health` also heals by the same
amount). **Evading trains speed:** whenever an attack (or counter) misses a character even though
its to-hit result was **over 10** (`EVASION_ROLL_OVER`), that character gains **1 speed exp**
(`EVASION_SPEED_EXP`, `Battle._note_evasion`). A natural 1 (−20) never counts, and nor does a missed
heal on a teammate.

Every character has a `species` and an optional `secondary_species` — see "Species" below.

**Evasion class** — the number an attacker's d20 has to beat — is the target's **battle
Dexterity** (Dexterity plus any active item buffs/debuffs to it), read live rather than stored.
Guarding still drops it to 0.

### Defense

Defense reduces damage taken: `damage taken = max(damage − defense, ⌈damage × MIN_DAMAGE_FRACTION⌉)`
(`Battle.defended_damage`; `MIN_DAMAGE_FRACTION` = 0.05, user's decision 2026-12-12), applied last, to the
whole-number damage that's left after the d100 roll, the form multiplier, criticals, technical
moves, ailment amplifiers, and the target's elemental affinity (so a Weakness doubles the damage
*before* Defense is subtracted). It uses the **battle** value, so an item buffing Defense counts.
It never turns a hit into healing, and it doesn't touch Absorb or healing, only damage. **Minimum
damage:** however high the Defense, a hit still does 5% of its damage before Defense, rounded up — so
any hit that would do damage does at least 1. A hit that does nothing anyway (an Immunity's 0) stays 0.

**What counts as "damage taken":** every point of damage a character takes, not just weapon hits:
counter-attacks, Reflect (the *attacker* takes the reflected damage minus *their own* Defense), falls,
Dangerous ground and explosions. **Except damage over time:** the ticks of BURN and POISON ignore
Defense (`_apply_damage(..., ignore_defense=True)`), since high Defense used to cancel them entirely.
They still follow affinities.

**Consequence worth knowing:** because it's a flat subtraction, a character whose Defense is at
least as high as the largest hit they can take only ever takes the 5% minimum — so a battle between
two such sides drags on a long time. The engine doesn't treat that as an error; the battle screen stops
auto-playing CPU turns after 200 in a row and hands control back.

## Species

There are **no classes**. What a character can do is determined by its **primary species**
(required). A character may also have a **secondary species** (cross-species children exist and
are common) — it is lineage only: it never grants or removes an ability. A primary species that
isn't one of the seven below is just a plain creature (a wolf, a goblin) with no species rules. The
lore for each species lives in `species/*.md`; the rules below live in code in `core/species.py`,
as editable tables.

**Where forms come from.** Ready-made forms are JSON files under the project's `forms/` folder, one
form per file (the form's fields as keys: `name`, `description`, `range`, `bonus`,
`damage_multiplier`, ...), in `human/`, `origin/` and `dragonborn/`, with `bare_hands.json` beside them (the folders are only for
tidiness; every file under `forms/` is read). A file with a `type` (`TRAVERSAL` or `BATTLE`) is an
origin form and goes in `ORIGIN_FORM_POOL`; any other is an attack form and goes in
`ATTACK_FORM_POOL`. A form's optional `can_equip` is the list of species that can equip it (empty =
every species); a species learns from the pool named by its `form_pool` (`"weapons"` = attack forms,
`"origin"` = origin forms), only the forms its species can equip. A form's `innate_for` lists species
that don't learn it at all: every character of those species always has it, can't forget it, and an
old save gets it on load (`innate_forms`) — others may still learn it if `can_equip` allows. `["ALL"]` builds it into everyone but Demons. Optional fields: `element` (the form always hits with
that element: no imbuing, no AP), `melee_damage_multiplier` (extra damage when used within 1 tile;
Tactics only, since nobody has a position in Strategy), and on traversal forms `speed_bonus`,
`movement` (`walk`, `fly` or `burrow`) and `affinities`. `filter_attack_forms(species=, ranged=,
multi_attack=, element=)` and `filter_origin_forms(species=, form_type=, ranged=, movement=)` query
the pools. A bad file (invalid JSON, an unknown field, a cost below 1, a bad type, element, movement
or affinity, a name used twice) raises a `ValueError` naming it when the app starts. **Every number in
these files is a placeholder** for the DM to fill in (bonus 0, damage ×1.0 for most), and
the Origin forms' names are too.

**Elements and forms are separate things.** Each species can know only so many *elements* (the
ones it can imbue its attacks with), and its *forms* are the attack forms it uses. Species rules are
checked when a character is created or its elements/forms are edited; a save that already breaks
them is never rejected.

| Species | Elements it can know | Forms |
|---|---|---|
| **Human** | up to 3 (placeholder) | Its eight built-in weapons (see below), plus custom ones. No innate magic. |
| **Dragonborn** | all 9, always | One element form per element, always (innate). |
| **Necrowitch** | up to 3 (placeholder) | Bare Hands; its own built-in weapons are **still to be decided**. Custom ones: 1 per 25 Strength, at most 8. |
| **Origin** | up to 3 (placeholder) | The Origin attack, always (innate), plus any of the traversal forms. |
| **Puppeteer** | up to 3 (placeholder) | Bare Hands, plus custom ones. |
| **Skinwalker** | up to 3 (placeholder) | Bare Hands in its own body; in a shapeshift, that creature's attacks. |
| **Demon** | up to 3 (placeholder) | Only its demon type's two: a light one (1 attack) and a strong one (2 attacks). CPU only. |

**Weapons are built into a species**, not picked from a list. **Everyone but a Demon has Bare Hands**: every
other species, plain creatures included (a Skinwalker in a shapeshift uses that creature's attacks
instead). Every **Human** also has the same Battleaxe, Spear, Sword, Bow, Whip, Maul and Mace
(`forms/human/`). To give a species its own, add files with that species in `innate_for`.

**Custom forms** are a character's own (`DemonCharacter.add_custom_form`), for what the story gives them:
a weapon no file has, or their own version of a built-in one (same name, other numbers). Made or imported
on the sheet's Actions tab or by the DM. The ones built into a species never count toward a Necrowitch's
limit; custom ones do. A Demon can't have any.

**Dragonborn** know every element and fight with one **element form** per element (`forms/
dragonborn/`, innate): range 10, always that element, so using one never costs AP and can't be
imbued with another (`form_has_element`). Each does more damage within 1 tile
(`melee_damage_multiplier`, placeholder ×1.5). They take on the strengths and weaknesses of the
element they're using, **as their turn ends**: the last element they used that turn (an element
form, or an Action's element) becomes their *active element*. A turn without one keeps the last one,
and it resets at the start of a battle. While one is active, a hit of element X against them uses
that element's row of `ELEMENT_CHART` (e.g. active FIRE: resists FIRE and ICE, weak to WATER)
*instead of* their own `element_affinities`; with none active they use their own. The chart is a
**placeholder** to be replaced with the real one.

**Humans** have no innate magic, but have their built-in weapons and can learn elements. Nothing else is special.

**Necrowitches** pull weapons from their back: their known forms must all be weapons, built in
(which ones is still to be decided) or custom, and they may have `min(8, Strength // 25)` of them — taken
literally, so under 25 Strength a Necrowitch has none. Every Necrowitch is cross-species (a
Necrowitch can't give birth to males, so each is the child of another species' father): a Necrowitch
primary **requires** a secondary species, and it can't be Necrowitch. "Always female" isn't modeled —
there's no sex field.

**Origins** switch between the forms of magic they've mastered. Their forms are `OriginForm`s (a
kind of attack form with a `type`), from `ORIGIN_FORM_POOL` (`forms/origin/`; names and numbers are
**placeholders**). There are two kinds:
- **BATTLE**: every Origin has exactly one, the innate Origin attack: range 10, used like any attack
  form (imbuing an element costs 3 AP as usual; the element only changes how it looks), always one
  attack per use. It can be used in any traversal form.
- **TRAVERSAL** forms are for getting around the map, never for attacking: `Battle.attack` refuses
  one (`traversal_form`) and they're left out of the attack list. An Origin is in at most one at a
  time, and in battle may change which (`Battle.switch_traversal_form`; `None` means leaving its
  traversal form) **once per turn**, for free — no attack, no action points, and it doesn't end the
  turn. A refused switch doesn't use up the turn's switch. The form the character is in is its saved
  `traversal_form`; unlike a battle-transient field it carries on after the battle. There are five:
  | Form | Effect |
  |---|---|
  | Runner | `speed_bonus` +3 (placeholder) |
  | Flyer | `movement: fly`: every tile costs 1 movement, Dangerous tiles don't hurt, it can fly over void (but not stop on it) |
  | Swimmer | Swims and breathes underwater. No effect on the map yet: there's no water terrain |
  | Digger | `movement: burrow`: passes under other characters (without stopping on them), Dangerous tiles don't hurt. Difficult still costs 2, and void still blocks |
  | Light | A constant source of light. No effect on the map yet: there's no darkness |

  The form's effect on movement starts the moment it switches (`Battle.speed_of`, `movement_mode`;
  movement already spent this turn stays spent). Being pushed onto a Dangerous tile doesn't hurt a
  flyer or a digger either.
- **Affinities:** an Origin takes on the `affinities` of the traversal form it's in **as its turn
  ends** (anything a form doesn't list is normal), until its next turn ends; it starts a battle with
  those of the form it's already in. In no traversal form it has its own `element_affinities`.
  Outside battle it always has its own. The tables are **placeholders**.

**Puppeteers** can take over an opponent's turn with `await Battle.take_control(user, target)`. It is a
**full action**: like any Action it needs an attack left and isn't allowed while PRONE or
FORGETFUL, it ends the Puppeteer's turn, and it costs the **target's** `control_cost` in action
points (default 3, a placeholder; `None` means it can't be controlled at all — a plant, say). The
target must be an opponent that isn't already controlled.

Taking control also takes a **Charisma roll**: the Puppeteer rolls a d20 plus their Charisma bonus
(`prompt_roll(20, charisma_bonus, user)`, so a natural 20 is 50 and a natural 1 is -20), and it
succeeds if the result is **at least the target's `puppet_difficulty`** (a number on every
character, default 10 — a placeholder). The attempt is a full action either way: the action
points, the attack, and the turn are spent whether or not the roll succeeds, and a failed roll
simply leaves the target as it was (it can be tried again on a later turn). Refusals (not your
turn, not enough points, an uncontrollable or already-controlled target, ...) happen before
anything is rolled or spent. A natural 20 beats any difficulty up to 50, and a natural 1 fails
any; a difficulty above 50 can't be met at all. The result is a `ControlOutcome` (`success`: the
attempt was made; `controlled`: the roll succeeded; plus the `roll` and `difficulty`).

When the target's turn comes after a successful roll, the
Puppeteer plays it: the target acts **for the Puppeteer's side** (so hitting its own former allies
damages them, and "hitting" the Puppeteer's allies heals them), and the **Puppeteer** rolls its
dice and makes its choices, even if it's CPU-controlled. Then control ends. Also:
- Control lasts exactly that one turn. It's lost if the Puppeteer is downed first, or if the
  target's turn is skipped (a stun).
- It only changes sides during the controlled turn itself; until then the target is a plain enemy.
- A CPU Puppeteer takes control too, at random at level 1 and on purpose from level 4 (weighing the
  roll's odds and the AP against how dangerous the target is), and plays the turn itself — see the
  "AI (CPU-controlled combatants)" section.
- Not built: several Puppeteers pooling effort, or controlling things that aren't combatants.

**Skinwalkers** gain a shapeshift form from what they kill: when a Skinwalker's attack, counter or
push brings something to 0 HP and that thing's species is a creature in `SHAPESHIFT_POOL` (by name or
alias, any case: "Grizzly" counts as "Brown Bear"), the Skinwalker gains that form. It can hold only
one form per species — a repeat does nothing and the first one stays. The species in
`core.species.UNSHAPESHIFTABLE_SPECIES` never give a form (it starts with the game's own seven species;
add any in-universe species that shouldn't). Forms can also be added or removed by hand on the
character sheet, for a kill made outside a battle.

The pool (`core/shapeshifts.py`, one JSON file per creature in the project's `shapeshifts/` folder) is
every real animal and mythical creature we could gather, minus dragons, dinosaurs and other extinct
animals (except the Dire Wolf and Argentavis, added for Justo): about 250. Each `Shapeshift` is a whole body: `kind` (animal or mythical), `size`
(`{"x": tiles across, "y": tiles long, "z": meters tall}`; see "Bodies, height and flight"; a plain
number N in a file means N×N×N), `speed_bonus` (can be negative), `movement` (`walk`, `fly`, `burrow`, as
for Origin traversal forms), `affinities` and its own `attacks` (ordinary attack forms; a mythical
one's may have an `element`, as a Dragonborn's do). **The numbers are placeholders**, sizes,
speeds and movements rough guesses, except for Justo's three (Dire Wolf, Argentavis, Great
White Shark), which are based on the real animals and balanced against Human weapons. A water creature walks, since there's no water terrain.

In its own body a Skinwalker fights with Bare Hands. In battle it may turn into any shapeshift it has,
or back into its own body (`Battle.switch_shapeshift`; `None` = own body), **once per turn**, for free
— no attack, no action points, and it doesn't end the turn. A refused switch doesn't use up the
turn's switch. Straight away it attacks with that creature's attacks (instead of its own), moves at
its speed and in its way, and takes up its size; **its affinities follow when its turn ends**, as an
Origin's do, and it starts a battle with those of the shape it's in. A bigger body needs room: it
grows from where it stands, onto the nearest spot where its whole body still covers the tile it was
on, and if there's nowhere, the switch is refused (`no_room`; Strategy has no map, so no check). A
switch that would make it fall with nowhere to land is refused too (see "Bodies, height and
flight"). The shape it's in is its saved `shapeshift`, carried on after the battle like an Origin's
traversal form.

**Demons** are only ever **CPU enemies or CPU allies** (`Species.cpu_only`): creating one as a
player character, DM ally or DM-controlled enemy is refused. Each demon is one **demon type**
(`DemonCharacter.demon_type`, a name; `set_demon_type` changes it; a new Demon with none named is a
`Tiensie`). Its type gives it its **only two attack forms** — it learns no others, and
`known_forms` stays empty:

| Attack | Uses | Damage | Support (healing) | Range |
|---|---|---|---|---|
| **Light** | 1 attack | ×1 | ×1 | ranged (10) |
| **Strong** | 2 attacks | ×2.5 | ×0.5 | melee (1) |

Those are the defaults; a type can change any of them (range, bonus, multipliers, even the attacks
used). **Each type also has its own body size** (`size`, `{"x": tiles across, "y": tiles long, "z":
meters tall}` or a plain number N for N×N×N, exactly as a shapeshift's; left out, 1×1×1), which is
the demon's body in battle (`Battle.size_of`): it needs room to be placed, collides with its whole
body, and reaches from its nearest edge (see "Bodies, height and flight"). The types are JSON files
in the project's `demons/` folder, one per type (`core/demons.py`, `DEMON_TYPES`): `{"name",
"description", "size", "light": {...}, "strong": {...}, "actions": [...]}`, the two attacks taking the attack form
fields, with anything left out getting the defaults above. A demon stores only its
type's name, so editing a type's file changes every demon of that type; a type that's gone from the
folder is kept on an old save but gives no attacks until another is picked. A bad file raises a
`ValueError` naming it when the app starts. `demons/template/template.json` is a type with every
field written out, to copy (the loader only reads `demons/*.json`, so the template is never a
type), and `demons/template/how demon types work.txt` explains each field. **The types in
`demons/` and all their numbers, sizes, stats and Actions are placeholders.**

A demon's **stats are its type's** as well: everything a character has except exp — the six
battle stats (`"stats"`), the six ability scores (`"ability_scores"`), skill ranks (`"skills"`),
`proficiency_bonus`, `initiative_bonus`, `attack_limit`, `known_elements` (up to the Demon's 3),
`element_affinities`, `control_cost` and `puppet_difficulty` (`DemonType.stats`, as the character
fields in `core.demons.STAT_FIELDS`; left out, `STAT_DEFAULTS`: a new character's). They're copied
onto the demon like its Actions — on creation (whatever was passed), by `set_demon_type` (with full
health) and on every load (keeping its current health, within the new max) — and can't be changed
on the demon: assigning one, or its exp, raises (`DemonCharacter.__setattr__`). **Demons don't
level up**: their exp stays 0 and `increase_stat` does nothing (so the technique exp of a technical
hit and the speed exp of a dodge go nowhere). The rest of a demon is its own: names, background,
appearance, pictures, credits, CPU level and current health.

The strong attack uses two of the turn's attacks, so a type with 1 attack per turn
(`attack_limit`, which is also the default when its file leaves it out) can never use it
(`not_enough_attacks`).

A demon's **Actions are its type's**, too: every demon of a type has exactly the Actions in its
type's `actions` list (`DemonType.actions`, copied onto `DemonCharacter.actions` on creation, by
`set_demon_type`, and again on every load, so editing the file changes every saved demon of that
type), and none other — a demon learns nothing (`equippable_actions` is empty; `learn_action` and
`forget_action` refuse). A type without `actions` has none. Each entry of the list is either
**an Action's name or its file in `actions/`** (`"Hellfire Lash"`, `"hellfire_lash.json"` or
`"actions/hellfire_lash.json"`), which several types can share, or **an Action written out in
full** (the Action fields), which only that type has: it isn't in `ACTION_POOL`, its `can_equip`
is `["Demon"]` if left out, and its name can't be one in `actions/` or another type's written-out
one. Either way it has to be a Demon Action (its `can_equip` names Demon, `exclusive_actions`): no
other species' Actions, nor one with an empty `can_equip`, and no other species can learn the
Demon ones. There are 26 shared ones in `actions/` (placeholder numbers, up to ×5). Demons are
never a Skinwalker's shapeshift. A *secondary* species of Demon is lineage only, as always, and changes nothing.

## Initiative

At the start of a battle, every combatant rolls initiative: `prompt_roll(20,
character.initiative_bonus, character)`, one roll per combatant. Turn order is the
resulting list, highest first.

Since this goes through `prompt_roll`, a natural 1 or 20 applies here too — and unlike an
ordinary attack roll, these are absolute here, not just extreme enough to usually win: a
natural 20 (roulette result 50) goes first no matter what anyone else rolled, and a natural
1 (roulette result -20) goes last no matter what, full stop — even against another
combatant's huge initiative bonus.

**Ties** — including two natural 20s, or two natural 1s — are broken by having just the
tied combatants roll an extra plain d20 (`prompt_roll(20, 0, character)`, no bonus) amongst
themselves; if that still ties, they roll again, and so on until it's settled. A DM who'd
rather just negotiate the order by hand instead is free to — the engine only automates the
"roll it off" option.

**What a turn does, in order** (`Battle._begin_turn` / `next_turn`): at the start of your own turn,
your movement, attacks and guard reset and your ailments' and stat modifiers' turns count down
(a stun then skips the turn; a knocked-out character's skipped turn counts its ailments down too). When your turn ends — however it ends — the affinities of your
element or form settle, you gain half your Technique in action points (not on a skipped turn), and
BURN/POISON/REGENERATION tick (SLEEP heals at the end of everyone's turn).

Rolling one dialog per human-controlled combatant before a battle can begin is slower than
a silent random roll would be, but CPU-controlled (`CPUEnemy`/`CPUAlly`) combatants don't pop a
dialog at all — see `prompt_roll` below — so in practice only the player-controlled side
actually waits on anything.

## Rolling: `prompt_roll`

`prompt_roll(sides, bonus, *characters)` is the one function everything else rolls dice
through — usable both inside and outside of battle. It requires at least one character
(raises if none are given) and returns one result per character, in the same order.

A character a person controls (a player's `DemonCharacter`, or a DM-controlled `DemonAlly` /
`DemonEnemy`) gets an interactive roulette dialog, same as always. A CPU-controlled character
(`CPUEnemy`/`CPUAlly` — see "AI (CPU-controlled
enemies)" below) skips the dialog and rolls straight off the RNG instead; nobody's there to
roll physical dice for it.

It builds its roulette by taking every face of the die and adding the bonus:

```
d6 with bonus +3  →  [4, 5, 6, 7, 8, 9]
```

d20 is special-cased: whatever the formula above would produce for the first and last
entries is thrown away and replaced with `-20` and `50`. Landing on either of those is how
a natural 1 or natural 20 shows up as a fixed, bonus-proof extreme result instead of just
"1 + bonus" or "20 + bonus".

The roulette spins and can be stopped two ways:
- **Manually** — someone types in the natural number they rolled on a physical die.
- **Automatically** — the game picks a random result from the list itself.

`prompt_roll` also takes an `advantage` argument: `0` (default) rolls once as above. `1`
(advantage) rolls the whole roulette twice, back to back, and keeps the higher of the two
results. `-1` (disadvantage) does the same but keeps the lower result.

### The party's d20 bonus

The DM sets one **party d20 bonus** (DM Operator → Party & Enemies; `core/party.py`, saved in
`saves/party.json` in the user folder, permanent until changed, 0 to start, negative allowed). Every d20
rolled by a party member (anyone with `.ally`: player characters, DM allies, CPU allies) is
**d20 + the roll's own bonus + the party bonus**: attacks, Action hits, counters, initiative and its
tie-breaks, a Puppeteer's control roll, everything, because `prompt_roll` adds it itself for any
`sides == 20`. Enemies never get it, and no other die does. A natural 1 or 20 is still `-20`/`50`.
It goes with **who rolls**: a turn a Puppeteer has taken over is rolled by the Puppeteer, so it gets
the bonus if the Puppeteer is in the party, not if the Puppeteer is an enemy. In a test battle it
follows the copy's side (someone put on the enemy team doesn't get it). The CPU counts it in its
own odds to hit and to take control.

## Movement & speed (Tactics only)

Every combatant has a `speed` stat, in meters — each grid tile is 1 meter. On your turn
you can spend that speed on moving, at any point during the turn, not just once at the start
and in as many goes as you like. Movement remaining is `speed − what you've spent so far this
turn`, so walking back doesn't refund anything. Speed fully resets at the start of your next
turn.

A move takes the cheapest route to the tile (`Battle.routes`): a step in any of the 8 directions
costs whatever the tile being entered costs, and routes go around void and occupied tiles. When two
routes cost the same, the one over fewer Dangerous tiles wins. A move is refused as `too_far` if the
route costs more than you have left, and as `no_path` if there's no route at all.

**Free repositioning (how a person moves).** The desktop battle screen moves a person's character
with `Battle.reposition`, not `move`: it can go anywhere `reposition_routes` reaches — routes from
where this turn's move started (`Combatant.move_anchor`, `Battle.move_start`) within the movement
left — as often as it likes, back to the start included, and nothing is spent or entered yet. The
move counts (`_commit_move`) when it attacks, uses an Action, changes altitude, switches traversal
form or shapeshift, makes a `move`, or the turn ends: the route from the start to where it stands is
spent and walked for real (Dangerous tiles hurt then, once), and the next area starts from there. A
commit the ground kills refuses the attack/Action as `fell` and ends the turn. Range is measured from
where it stands, committed or not. The CPU and the phone still use `move`, which spends at once.

### Terrain

Tiles are painted on the setup screen. The numbers are placeholders, in one spot in `core/grid.py`:

| `SquareType` | Cost to enter | Effect |
|---|---|---|
| `DEFAULT` | 1 | — |
| `DIFFICULT` | 2 | — |
| `DANGEROUS` | 1 | Deals 10% of the victim's max health as BASIC damage on every entry, through affinities and Defense like any other damage. Each one walked across counts, and a walk that kills stops there and ends the turn. Standing on one does nothing further. |
| `WATER` | 1 | Sea creatures' shapeshifts need it (`Shapeshift.needs_water`; see "Water" below). Nothing else. |
| `EMPTY` (void) | can't be entered | Not part of the map. |

Being pushed onto a Dangerous tile hurts the same as walking onto one, and a kill that way counts as
the pusher's. Starting positions skip void and occupied tiles, going down the side's edge column and
then the next one in. Starting on a Dangerous tile does nothing, since nothing entered it.

**Water.** A shapeshift with `needs_water: true` (a sea creature: the Great White, Hammerhead and Tiger Sharks, Blue and Sperm Whales, Dolphin,
Giant Squid, Octopus, Jellyfish, Manta Ray, Electric and Moray Eels, Sea Serpent; seals, sea lions,
sea turtles and sea snakes can go on land, so they don't) is *in water*
when it's on the ground with at least one tile of its body on `WATER` (`Battle._in_water`).
`switch_shapeshift`, and an Action's `end_form`, only put it where its body fits *and* is in water
(`_room_for`), refused as `needs_water` if it would fit only on land, and always in Strategy (no
terrain). Out of water it's **beached** (`Battle.is_beached`): `routes` lets it step out of the water
but no further from a tile with no Water under it, so from a beached spot there are none; `move`,
`reposition` (judged where the uncommitted move started) and an Action with a `self_move` are refused
as `beached`. Changing form ends it; pushes still move it. The CPU goes through the same refusals, but
doesn't avoid beaching itself.

### Sprinting

On your turn you may **sprint** (`Battle.sprint`) for `SPRINT_AP_COST` (3) action points: your speed
is doubled (`SPRINT_SPEED_MULTIPLIER`) for the rest of the turn (movement already spent stays spent),
a flyer may take off however slow it is, and **you can't guard** that turn (`sprinting`). Once a
turn; Tactics only. The numbers live in `core/grid.py`.

### Bodies, height and flight

Every body has a **size** (`Battle.size_of`): x tiles across, y tiles long and z meters tall —
`CHARACTER_SIZE` (1×1×1) for everyone, unless a Skinwalker's shapeshift or a Demon's type says
otherwise. A body is a
`Body` (`Battle.body_of`): its position is its top-left tile, and **y runs the way it faces**, so a
2×3 facing up or down covers 2 columns and 3 rows, and facing left or right 3 columns and 2 rows. A
move that would turn a long body to face somewhere it doesn't fit keeps its old facing ("no room to
turn"); placing one checks the footprint for the facing it's placed with, and growing into a
shapeshift does too.

Each combatant also has an **altitude** (`Battle.altitude_of`): meters off the ground, 0 for anyone
walking, shown on the battle screen. A body covers the meters `altitude` to `altitude + z − 1`.
**Distance** (`body_distance`) is the Chebyshev distance between the nearest parts of two bodies in
all three directions — rows, columns and meters — so a melee attack (range 1) reaches a body from any
side, including from right under it at 1 m, a 3 m-tall body reaches a flyer 2–3 m up, and a 1 m-tall
one can't hit a flyer 2 m up. Bodies **collide** only where they overlap in all three: nobody can stand
inside another's footprint at the same height, but **a flyer can hover over a shorter body**, and
someone can walk under a flyer.

**Moving** a big or long body (`routes`): it goes only where its whole body fits, a step costs the
dearest of the tiles it newly covers, it keeps its facing and altitude along the way, and it's
**hurt** by Dangerous ground once a step if any tile it newly covers is Dangerous (only walking, on the
ground). A **push** stops once its whole body would hit something. It **starts** a battle wherever its
whole body fits.

**Flight.** Only a flyer (a traversal form or shapeshift with `movement: fly`) can leave the ground —
so a Skinwalker only in a flying shape. **Taking off** (from 0 m) needs `TAKEOFF_SPEED` (25) speed,
counting what its form adds, or a sprint that turn; after that, going up or down (`Battle.change_altitude`)
only costs **1 movement per meter**, any time in the turn, straight up or down from where it is, and
someone in the way stops it. The ceiling is `MAX_ALTITUDE` (10 m, a **placeholder**; None = none).
Off the ground a flyer can stop over void, and Dangerous ground doesn't touch it; it can't land on
void or on someone. **Losing flight** while off the ground — switching out of a flying form or shape —
drops it at once onto the nearest spot its body fits on the ground, taking `FALL_DAMAGE_FRACTION`
(5%, a **placeholder**) of its max health per meter fallen, as BASIC damage through Defense, plus
whatever the ground it lands on does. A switch that would leave it nowhere to land is refused
(`no_room`). Strategy has no map, so no altitude or sprinting there.

## Attacks

Each combatant knows a fixed list of **attack/weapon forms** and a fixed list of
**elements** they can imbue an attack with.

An **AttackForm** (its own class) has:

| Field | Meaning |
|---|---|
| `range` | Tiles the form can reach. `range == 1` means melee. |
| `bonus` | Added to the attack's d20 roll. |
| `damage_multiplier` | Multiplies the damage formula below. |
| `heal_multiplier` | Multiplies the heal formula below, when the target is an ally. |
| `cost` | How many of your attacks-for-the-turn a single use spends. At least 1 — see "Costs can't be free". |

You get `attack_limit` attacks per turn (see the top of this document). To attack: pick a
known form, pick a target, and optionally spend 3 action points to imbue the attack with a
known element. Skip the imbue and the attack's element is `BASIC`, which can have any
affinity configured on it like any other element — except weak, which is always downgraded
to normal; `BASIC` specifically is never anyone's weakness.

### Elements

```
BASIC, FIRE, ICE, WATER, ELECTRIC, WIND, GROUND, LIGHT, DARK, PSYCHIC
```

Any character can have an affinity to any element, checked on whoever's on the receiving
end of a hit:

| Affinity | Effect |
|---|---|
| Normal | Takes the base amount of damage. |
| Weak | Takes double damage. |
| Resist | Takes half damage. |
| Immune | Takes no damage. |
| Absorb | Takes no damage, and instead heals for half of what the hit would have dealt. |
| Reflect | Takes no damage — the attacker takes it instead. |

(Directly inspired by Persona's element system — that's the reference to reach for if
something here is unclear.)

**Assumption — Reflect:** the *raw* damage (before any affinity math — i.e. what a Normal
affinity would have taken) bounces to the attacker as-is, except that the attacker's own Defense is subtracted (see
"Defense" above). It is not run back
through the attacker's own affinity for that element (no chained reflecting if the
attacker also has Reflect), and if there's nobody to reflect onto — a passive ailment
overtime tick, see below, has no attacker — Reflect is treated as Immune instead.

Targeting or highlighting an enemy shows every element's effect on them as an icon — except
for elements you haven't hit them with yet this battle, which show as "?" instead.

### Resolving an attack

Releasing an attack prompts two rolls: `prompt_roll(20, form_bonus, user)` (the form's bonus is the
only to-hit bonus: Strength doesn't add to it) and
`prompt_roll(100, 0, user)`. Unless the attacker has the `WEAK_RANGE` ailment, a d100 result
under 50 is bumped up by 50.

- **d20 result > target's evasion class → hit.** Damage dealt is
  `int(form_damage_multiplier * (battle_strength * (d100_result / 100.0)))`, then adjusted
  by the target's element affinity. The attacker gains action meter (see below).
- **d20 result < target's evasion class → miss**, and the target gets a chance to counter:
  a fresh `prompt_roll(20, 0, target)` (no form, so no bonus) against the original attacker's evasion
  class, using no form bonus and a flat `1.0` multiplier. If it lands, it reuses the
  *original* d100 result for its damage and action-meter gain, rather than rolling a fresh
  one. Counter-attacks cannot themselves be countered.
- **d20 result == target's evasion class:** treated as a miss (ties go to the defender).
- **Natural 20 (roulette result 50):** guaranteed hit and a critical — the d100 result is
  doubled before the damage formula is applied.
- **Natural 1 (roulette result -20):** guaranteed miss — but the target's counter-attempt
  above still happens, rolled with **advantage** (see `prompt_roll` above) rather than being
  skipped.

If the target is an ally rather than an enemy, the same roll instead heals them:
`int(form_heal_multiplier * (battle_support * (d100_result / 100.0)))`.

**A heal never misses** (`Battle._resolve_hit`): any hit that would heal — support on a teammate,
or a negative `damage_multiplier` on anyone else (see "Negative multipliers") — lands whatever the
d20 says, even a natural 1, so it's never countered and nobody gains speed exp from it. The d20 is
still rolled: a natural 20 is still a critical (double d100). A *negative* support hit on a teammate
is damage, so it still rolls to hit as usual.

### Action meter → action points

You start every battle with action points equal to your `technique` stat, and an empty
(0) action meter.

There's no cap on action points. They come back two ways:

- **At the end of every turn you take** you gain `technique // 2` action points (half your
  Technique, rounded down; `TURN_END_AP_FRACTION` in `core/battle.py`, `Battle._gain_turn_end_ap`).
  A turn skipped for a stun, or while knocked out, gives none.
- On a hit **with a plain weapon attack, or a counter-attack**, action meter gained is
  `ACTION_METER_MULTIPLIER * (technique_stat * d100_result) / 100.0` (the multiplier is 5).
  Action meter is a 0–100 percentage; once a gain pushes it to 100 or past, 100 is subtracted
  and the combatant gains one action point. (Leftover overflow carries over rather than being
  discarded.) **Actions never grant action meter at all** — only plain attacks and counters do.

### Costs can't be free

An attack form's `cost`, and an Action's `cost` (action points) and `attacks`, must each be **at
least 1** — nothing is free, and nothing can hand attacks or action points back. Building one with
less (0, negative, or not a number) raises a `ValueError` naming the form/action, and so does
assigning a bad value later (`form.cost = 0`); a character being built or imported with one is
rejected whole, before it's registered. **Old saves are the exception:** loading must never fail
(a failed load is followed by an autosave of an empty roster), so a stored cost below 1 — e.g. an
old Action that used the previous default of 0 — is raised to 1 on load rather than rejected.
Origin forms always cost exactly 1 attack. A form with an `element` of its own (a Dragonborn's)
costs no AP at all.

## Ailments

Twelve named ailments exist beyond the pre-existing `WEAK_RANGE` (see "Resolving an
attack" above). Each is `(name, turns)`, inflicted by an Item (for the turns the Item says) or an
Action (for `ACTION_AILMENT_TURNS`, 3). `turns` is how many more of the afflicted's own turns it
affects: it counts down at the start of each, and one already at 0 as a turn starts wears off instead
— so one with 3 turns affects the afflicted's next 3 turns (a POISON ticks at the end of all three) and
is gone as the fourth starts (`_tick_durations`; the battle screen shows 2, 1, "last turn"). A
knocked-out character's skipped turn counts down too (`next_turn`), though BURN/POISON don't tick on
it. `turns=None` (lasting until cured) is still understood, but nothing gives one any more.

**No stacking** (user's decision, 2026-12-12): a character has at most one of each ailment.
`_add_ailment` on one they already have restarts it at the new `turns` — never shortening it (the
larger of the two), and an endless one stays endless.

**Overtime** ailments trigger automatically once per matching turn-end, dealing damage or
healing equal to **10% of the afflicted's max health**, rounded down. **Assumption:** no
formula was given for this, so it borrows the classic Persona/JRPG poison-tick convention
already used as this system's north star elsewhere. A damage tick still runs through the
target's own elemental affinity for the ailment's element (so resisting fire halves a
BURN tick, being immune to it no-sells it, and so on) but never grants action meter, since
there's no roll and no attacker behind it.

| Ailment | Effect |
|---|---|
| **GROWING WEAKNESS** | Every hit landed on the afflicted is a critical. A natural 20 against them is also a **technical move** (see below). |
| **BURN** | Fire damage overtime. Wind attacks/actions against the afflicted are technical. |
| **POISON** | Basic damage overtime. |
| **PARALYSIS** | The afflicted's turn is skipped entirely (no move, no action). They cannot be missed (except by a natural 1 — see Assumption below). Ground attacks/actions against them are technical. Hitting them with a melee weapon form has a 50% chance of transferring the paralysis to the attacker instead, preserving whatever duration it had left. |
| **FROZEN** | The afflicted's turn is skipped entirely. Any element except Ice, Water, Light, or Dark is technical against them. |
| **SLEEP** | The afflicted's turn is skipped entirely. They recover health every time **anyone's** turn ends (not just their own). Landing a hit on them has a 90% chance to wake them (remove the ailment). |
| **PRONE** | The afflicted can move and use items, but cannot attack, use an Action, or guard. |
| **LOCKED** | The afflicted cannot move, and cannot use an Action that would force movement on *themselves* (`self_move`) — everything else is fine. An Action used against them that forces movement on *them* (`target_move`) is technical, whether or not it actually connects with anything else about them. |
| **TAUNTED** | The afflicted is locked onto whoever inflicted it and cannot attack or target an Action at anyone else. Psychic attacks/actions against them are technical. |
| **FORGETFULNESS** | The afflicted cannot use Actions, and cannot imbue a plain attack with an element (BASIC only). Psychic attacks/actions against them are technical. |
| **REGENERATION** | Heals overtime. Any heal landing on the afflicted (a support attack or action targeting them) is multiplied by an extra ×1.25. |
| **ENRAGED** | The afflicted cannot guard or use items. Their own outgoing damage is multiplied by an extra ×1.25. Psychic attacks/actions against them are technical. |

**Assumption — natural 1 vs. "impossible to miss":** PARALYSIS's unmissable effect still
loses to a natural 1's own guaranteed-miss rule (see "Resolving an attack" above) — "no
matter what" for a natural 1 is treated as the more absolute of the two rules, mirroring
how it's already treated as absolute for initiative.

**Assumption — counters:** a counter-attack is resolved through the exact same hit logic
as a plain attack, so GROWING_WEAKNESS's always-crit, PARALYSIS/unmissable, technical
moves, and SLEEP's wake-chance all apply to a counter too, symmetrically. The paralysis
melee-transfer specifically does not, since a counter has no "form" to be melee or not.

**Assumption — TAUNTED enforcement:** attacking or using an Action against anyone but the
taunter is flatly rejected rather than silently redirected, consistent with every other
"can't do that right now" restriction in this document.

### Technical moves

A hit is a **technical move** if the target has an ailment whose condition it satisfies
(see the table above — usually a specific element, but GROWING_WEAKNESS keys off a
natural 20 and LOCKED off an Action's forced movement instead). A technical hit:

- Multiplies total damage by an additional **×1.5**, stacking with everything else
  (critical, weak/resist, guarding, ENRAGED's amplify, and so on all still apply on top).
- **Immediately removes** the ailment that made it technical, the instant the hit lands.
- **Doubles the action meter gained** from that hit (see "Action meter → action points"
  above) — meaningless on an Action, since those never grant meter at all, but doubles the
  usual gain on a plain attack or a counter.
- **Grants 1 point of technique exp** (`DemonCharacter.increase_stat("technique", 1)`).
  **Assumption:** no amount was specified for this, so it's a small flat gain rather than a
  formula, on the theory that landing a technical hit is already its own reward (the 1.5×
  damage and the doubled meter) and the exp is a bonus on top, not the main point.

Technical moves only apply to damage dealt to an ailment-holder — never to healing.

## Items

Items are consumables. You can use at most one per turn, and doing so costs one attack and
ends your ability to use an action for the rest of the turn (you can still attack with
remaining attacks, if the form's cost allows it). Using an item on someone else requires
being within melee range of them; using one on yourself has no range requirement.

An item can cure ailments, inflict ailments, or buff/debuff a stat for a set number of
turns.

An ailment's or stat modifier's remaining turns tick down by one at the start of each of
*that character's own* turns, not on every turn that passes for anyone. A stat modifier is removed
once it hits 0; an ailment affects that turn too and is removed as the next one starts (see
"Ailments", which also covers the 3 turns of an Action's ailments).

## Actions

Actions are the special moves beyond a plain weapon attack:

| Field | Meaning |
|---|---|
| `name`, `description` | Self-explanatory. |
| `hits` | Number of hits the action makes. |
| `damage_multiplier`, `heal_multiplier` | Per-hit multipliers, same formulas as attacks. |
| `cost` | Action points spent to use it. At least 1. |
| `attacks` | Attacks-for-the-turn required to use it. At least 1. |
| `targets` | Number of targets you may choose. |
| `range` | Tiles the action can reach, checked the same way an `AttackForm`'s is. |
| `bonus` | Added to each hit's d20 to-hit roll; its only to-hit bonus. Optional, default 0, can be negative. |
| `available_elements` | The elements its hits can have: at least one, never `BASIC` (`core.actions.check_action_elements`; constructing one that breaks this is a `ValueError`, while an old save keeps loading with BASIC dropped, and an Action left with none is refused in battle as `no_element`). |
| `inflict_ailments` | Optional list of `(ailment, chance, hits)` — `hits` is either a list of which of the action's hits can apply the ailment (counting from 0), or `ALL`. `chance` is out of 100, on the ailment's own d100 (see below). |
| `cure_ailments` | Optional list of ailment names the action cures: they come off a target if at least one of the action's hits lands on that target, whichever side it's on. A complete miss cures nothing — but a hit on a teammate is a heal, which never misses, so a cure aimed at a teammate always works. |
| `self_move` | Optional `(distance, direction)` forcing the user to move as part of using the action. |
| `target_move` | Optional `(distance, direction)` forcing each hit target to move. |
| `can_equip` | Optional list of species that can equip the action; empty means every species can. The ready-made pool (`actions/*.json`, at least 25 per species, each for one species) is learned with `DemonCharacter.learn_action`. |
| `requires_form` | Optional form the user must be in (`Battle.current_form_of`), else `wrong_form`. |
| `end_form` | Optional form the user is in once it's done; `None` = no change. |
| `area` | Optional: `"user"` (a circle around the user), `"target"` (a circle around a spot the user aims at, within `range`) or `"path"` (a rush: a circle around the user all along its `self_move`, which it then needs). `None` = a normal Action that picks its targets. See "Area Actions". |
| `radius` | The circle's radius in meters (1 tile = 1 m). Required with `area`, more than 0; refused without one. |

**Elements per hit.** `use_action(..., elements=[...])` gives each hit its own element (one per
hit, each from `available_elements`); `element=` gives every hit the same one; neither means the
first available. The cost is `Action.cost_with(elements)`: `cost`, plus 1 for each *different*
element past the first (`Action.extra_cost`). The first element is free: there's no imbuing cost
for an Action. A Dragonborn's `element_used` is the last hit's element. The CPU only uses one
element for all of an Action's hits.

**Forms.** `Battle.current_form_of` is an Origin's `traversal_form`, a Skinwalker's `shapeshift`
(by canonical name) or a Dragonborn's element form, which is the form of `element_used` this turn,
else of `active_element`. Anyone else has none, so an Action that names a form is always refused
for them. `requires_form` is checked in `action_refusal`. An `end_form` must be one the user has
(`unknown_form`), and on the map a Skinwalker's body must fit and a flyer leaving flight must have
somewhere to land (`no_room`). After the hits, the pushes and `self_move`, `_apply_end_form` puts the
user in it: an Origin's traversal form (it may fall), a Skinwalker's shapeshift (moved to fit like
`switch_shapeshift`; if its own `self_move` left no room, it stays as it is), or a Dragonborn's
`element_used`. It doesn't count as the turn's free switch; the turn ends anyway. So a switch then
an Action is two form changes in one turn. `_settle_affinities` then takes the affinities from it.

Every hit of a multi-hit action is resolved exactly like its own attack — its own d20 roll (plus the
Action's `bonus`, its only to-hit bonus),
its own d100 roll, same hit/miss/crit rules (so a hit that heals never misses) — with one
exception: a missed action-hit does not give the target a counter attempt. Only a missed plain
weapon attack can be countered.
**Ailment roll.** When a hit lands and at least one of the Action's `inflict_ailments` can come from
that hit, the user rolls a **separate d100** for it (`prompt_roll(100, 0, user)`, through `_roller`
like every other roll): a plain 1-100, never raised to 50 like the hit's d100 and not doubled by a
crit. The first entry whose `chance` it's at or under applies (`Battle._maybe_apply_ailment`), so
a chance of 30 is 30%. A missed hit, or a hit none of its ailments can come from, rolls nothing.

`hits` and `targets` are independent numbers — every selected target receives the full
`hits` count (total resolutions = `hits × len(targets)`); the hits aren't split across
targets.

### Area Actions

An Action with an `area` doesn't pick its targets: it catches everyone in a circle
(`Battle.area_tiles` / `area_targets`).

- **The circle (Tactics).** `radius` meters (tiles) from the centre of a tile. For `"target"`
  that's the tile the user aims at (`use_action(..., center=(row, col))`), which must be on the
  map (`out_of_bounds`) and within `range` of the user's body, height included like any range
  (`out_of_range`; no centre → `no_center`). For `"user"` it's measured from the nearest tile of
  the user's own body (a big body has a big circle) and `range` isn't used. A tile is in the
  circle if its centre is (straight-line distance ≤ `radius`).
- **A rush (`"path"`).** The circle follows the user along its `self_move` (required for this
  area; `range` isn't used): `radius` from the nearest tile of its body at every spot of the move,
  from where it starts to where it stops (`Battle.path_tiles`). The move is an ordinary forced
  move (`forced_path`): straight ahead relative to its facing, stopping early at a body it can't
  fit past, a Dangerous tile hurting it on the way. Unlike every other `self_move`, it happens
  **before** the hits, and only once. Who's caught is worked out from the path before it moves
  (the same tiles it then moves through); if the move kills it, nobody is hit.
- **Who's caught.** Everyone still standing with any tile of their body in the circle, **except
  the user**. Height doesn't count: a flyer over a covered tile is caught however high it is.
  Teammates get the Action's support (`heal_multiplier`), everyone else its damage, decided per
  target by `_is_friendly` like any hit. So one area Action can heal the user's allies and hurt
  the enemies at once. Its ailments, cures and pushes reach whoever's caught, allies included, except TAUNTED,
  which never lands on the user's own side (it would force them to attack the user).
  Every pushed target goes the same way, relative to the user's facing, as with any `target_move`.
- **Refusals.** A circle that catches nobody is refused (`nobody_caught`). A `TAUNTED` user's area
  Action must catch the taunter (`taunted`), as a normal Action must target it.
- **Strategy.** No map, so no circle: the user picks targets like a multi-target Action, up to
  `Action.target_limit` = `area_target_count(radius)` = the radius rounded down, at least 1. They
  may include teammates (who get the support) but never the user.
- **Hits.** Each caught target takes the full `hits`, each rolled like any Action hit.
- **CPU.** For a `"target"` area it tries the tiles of everyone else's bodies as centres (within
  range) and scores the whole catch, so friendly fire and healing an enemy count against it. A rush
  it only considers in the direction it already faces. For threat estimates an area Action's reach
  is `Action.reach`: `radius` for `"user"`, `range + radius` for `"target"`, the rush's distance +
  `radius` for `"path"`.

### Negative multipliers

`damage_multiplier` and `heal_multiplier` (on Actions and attack forms) may be negative, which
turns them around (`Battle._resolve_hit`):

- **Negative support on a teammate deals damage:** `|heal_multiplier| × Support × d100/100`, run
  through the target's affinity for the hit's element and its Defense like any damage (Reflect
  sends it back at the user). It's never technical.
- **Negative damage on anyone else heals them:** `|damage_multiplier| × Strength × d100/100`, as a
  heal (no affinity, no Defense, never technical).
- A multiplier of 0 still does nothing. The hit still has to land first: the d20 against evasion,
  crits and the rest work as usual.

### Facing & forced movement (Tactics only)

Every combatant has a `facing` — one of up/down/left/right on the grid. `direction` for
`self_move`/`target_move` is one of `forward` / `back` / `left` / `right`, relative to the
**user's** facing (not the target's) — e.g. `(2, "forward")` on `target_move` shoves the
target 2 tiles in the direction the user themselves is currently facing, regardless of
which way the target is facing.

A combatant's facing starts as whatever direction they're set up facing at the start of the
battle, and turns to match the direction of their most recent voluntary move — being
forced to move doesn't turn you. Forced movement pushes tile-by-tile up to the requested
distance, stopping early if the next tile is out of bounds, off-map, or already occupied,
rather than failing outright if the exact full distance isn't clear. Being pushed onto a Dangerous
tile hurts (see "Terrain").

`target_move` applies to a target once, after all of that target's hits are resolved, only
if at least one of them landed. `self_move` applies once per use of the action regardless
of whether anything was hit — it's the user's own motion, not contingent on connecting with
anyone.

The 3-action-point element imbue cost described under Attacks is specific to plain weapon
attacks. An action's own `cost` is its full action-point price already — choosing one of
its `available_elements` doesn't add another 3 on top.

**Action-ailment duration:** an action's `inflict_ailments` entries (`(ailment, chance, hits)`)
have no duration field; every ailment an Action inflicts affects `ACTION_AILMENT_TURNS` (3) of the
afflicted's turns, counted down like an Item's (user's decision, 2026-12-11 — it used to last until
cured; made three affected turns, not two, on 2026-12-12).

Using an action always ends your turn immediately, even if you had attacks left — same as
running out of attacks does. You're free to use an action after attacking, as long as you
still have more than 0 attacks remaining.

## Passing

You can voluntarily end your turn at any point during it — before acting, after some
attacks but not all of them, after moving, whenever — at no cost and with no restriction
(unlike guarding, which only works before you've acted this turn).

## Guarding

If you haven't attacked or used an item yet this turn, you may guard instead: every element
is treated as at least a resist against you — including your own weakness, which takes half
damage instead of double — but an immunity or an absorb you already have stays as good as
it was; guarding doesn't downgrade either of those. In exchange, your evasion class drops to
0 until the start of your next turn. Guarding ends your turn immediately. The only thing
you're allowed to do before guarding is move.

## Falling

What happens at 0 health. Every change to health in battle goes through `Battle._change_health`,
which is where all of this lives; each combatant's `standing` is `"up"`, `"knocked_out"`, `"out"`
(left until the battle's over) or `"dead"` (`standing_of`, `is_up`, `in_fight`).

- **A party member** (anyone with `.ally`, a `CPUAlly` included) at 0 health is **knocked out**:
  it stays on the map and can still be targeted, but its turns are skipped and it can't counter.
  It gets a **death gauge** of half its max health (`death_gauge_of`). Damage to it comes off the
  gauge (still through affinities and Defense); **any** healing gets it back up, healing it from 0.
  The gauge **never refills during the battle**: knocked out again, it's where it was last time.
  It resets only when the battle ends (it's per battle, on the `Combatant`). When it runs out, the
  character **dies**.
- **Battles where the fallen leave** (the `fallen_leave` option at setup, `Battle(...,
  fallen_leave=True)`): a party member at 0 health instead **leaves the battle** until it's over,
  taking no space and untargetable, and is back at full health afterwards. No death gauge, no
  death.
- **An enemy** at 0 health **explodes** (dies) by default. A `DemonEnemy` (CPU ones included) whose
  `on_defeat` is `"knock_out"` (set on the sheet or in the creator; `"explode"` is the default)
  instead **leaves the battle**: off the map, untargetable, so nobody wastes attacks on it.
- **Dying** takes the character off the map (the dead take up no space) and **explodes** it: a
  sphere **twice its body's volume** (radius `(6xyz/4π)^⅓` m, `blast_radius`), centred on its body,
  catching every body still in the fight that it touches (`blast_targets`). In Strategy it catches
  everyone. Everyone caught on the exploding character's **own side takes damage** (`BASIC`,
  through affinities and Defense, can be reflected), and everyone on the **other side is healed**, by
  **half its max health × the d100 of the hit that finished it** as a percentage (as that hit used
  it: a critical's doubled d100 makes a bigger blast). Anything without a d100 (an ailment tick,
  terrain, a fall, another explosion) counts as 100. An explosion can finish the dying one's
  teammates, who explode in turn. An enemy's blast heals knocked-out party members (getting them
  back up); a party member's blast eats into knocked-out teammates' death gauges.
- **After a real battle** (`Battle.aftermath()`, never a test battle): a party member that died is
  **dead for good** (`DemonCharacter.dead`, saved; a dead character can't be put in a battle, and
  the setup screens leave them out), and one that left comes back at full health. A knocked-out
  one stays at 0 health.
- **Who's still standing** for the win is anyone above 0 health: a side is beaten once everyone on
  it is knocked out, gone or dead.
- **Assumed, not specified:** a character already at 0 health when the battle starts falls
  without exploding; an explosion's damage is `BASIC`; a knocked-out character can still be missed
  (it keeps its evasion); the d100 a critical doubled counts doubled.
- **The CPU** heals knocked-out teammates (they're among its healing targets) and leaves
  knocked-out opponents alone (they can't act). It doesn't weigh explosions yet (who a kill's blast
  would hurt or heal).

## AI (CPU-controlled combatants)

A `CPUEnemy` (or its party-side twin, `CPUAlly`) has one extra stat, `CPU_diff`, its **level**: a
positive integer, default 1. Its turns are played by `Battle.take_ai_turn()`, which hands over to
`core/cpu/` (`levels.py` is the table, `knowledge.py` what it may know, `decide.py` how it chooses).
"Opponents" means whoever's on the other side from it, whichever side that is. A level above 10 is
allowed and plays as 10 (the character sheet and creator ask first; the constructor and JSON import
don't).

Each level is defined by what it's allowed to know, and builds on the levels below it:

| Level | Name | Newly knows | What it does with that |
|---|---|---|---|
| 1 | Random | The map | Any kind of legal thing at random, then any one of that kind. Only filters out the pointless (healing someone at full health). Passes only if nothing else is legal. |
| 2 | Environment Exploiter | Uses the map on purpose | Avoids Dangerous tiles, takes cheap routes, pushes targets onto hazards, holds chokepoints, keeps ranged forms at range, uses its best form. Ignores the party itself. No edge in Strategy. |
| 3 | Affinity Reader | Affinities it has seen its own hits (or an ailment tick or hazard) reveal | Prefers known weaknesses, avoids known resist/immune/absorb/reflect, spends AP testing elements it hasn't tried on someone. |
| 4 | Ability Scout | Species powers from the start; Actions and forms once seen used; what its teammates have learned | Ranks threats, guards ahead of a known burst when hurt, stays out of range of seen multi-target Actions. **Teamwork starts:** focuses who a teammate just hit, heals teammates, takes control deliberately. |
| 5 | Ailment Analyst | Which ailments each opponent has been seen inflicting | Goes for inflicters first, stays out of their range, cures teammates, uses stat-buff items. Aims its ailments at those who haven't shown any cure. |
| 6 | Cure Tracker | Exactly which ailments each opponent has been seen curing | Picks ailments nobody can remove. If all are curable, baits with a cheap one, then re-applies it right after the cure. |
| 7 | Stat Estimator | Approximate stats, including max health | Scores by expected damage per cost (its estimates of Defense and evasion included). Commits to a one-shot it's about 80% sure of, which sometimes backfires. |
| 8 | Health Estimator | Approximate current health | Secures kills, avoids overkill, times burst to estimated health, hunts seen healers, punishes right after a heal. |
| 9 | Full Analyst | Refines its estimates from what it watches | One combined threat score, team kills, sets up and pays off ailment combos. |
| 10 | Adaptive Oracle | Refines faster | Spots setups and pre-empts them, keeps AP in reserve, holds its guard, cures and biggest Action until the party commits, then punishes whoever did. |

**What it can and can't see.** Everything is learned by watching, one record shared by all CPUs,
each reading only what its level unlocks. A CPU fully knows itself and its teammates. **Items in
opponents' hands are never recorded**, since they could be gone immediately: not what they do, and
not what they do to a stat. A CPU does use its own items.

**Estimates are never exact.** An estimate is the true value times a bias fixed per side, per target
and per stat, so a CPU misjudges someone the same way all fight long and its mistakes are readable.
The error starts at up to ±25%. Levels 7 and 8 stay there; level 9 narrows by 3 points per relevant
thing it watches, down to ±10%; level 10 by 5 points, down to ±5%. Taking damage shows Defense and
health, dealing it shows Strength, healing shows Support, any attack roll shows Dexterity (a heal,
which always lands, shows nothing of it).

**Patience.** Every one of its turns in a row in which it couldn't attack, use an Action or an item, or
take control halves how much it minds walking over Dangerous ground, so two sides that won't cross a
hazard to reach each other don't stall forever.

**How a turn goes.** Each step it lists everything legal (through `Battle`'s own `*_refusal` checks,
so it can't do anything a person couldn't), scores it, and does the best one through the normal
`Battle` methods. At most 12 steps and 2 moves a turn, then it passes. `take_ai_turn` awaits an
optional `on_step` after each step; the battle screen uses it to redraw, say what the CPU
just did and wait as long as the enemy speed setting says (the phone: always 1 second), and hides the
player's controls meanwhile. A person's counter-attack dice still come up. Leaving the screen
pauses the CPUs at the next step, and they carry on when it's back. After 20 CPU turns in a row with
nobody's health changing, control is handed back.

**A CPU Puppeteer** plays the turn it took over itself, at its own level, for its own side. A person's
Puppeteer who takes over a CPU plays that turn by hand as before.

**Assumption, this whole section:** the levels' names and knowledge are specified; every number
(weights in `decide.py`, the error figures and the 1-second delay) is a placeholder to tune by
playtesting. Terms the engine has no direct equivalent for are read as: **AoE** = an Action with
`targets > 1`, avoided by staying out of its range; **combo** = an ailment plus the element that makes
it technical; **spotting a setup** = an opponent has put an ailment on a teammate with an Action, which
it answers by curing it, guarding or going after the setter; **holding a counter** = keeping AP and a
cure or guard back, not the automatic counter-attack on a miss; **pre-buff** = a stat-buff Item it
carries. Fire fields, cover and destructibles don't exist, so level 2 doesn't use them. Levels 9 and
10 are layered heuristics, not a solver. From level 5 "no cure shown" only means the target has used
some curing Action at all; level 6 is where it knows which.

`veins_shown` (a `DemonEnemy` field — so also on `CPUEnemy`, but meaningless on a party-side
`CPUAlly` — defaults `True`) says whether this enemy should have a
visible health bar during battle. It's purely cosmetic — the engine doesn't read it at all;
it exists for whatever renders the battle to a player to decide whether to show that
combatant's HP.
