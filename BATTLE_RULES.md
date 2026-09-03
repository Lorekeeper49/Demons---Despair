# Battle Rules

This document is the source of truth for combat. Where the implementation had to make a
judgment call on something not fully pinned down, that's called out explicitly as an
**Assumption** — flag it if it's wrong and it gets corrected in one place.

Everything below describes a **Tactics** battle. A **Strategy** battle is the same battle
with the grid removed: there is no movement, no positions, and every action is always
considered in range. Anywhere a rule below depends on position, distance, or movement, it
simply doesn't apply in Strategy.

**TBD:** how many attacks a combatant gets per turn is not decided yet. The engine treats
it as a configurable number rather than hard-coding a guess.

## Initiative

At the start of a battle, every combatant rolls initiative: `initiative_bonus` (a stat of
its own, not derived from Dexterity or anything else) plus a d20 roll. Turn order is the
resulting list, highest first.

**Assumption:** this roll is a plain random d20, not a `prompt_roll` — prompting one dialog
per combatant (enemies included) before a battle can even begin would be slow and isn't
called out as going through the same manual/physical-dice flow as attacks.

## Rolling: `prompt_roll`

`prompt_roll(sides, bonus, *characters)` is the one function everything else rolls dice
through — usable both inside and outside of battle. It requires at least one character
(raises if none are given) and returns the exact number it lands on.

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
| `cost` | How many of your attacks-for-the-turn a single use spends. |

You get a limited number of attacks per turn (see TBD above). To attack: pick a known
form, pick a target, and optionally spend 3 action points to imbue the attack with a known
element. Skip the imbue and the attack's element is `BASIC`, which is never anyone's
weakness.

### Elements

```
BASIC, FIRE, ICE, WATER, ELECTRIC, WIND, GROUND, LIGHT, DARK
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

(Directly inspired by Persona's element system — that's the reference to reach for if
something here is unclear.)

Targeting or highlighting an enemy shows every element's effect on them as an icon — except
for elements you haven't hit them with yet this battle, which show as "?" instead.

### Resolving an attack

Releasing an attack prompts two rolls: `prompt_roll(20, str_bonus + form_bonus, user)` and
`prompt_roll(100, 0, user)`. Unless the attacker has the `WEAK_RANGE` ailment, a d100 result
under 50 is bumped up by 50.

- **d20 result > target's evasion class → hit.** Damage dealt is
  `int(form_damage_multiplier * (battle_strength * (d100_result / 100.0)))`, then adjusted
  by the target's element affinity. The attacker gains action meter (see below).
- **d20 result < target's evasion class → miss**, and the target gets a chance to counter.
  **Assumption:** a miss always gives the target one counter attempt — a fresh
  `prompt_roll(20, str_bonus, target)` against the original attacker's evasion class, using
  no form bonus and a flat `1.0` multiplier (forms aren't mentioned in the counter rule, so
  none is assumed). If it lands, it reuses the *original* d100 result for its damage and
  action-meter gain, rather than rolling a fresh one.
- **d20 result == target's evasion class:** treated as a miss (the source rules only define
  "over" as a hit and "under" as a miss; equal falls to the safer of the two).
- **Natural 20 (roulette result 50):** guaranteed hit and a critical — the d100 result is
  doubled before the damage formula is applied.
- **Assumption — natural 1 (roulette result -20):** guaranteed miss, no counter chance
  (mirrors the natural-20 case; the source rules describe the crit but not this side
  explicitly).

If the target is an ally rather than an enemy, the same roll instead heals them:
`int(form_heal_multiplier * (battle_support * (d100_result / 100.0)))`.

### Action meter → action points

You start every battle with action points equal to your `technique` stat, and an empty
(0) action meter.

On a hit, action meter gained is `(technique_stat * d100_result) / 100.0`. Action meter is
a 0–100 percentage; once a gain pushes it to 100 or past, 100 is subtracted and the
combatant gains one action point. (Leftover overflow carries over rather than being
discarded.)

## Items

Items are consumables. You can use at most one per turn, and doing so costs one attack and
ends your ability to use an action for the rest of the turn (you can still attack with
remaining attacks, if the form's cost allows it). Using an item on someone else requires
being within melee range of them; using one on yourself has no range requirement.

An item can cure ailments, inflict ailments, or buff/debuff a stat for a set number of
turns.

**Assumption — duration:** an ailment's or stat modifier's remaining turns tick down by one
at the start of each of *that character's own* turns (removed once it hits 0), rather than
on every turn that passes for anyone.

## Actions

Actions are the special moves beyond a plain weapon attack:

| Field | Meaning |
|---|---|
| `name`, `desc` | Self-explanatory. |
| `hits` | Number of hits the action makes. |
| `damage_multiplier`, `heal_multiplier` | Per-hit multipliers, same formulas as attacks. |
| `cost` | Action points spent to use it. |
| `attacks` | Attacks-for-the-turn required to use it. |
| `targets` | Number of targets you may choose. |
| `range` | Tiles the action can reach, checked the same way an `AttackForm`'s is. |
| `available_elements` | Elements this action can be imbued with. |
| `ailments` | Optional list of `(ailment, chance, hits)` — `hits` is either a list of which of the action's hits can apply the ailment, or `ALL`. |
| `self_move` | Optional `(distance, direction)` forcing the user to move as part of using the action. |
| `target_move` | Optional `(distance, direction)` forcing each hit target to move. |

Every hit of a multi-hit action is resolved exactly like its own attack — its own d20 roll,
its own d100 roll, same hit/miss/crit rules — with one exception: a missed action-hit does
not give the target a counter attempt. Only a missed plain weapon attack can be countered.
That hit's d100 result is also what determines whether its ailment (if any) triggers.

**Assumption — hits × targets:** `hits` and `targets` are independent numbers with no
stated relationship between them, so every selected target receives the full `hits` count
(total resolutions = `hits × len(targets)`), rather than the hits being split across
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

**Assumption — when it triggers:** `target_move` applies to a target once, after all of
that target's hits are resolved, only if at least one of them landed. `self_move` applies
once per use of the action regardless of whether anything was hit — it's the user's own
motion, not contingent on connecting with anyone.

**Assumption — element cost:** the 3-action-point element imbue cost described under
Attacks is specific to plain weapon attacks. An action's own `cost` is its full action-point
price already, so choosing one of its `available_elements` doesn't add another 3 on top.

**Assumption — action-ailment duration:** an item's `inflicts` entries carry an explicit
turn count, but an action's `ailments` entries don't (`(ailment, chance, hits)` has no
duration field). Read literally, that means an ailment an action inflicts lasts until
something cures it rather than expiring on its own — as opposed to an item-inflicted one,
which always has a set duration.

Using an action always ends your turn immediately, even if you had attacks left — same as
running out of attacks does. You're free to use an action after attacking, as long as you
still have more than 0 attacks remaining.

## Guarding

If you haven't attacked or used an item yet this turn, you may guard instead: every element
is treated as at least a resist against you — including your own weakness, which takes half
damage instead of double — but an immunity or an absorb you already have stays as good as
it was; guarding doesn't downgrade either of those. In exchange, your evasion class drops to
0 until the start of your next turn. Guarding ends your turn immediately. The only thing
you're allowed to do before guarding is move.
