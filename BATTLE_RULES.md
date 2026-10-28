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
| `CPUEnemy` (a `DemonEnemy`) | enemy | the CPU — `Battle.take_ai_turn()`, at difficulty `CPU_diff` |
| `CPUAlly` (a `CPUEnemy`) | party | the CPU, same AI, fighting for the party |

Ask a character its side with `.ally` and its control with `.controller` / `.is_cpu`, never with
`isinstance` — `CPUAlly` is a `DemonEnemy` by inheritance yet fights for the party. A battle's
`allies` list must contain only party-side characters and its `enemies` list only enemy-side
ones; `Battle` refuses anything else rather than reassigning someone's side.

**Ability scores** (roleplay; they play no part in combat resolution except Dexterity, below):
`vigor` (DnD's Strength, renamed so it isn't confused with the battle stat `strength`),
`dexterity`, `constitution`, `intelligence`, `wisdom`, `charisma`. Every skill (the usual DnD
set, with Arcana renamed **Ethereal**) is based on one of them, and a character holds a rank for
every skill (0 = untrained): `skill bonus = ability bonus + proficiency_bonus × rank`, where
`ability bonus = (score − 10) // 2`.

**Battle stats**: `health` (the max-health stat; current HP is a separate value, always kept
between 0 and max), `strength`, `defense`, `speed`, `technique`, `support`. Each stat, ability
or battle, has its own exp and levels up the same way (`increase_stat`: raising a stat by one
costs its current value + 1 exp, leftovers carry over; raising `health` also heals by the same
amount).

Every character has a `species` and an optional `secondary_species` — see "Species" below.

**Evasion class** — the number an attacker's d20 has to beat — is the target's **battle
Dexterity** (Dexterity plus any active item buffs/debuffs to it), read live rather than stored.
Guarding still drops it to 0.

### Defense

Defense reduces damage taken: `damage taken = max(0, damage − defense)`, applied last, to the
whole-number damage that's left after the d100 roll, the form multiplier, criticals, technical
moves, ailment amplifiers, and the target's elemental affinity (so a Weakness doubles the damage
*before* Defense is subtracted). It uses the **battle** value, so an item buffing Defense counts.
It never turns a hit into healing, and it doesn't touch Absorb or healing, only damage.

**Assumption — what counts as "damage taken":** it is applied to *every* point of damage a
character takes, not just weapon hits: counter-attacks, Reflect (the *attacker* takes the
reflected damage minus *their own* Defense), and the overtime ticks of BURN and POISON (so a
character whose Defense is at least 10% of their max health is simply immune to those ticks).
If ticks should ignore Defense, that's a one-line change in `Battle._apply_damage`.

**Consequence worth knowing:** because it's a flat subtraction, a character whose Defense is at
least as high as the largest hit they can take takes no damage at all — and a battle between two
such sides can't end. The engine doesn't treat that as an error; the battle screen stops
auto-playing CPU turns after 200 in a row and hands control back.

## Species

There are **no classes**. What a character can do is determined by its **primary species**
(required). A character may also have a **secondary species** (cross-species children exist and
are common) — it is lineage only: it never grants or removes an ability. A primary species that
isn't one of the six below is just a plain creature (a wolf, a goblin) with no species rules. The
lore for each species lives in `species/*.md`; the rules below live in code in `core/species.py`,
as editable tables.

**Where forms come from.** Ready-made forms are JSON files in the project's `forms/` folder, one
form per file (the form's fields as keys: `name`, `description`, `range`, `bonus`,
`damage_multiplier`, ...). A file with a `type` (`TRAVERSAL` or `BATTLE`) is an origin form and goes
in `ORIGIN_FORM_POOL`; any other is an attack form and goes in `ATTACK_FORM_POOL`. A form's
optional `can_equip` is the list of species that can equip it (empty = every species); a species
uses the pool named by its `form_pool` (`"weapons"` = attack forms, `"origin"` = origin forms), and
only the forms its species can equip. `filter_attack_forms(species=, ranged=, multi_attack=)` and
`filter_origin_forms(species=, form_type=, ranged=)` query the pools. A bad file (invalid JSON, a
cost below 1, a bad type, a name used twice) raises a `ValueError` naming it when the app starts.

**Elements and forms are separate things.** Each species can know only so many *elements* (the
ones it can imbue its attacks with), and its *forms* are the attack forms it uses. Species rules are
checked when a character is created or its elements/forms are edited; a save that already breaks
them is never rejected.

| Species | Elements it can know | Forms |
|---|---|---|
| **Human** | up to 3 (placeholder) | Weapon forms from the attack-form pool; any number. No innate magic. |
| **Dragonborn** | all 9, always | None of its own. |
| **Necrowitch** | up to 3 (placeholder) | Weapons from the attack-form pool only; 1 per 25 Strength, at most 8. |
| **Origin** | up to 3 (placeholder) | Origin forms (placeholder list); any number. |
| **Puppeteer** | up to 3 (placeholder) | None of its own. |
| **Skinwalker** | up to 3 (placeholder) | None of its own. |

**Dragonborn** know every element and take on the strengths and weaknesses of the element they're
currently using. Their *active element* is the last element they imbued (an imbued attack or an
Action's element) and stays until they imbue a different one; a plain BASIC attack doesn't change
it, and it resets at the start of a battle. While one is active, a hit of element X against them
uses that element's row of `ELEMENT_CHART` (e.g. active FIRE: resists FIRE and ICE, weak to WATER)
*instead of* their own `element_affinities`; with none active they use their own. The chart is a
**placeholder** to be replaced with the real one.

**Humans** have no innate magic, but can learn weapon forms and elements. Nothing else is special.

**Necrowitches** pull weapons from their back: their known forms must all come from the weapon
pool (`ATTACK_FORM_POOL`, loaded from `forms/`; placeholder numbers), and they may have `min(8, Strength // 25)` of them — taken
literally, so under 25 Strength a Necrowitch has none. Every Necrowitch is cross-species (a
Necrowitch can't give birth to males, so each is the child of another species' father): a Necrowitch
primary **requires** a secondary species, and it can't be Necrowitch. "Always female" isn't modeled —
there's no sex field.

**Origins** can switch between the forms of magic they've mastered. Their forms are
`OriginForm`s (a kind of attack form with a `type`), drawn from `ORIGIN_FORM_POOL` (loaded from `forms/`) — a **placeholder**
list, currently all TRAVERSAL.
There are two kinds:
- **BATTLE** forms are used like any attack form (range, bonus, multipliers, element imbuing), except
  that every use costs exactly **one** attack.
- **TRAVERSAL** forms are for getting around the map, never for attacking: `Battle.attack` refuses
  one (`traversal_form`), the AI never picks one, and they're left out of the attack list. In battle
  an Origin may change which traversal form it is in **once per turn** (`Battle.switch_traversal_form`;
  `None` means leaving its traversal form), for free — no attack, no action points, and it doesn't
  end the turn. A refused switch doesn't use up the turn's switch. The form the character is in is
  its saved `traversal_form`; unlike a battle-transient field it carries on after the battle.
- **Not built:** what being in a traversal form actually *does* in battle (flying over terrain,
  say). The engine has no terrain effects on movement yet, so for now it only tracks which form is
  active.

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
- CPU-controlled Puppeteers never use it (the v1 AI doesn't use Actions).
- Not built: several Puppeteers pooling effort, or controlling things that aren't combatants.

**Skinwalkers** gain a shapeshift form from what they kill: when a Skinwalker's attack (or counter)
brings something to 0 HP and that thing's species has an entry in `SHAPESHIFTS`, the Skinwalker
gains that form. It can hold only one form per species — a repeat does nothing and the first one
stays. Forms can also be added or removed by hand on the character sheet, for a kill made outside a
battle. **What a shapeshift actually does in battle is not built yet** — for now a Skinwalker only
records its forms. The list of shapeshifts is a **placeholder**.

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

## Movement & speed (Tactics only)

Every combatant has a `speed` stat, in meters — each grid tile is 1 meter. On your turn
you can move from your turn's starting position to anywhere within `speed` meters, at any
point during the turn, not just once at the start.

Attacking or using an item spends some of that movement: your remaining range for the rest
of the turn becomes `speed − (distance from your position back to where you started this
turn)`. In other words, once you've committed to an action, you're paying for the ground
you've already covered before you can move any further. Speed fully resets at the start of
your next turn.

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

Releasing an attack prompts two rolls: `prompt_roll(20, str_bonus + form_bonus, user)` and
`prompt_roll(100, 0, user)`. Unless the attacker has the `WEAK_RANGE` ailment, a d100 result
under 50 is bumped up by 50.

- **d20 result > target's evasion class → hit.** Damage dealt is
  `int(form_damage_multiplier * (battle_strength * (d100_result / 100.0)))`, then adjusted
  by the target's element affinity. The attacker gains action meter (see below).
- **d20 result < target's evasion class → miss**, and the target gets a chance to counter:
  a fresh `prompt_roll(20, str_bonus, target)` against the original attacker's evasion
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

### Action meter → action points

You start every battle with action points equal to your `technique` stat, and an empty
(0) action meter.

On a hit **with a plain weapon attack, or a counter-attack**, action meter gained is
`(technique_stat * d100_result) / 100.0`. Action meter is a 0–100 percentage; once a gain
pushes it to 100 or past, 100 is subtracted and the combatant gains one action point.
(Leftover overflow carries over rather than being discarded.) **Actions never grant action
meter at all** — only plain attacks and counters do.

### Costs can't be free

An attack form's `cost`, and an Action's `cost` (action points) and `attacks`, must each be **at
least 1** — nothing is free, and nothing can hand attacks or action points back. Building one with
less (0, negative, or not a number) raises a `ValueError` naming the form/action, and so does
assigning a bad value later (`form.cost = 0`); a character being built or imported with one is
rejected whole, before it's registered. **Old saves are the exception:** loading must never fail
(a failed load is followed by an autosave of an empty roster), so a stored cost below 1 — e.g. an
old Action that used the previous default of 0 — is raised to 1 on load rather than rejected.
Origin forms always cost exactly 1 attack.

## Ailments

Twelve named ailments exist beyond the pre-existing `WEAK_RANGE` (see "Resolving an
attack" above). Each is `(name, turns)` — `turns=None` means it lasts until cured rather
than expiring — inflicted by an Item or an Action, same as before.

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
*that character's own* turns (removed once it hits 0), not on every turn that passes for
anyone.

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
| `available_elements` | Elements this action can be imbued with. |
| `inflict_ailments` | Optional list of `(ailment, chance, hits)` — `hits` is either a list of which of the action's hits can apply the ailment, or `ALL`. |
| `cure_ailments` | Optional list of ailment names the action cures. **Stored and filterable, but not applied in battle yet.** |
| `self_move` | Optional `(distance, direction)` forcing the user to move as part of using the action. |
| `target_move` | Optional `(distance, direction)` forcing each hit target to move. |
| `can_equip` | Optional list of species that can equip the action; empty means every species can. |

Every hit of a multi-hit action is resolved exactly like its own attack — its own d20 roll,
its own d100 roll, same hit/miss/crit rules — with one exception: a missed action-hit does
not give the target a counter attempt. Only a missed plain weapon attack can be countered.
That hit's d100 result is also what determines whether its ailment (if any) triggers.

`hits` and `targets` are independent numbers — every selected target receives the full
`hits` count (total resolutions = `hits × len(targets)`); the hits aren't split across
targets.

### Facing & forced movement (Tactics only)

Every combatant has a `facing` — one of up/down/left/right on the grid. `direction` for
`self_move`/`target_move` is one of `forward` / `back` / `left` / `right`, relative to the
**user's** facing (not the target's) — e.g. `("forward", 2)` on `target_move` shoves the
target 2 tiles in the direction the user themselves is currently facing, regardless of
which way the target is facing.

A combatant's facing starts as whatever direction they're set up facing at the start of the
battle, and turns to match the direction of their most recent voluntary move — being
forced to move doesn't turn you. Forced movement pushes tile-by-tile up to the requested
distance, stopping early if the next tile is out of bounds, off-map, or already occupied,
rather than failing outright if the exact full distance isn't clear.

`target_move` applies to a target once, after all of that target's hits are resolved, only
if at least one of them landed. `self_move` applies once per use of the action regardless
of whether anything was hit — it's the user's own motion, not contingent on connecting with
anyone.

The 3-action-point element imbue cost described under Attacks is specific to plain weapon
attacks. An action's own `cost` is its full action-point price already — choosing one of
its `available_elements` doesn't add another 3 on top.

**Assumption — action-ailment duration:** an item's `inflicts` entries carry an explicit
turn count, but an action's `inflict_ailments` entries don't (`(ailment, chance, hits)` has no
duration field). Read literally, that means an ailment an action inflicts lasts until
something cures it rather than expiring on its own — as opposed to an item-inflicted one,
which always has a set duration.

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

## AI (CPU-controlled combatants)

A `CPUEnemy` (or its party-side twin, `CPUAlly`) is a `DemonCharacter` with one extra stat,
`CPU_diff` — a small positive integer (default 1), roughly 1 (near-random) to 5+ (plays well) —
and its turns are played automatically by `Battle.take_ai_turn()` instead of waiting on a
human. Everything below applies identically to both; "opponents" means whoever's on the other
side from it, whichever side that is.

**Assumption — this whole section:** none of this behavior was spec'd; it's a first pass at
"the AI turn-based RPGs have had for decades," built to be functional and difficulty-scaled
rather than to match a specific design. Revisit freely if it plays wrong.

- **v1 only ever attacks or guards.** It doesn't use Actions or Items yet — those need
  their own selection heuristics and aren't built out. It will move toward a target in
  Tactics if none of its known forms are currently in range.
- **Guarding:** at the very start of its turn only (nothing attacked or used an item yet),
  if its health is at or below 25% of max, it guards instead of attacking with a chance of
  `min(1.0, 0.2 × CPU_diff)` — so it's more likely to play defensively when hurt the higher
  its difficulty is, and almost never bothers to at `CPU_diff` 1.
- **Targeting, at `CPU_diff` 1:** a uniformly random living opponent.
- **Targeting, above `CPU_diff` 1:** prefers an opponent it has both discovered a weakness
  on *and* can currently exploit (an element it knows that it's seen deal double damage to
  them this battle); if none qualifies, it goes for the opponent with the least health
  instead, to finish them off.
- **Form and element choice:** always picks whichever usable, in-range known form has the
  highest `damage_multiplier`. Above `CPU_diff` 1, if it has 3+ action points and knows an
  element that's a discovered weakness on its target, it imbues with that element; at
  `CPU_diff` 1 it never imbues.
- **Movement (Tactics only):** if no known form is in range of its chosen target, it moves
  to whichever reachable tile (within this turn's remaining speed) minimizes distance to
  that target — a brute-force scan of the grid, not real pathfinding, so it doesn't route
  around obstacles cleverly.
- If it ends up with nothing left it can legally do, its turn is simply ended rather than
  leaving the battle stuck.

`veins_shown` (a `DemonEnemy` field — so also on `CPUEnemy`, but meaningless on a party-side
`CPUAlly` — defaults `True`) says whether this enemy should have a
visible health bar during battle. It's purely cosmetic — the engine doesn't read it at all;
it exists for whatever renders the battle to a player to decide whether to show that
combatant's HP.
