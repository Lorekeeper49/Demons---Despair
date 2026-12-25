# COMBAT RULES

*Version 1.0 — Player Reference*

---

## Overview

Combat in this game uses a **grid-based tactical system** (called **Tactics** mode). There's also a simplified **Strategy** mode, which removes the grid entirely—no movement, no positioning, and all attacks are always in range. Unless stated otherwise, everything below assumes Tactics mode.

Each character has a limited number of **attacks per turn**, defined by their `attack_limit` stat (default: 1). This is per character, not a global rule.

Every combatant is either a **player character**, a **DM ally** (an NPC fighting with the party), an **enemy** (controlled by the DM), a **CPU enemy**, or a **CPU ally**. CPU-controlled ones play themselves; everyone else is rolled for by a person.

### Defense

Whenever a character takes damage, subtract their **Defense** from it first: `damage taken = damage − Defense`. But a hit always does at least **5% of its damage before Defense** (rounded up, so at least 1): no amount of Defense shrugs a hit off completely. This comes last — after the d100 roll, multipliers, crits, and elemental Weak/Resist — and it only ever reduces damage; it doesn't affect healing. Damage over time (Burn, Poison) is the one exception: Defense doesn't reduce it. A character's **Evasion Class** is their **Dexterity**.

---

## 1. Starting a Battle: Initiative

When combat begins, every participant rolls for initiative:

- Roll a **d20**, adding your **initiative bonus**.
- The highest roll goes first, then descending order.
- **Natural 20:** You go first, no matter what anyone else rolled.
- **Natural 1:** You go last, no matter what.
- **Tie:** All players that tied are put in the same spot and roll an additional d20 to determine order.  Or you can negotiate between each other to see what the order should be.

---

## 2. Rolling Dice

Whenever the game asks you to roll, you'll see a **roulette** appear on screen. You can either:

- **Spin it manually**—the game picks a random result for you.
- **Type in a number**—if you're rolling a physical die at home, enter what you rolled.

### Advantage & Disadvantage

Some rolls are made with **advantage** or **disadvantage**:

- **Advantage:** Roll twice and take the higher result.
- **Disadvantage:** Roll twice and take the lower result.

### The d20 Special Rule

When rolling a d20:

- A **natural 20** is an critical success (the roulette will show a fixed `50` result, bypassing all modifiers).
- A **natural 1** is an critical failure (the roulette will show a fixed `-20` result).

### The Party Bonus

The DM can give the whole party a **d20 bonus** (or a penalty) and change it whenever they like. Every d20 any party member rolls, for anything, becomes:

**d20 + the roll's usual bonus + the party bonus**

Enemies never get it, it only affects d20s, and natural 1s and 20s are still `-20` and `50`. If an enemy Puppeteer is controlling a party member's turn, the Puppeteer is the one rolling, so there's no party bonus on that turn.

---

## 3. Movement (Tactics Only)

Each character has a **speed** stat in meters. Every grid tile equals 1 meter.

On your turn, you can move up to your speed in any direction. You can split this movement up—move a little, attack, move some more—but there's a catch:

> **Movement Cost:** The distance you've already traveled this turn reduces how far you can move *after* you attack.
> *Example: If your speed is 6 and you move 3 tiles before attacking, you only have 3 tiles of movement left for the rest of your turn.*

Your speed resets completely at the start of your next turn.

> **Moving doesn't count until you act.** Every spot your movement can reach is lit on the map, and you can move around inside that area as often as you like, even back to where you started. Nothing is spent until you **attack or use an Action** (or change altitude, switch forms, or end your turn). Then the path from where you started to where you're standing counts: its movement is spent, any Dangerous tiles on it hurt once, and a new area is lit from your new spot with what's left.

### Terrain

The map can have different kinds of tile, painted when the battle is set up:

| Tile | What it does |
| --- | --- |
| **Default** | Costs 1 movement to enter. |
| **Difficult** | Costs **2 movement** to enter. |
| **Dangerous** | Costs 1 movement to enter, and deals **10% of your max health** as BASIC damage (reduced by Defense, like any damage) every time you enter one. |
| **Water** | Costs 1 movement to enter. Sea creatures' shapeshifts (sharks, whales, squid and the like) need it. |
| **Void** | Not part of the map. Nothing can enter it. |

You can walk around void tiles and other characters, but not through them. Your route is the cheapest one available; when two cost the same, it takes the one over fewer Dangerous tiles. To pick a different route, move in shorter steps.

**Sprinting.** On your turn you can spend **3 action points** to sprint: your speed is **doubled** for the rest of the turn, but you **can't guard** that turn.

**Bodies and size.** Everyone takes up 1 tile and is 1 meter tall, but some shapeshifts are bigger: x tiles across, y tiles long and z meters tall (a 2x3x2, say). The long side runs the way the body faces, so it turns when you turn — unless there's no room, in which case you keep facing the way you were. A big body only goes where all of it fits, so it can't squeeze through a gap narrower than itself, and it's hurt once per step if it moves onto any dangerous ground.

**Height and flying.** Distance counts height too: you can only reach someone if they're within range across the map *and* up or down, so a tall creature can hit a flyer that a short one can't. Everyone's altitude (meters off the ground) is shown in battle.
- Only something that can fly can leave the ground. To **take off** you need **25 speed** (your flying form's bonus counts) or to be **sprinting**; once you're up, each meter up or down costs 1 movement.
- A flyer can hover over someone shorter, and over void, and dangerous ground can't hurt it. It can't land on void or on someone.
- If you stop flying while you're off the ground (switching out of a flying form or shape), you **fall**: you land on the nearest spot you fit and take damage for every meter you fell.

---

## 4. Attacking

Every character knows a set of **attack forms** (weapons, spells, etc.) and a set of **elements** they can imbue their attacks with.

Each attack form has:

| Stat                        | What It Means                                               |
| --------------------------- | ----------------------------------------------------------- |
| **Range**             | How many tiles away you can hit. Range 1 = melee.           |
| **Bonus**             | Added to your d20 roll to hit.                              |
| **Damage Multiplier** | Multiplies your damage roll (see below).                    |
| **Heal Multiplier**   | Multiplies your healing roll when targeting an ally.        |
| **Cost**              | How many of your`attack_limit` uses this attack consumes (at least 1 — nothing is free). |

### Elements

You may spend **3 Action Points** to imbue an attack with an element you know. If you don't, the attack is **BASIC**, which may have other affinities (see below) but is **never** a weakness.

Available elements:

> BASIC • FIRE • ICE • WATER • ELECTRIC • WIND • GROUND • LIGHT • DARK

### Affinities (Defensive Reactions)

Every character has an affinity toward each element, which determines how they react when hit:

| Affinity         | Effect                                                                        |
| ---------------- | ----------------------------------------------------------------------------- |
| **Normal** | Takes full damage.                                                            |
| **Weak**   | Takes**double** damage.                                                 |
| **Resist** | Takes**half** damage.                                                   |
| **Immune** | Takes**no** damage.                                                     |
| **Absorb** | Takes no damage and**heals** for half of what the hit would have dealt. |

> **Hidden Knowledge:** When you target an enemy, you'll see icons showing their affinities—**but only for elements you've already hit them with this battle.** Unexplored elements show as a "?" until you test them.

---

## 5. Resolving an Attack

When you attack, you roll **two dice** at once:

1. A **d20** (plus the form's bonus, and nothing else) to see if you hit.
2. A **d100** to determine how much damage you deal.

### Step-by-Step:

1. **Compare your d20 result to the target's Evasion Class.**

   - **Higher than their Evasion → Hit!** Proceed to damage.
   - **Lower than their Evasion → Miss!** The target gets a free **counter-attack** (see below).
   - **Exactly equal → Miss.** (Ties go to the defender.)
   - **Evading trains your speed:** if an attack on you misses even though its result was **over 10**, you gain **1 speed experience**. (This counts for counter-attacks too. A natural 1 never counts.)
2. **If you hit, calculate damage:**

   > `Damage = Form Damage Multiplier × (Battle Strength × (d100 Result / 100))`
   >

   Then apply the target's elemental affinity (Weak = ×2, Resist = ÷2, etc.).
3. **Gain Action Meter** equal to:

   > `5 × Technique Stat × (d100 Result / 100)`
   >

   This fills a 0–100 meter. When it hits 100, you gain **1 Action Point**, and the meter resets (overflow carries over).

   You also gain **half your Technique (rounded down) in Action Points at the end of every turn you take** (not a turn you lose to a stun or to being knocked out). There's no limit to how many Action Points you can hold.

### Critical Hits & Fumbles

- **Natural 20 on the d20:** Guaranteed hit. Double your d100 result before applying damage.
- **Natural 1 on the d20:** Guaranteed miss. Target gets advantage on counter-attacks.
- **Heals never miss.** A hit that heals someone (a teammate, or an enemy hit by a negative-damage move) always lands, even on a natural 1, so there's no counter. You still roll the d20: a natural 20 is still a critical heal.

### Counter-Attacks (On a Miss)

If you miss with a **basic weapon attack** (not an Action—see below), the target may immediately counter:

- They roll a plain d20 (no bonus) against your Evasion.
- If they hit, they deal flat damage using a **1.0 multiplier** and the **original d100 result** from your missed attack.
- They do **not** roll a new d100 for the counter.

> **Important:** Counter-attacks cannot be countered themselves.

### Healing Allies

If you target an ally instead of an enemy, the same roll heals them instead:

> `Healing = Form Heal Multiplier × (Battle Support × (d100 Result / 100))`

A heal **never misses** (see "Critical Hits & Fumbles" above), so it never gives a counter-attack. A negative heal multiplier hurts the ally instead (that's damage, so it rolls to hit as normal), and a negative damage multiplier heals an enemy (see "Negative Multipliers" in section 7).

---

## 6. Action Points & Action Meter

You start every battle with **exactly** as many Action Points as your **Technique** stat. Nothing carries over from a previous battle.

Your **Action Meter** starts at 0. Each time you land a hit with a basic attack or a counter-attack (never an Action), you gain meter as described above. Once the meter hits 100, it converts into **1 Action Point** and resets.

> **Example:** Your Technique is 8. You roll a d100 of 65. You gain 5 × 8 × 0.65 = 26 meter. If you already had 80 meter, you'd hit 106—gain 1 Action Point, and carry over the 6 leftover.

At the end of every turn you take, you also gain **half your Technique (rounded down)** in Action Points — 4 for a Technique of 8. There's no limit to how many you can hold.

Action Points are spent on **Actions** (special moves) and on **imbuing basic attacks with elements** (cost: 3 AP).

---

## 7. Actions (Special Moves)

Actions are powerful techniques beyond a basic attack. Each Action has:

| Stat                               | What It Means                                                                    |
| ---------------------------------- | -------------------------------------------------------------------------------- |
| **Name / Description**       | What it does.                                                                    |
| **Hits**                     | How many separate attacks this Action makes.                                     |
| **Damage / Heal Multiplier** | Per-hit multiplier (same formula as basic attacks).                              |
| **Cost**                     | Action Points required to use it (at least 1).                                   |
| **Attacks**                  | How many of your`attack_limit` this Action consumes (at least 1).                |
| **Targets**                  | How many enemies/allies you can choose.                                          |
| **Range**                    | How far it reaches.                                                              |
| **Available Elements**       | Which elements its hits can have. Every Action has at least one, and **never Basic**. |
| **Ailments**                 | Optional status effects (chance to apply, per hit). See "Ailment Rolls" below. |
| **Cures**                    | Optional ailments it removes. They come off a target if at least one hit lands on that target; a complete miss cures nothing. A hit on a teammate is a heal, which never misses, so curing a teammate always works. |
| **Forced Movement**          | May push the user or target in a direction (see below).                          |
| **Needs Form**               | Optional: the form you have to be in to use it (see "Forms" below).              |
| **Ends In Form**             | Optional: the form you're in once it's done (see "Forms" below).                 |
| **Species**                  | Which species can learn it. There are at least 25 for every species.             |
| **Area**                     | Optional: hits everyone in a circle around you, around a spot you aim at, or around you as you rush forward (see "Area Actions" below). |
| **Radius**                   | For an area Action: how many meters (tiles) the circle reaches.                  |

### Elements on Actions

Every hit of an Action has an element, and it's never Basic. You pick it when you use the Action:

- **The first element you pick is free.**
- A multi-hit Action with more than one element available lets you pick a **different element for each hit**. Each different element past the first costs **+1 AP**: picking Fire, Ice, Fire costs 1 extra and Fire, Ice, Wind costs 2 extra.

### Forms

Some species are always *in* a form: an Origin in a traversal form, a Dragonborn in an element form, a Skinwalker in a shapeshift.

- An Action can **need a form**. You have to be in it already, for example by switching into it first.
- An Action can **end in a form**. Once it's done, you're in that form. If it names no form, yours doesn't change. You must have that form: a Skinwalker must have collected that creature and have room for its body, and an Origin must know that traversal form.
- That form is what your turn ends on, so its affinities are the ones you take on. A Dragonborn's Action that names no form leaves you on the element of its last hit.
- This is how an Origin or a Dragonborn changes form twice in one turn: the free switch, then an Action that ends in another form.

### Multi-Hit Actions

Each hit of a multi-hit Action is resolved separately:

- Roll d20 (plus the Action's own to-hit bonus, if it has one) and d100 **for each hit**.
- Each hit can miss or crit independently (a hit that heals never misses).
- **Exception:** If a hit misses, the target **does not** get a counter-attack. Only basic attacks provoke counters.

**Ailment Rolls:** When a hit lands and that hit can cause an ailment, roll **another d100** just for the ailment. If it's at or under the ailment's chance, the ailment sticks. This roll is never bumped up to 50 like the damage d100 is, so a 30% chance really is 30%.

**Targeting Multiple Enemies:** If an Action has `hits: 3` and `targets: 2`, you roll 3 hits against *each* target—6 total resolutions.

> **Using an Action ends your turn immediately**, even if you have attacks left. You can use an Action after making basic attacks, as long as you still have at least 1 attack remaining in your limit.

### Area Actions

Some Actions don't pick their targets: they hit **everyone in a circle**.

- **Around you:** the circle is centred on you. A big creature's circle starts from the edge of its body.
- **Around a spot:** you aim at a tile within the Action's range, and the circle is centred there.
- **A rush:** you charge in a straight line (the Action's own forced movement), and the circle travels with you. Everyone within the radius of you **anywhere along the way**, including where you started, gets hit. The rush stops early at anyone you can't get past, and they get hit too. You move first, then the hits are rolled. If the rush kills you (say, across Dangerous ground), nobody is hit.
- The **radius** is how many meters (tiles) the circle reaches. A tile is in it if its centre is.
- **Everyone** with any part of their body in the circle is caught, **except you**, however high they're flying. Your allies get the Action's healing; enemies take its damage. Its ailments, cures and pushes hit everyone caught, allies too, so watch where you aim. (The one exception: Taunted never lands on your own allies.)
- Every caught target takes all of the Action's hits, each rolled as usual.
- You can't use it if the circle would catch nobody. If you're Taunted, the circle has to catch whoever taunted you.
- **In Strategy mode** there's no map, so you pick targets instead: up to the radius rounded down (at least 1). You can pick allies, but never yourself.

### Negative Multipliers

A damage or heal multiplier can be **negative**, which turns it around:

- **Negative heal on an ally hurts them.** It's worked out like healing, but dealt as damage: their affinities and Defense apply.
- **Negative damage on an enemy heals them.** It's worked out like damage, but given as healing: no affinities, no Defense.
- The hit still has to land first.

---

## 8. Forced Movement (Tactics Only)

Some Actions force the user or target to move.

- **Direction** is always relative to the **user's facing**, not the target's.
- If an Action says `"forward, 2"`, it pushes the target 2 tiles in the direction the user is currently looking.
- Forced movement stops early if the next tile is out of bounds, off the map, or occupied.
- Being forced onto a **Dangerous** tile hurts just like walking onto one.

**Facing:** Your character starts facing a direction you choose at battle start. Moving voluntarily turns you to face the direction you moved. Forced movement does **not** change your facing.

**When forced movement triggers:**

- `self_move` applies once per Action use, regardless of whether you hit anything.
- `target_move` applies once, after all hits against that target are resolved, but only if at least one hit landed.

---

## 9. Items

You may use **one item per turn**. Doing so:

- Costs **1 attack** from your attack limit.
- Ends your ability to use Actions for the rest of the turn (you can still make basic attacks if you have attacks left).

**Range:** Using an item on an ally requires being within melee range. Using it on yourself has no range requirement.

Items can:

- Cure ailments.
- Inflict ailments on enemies.
- Buff or debuff stats for a set number of turns.

> **Ailment Duration:** Counts down at the start of *each affected character's own turn*, not globally. (An Action's ailments affect 3 of your turns; see section 14.)

---

## 10. Guarding

If you haven't attacked or used an item yet this turn, you may **Guard** instead.

**Effects:**

- All elements are treated as **at least Resist** against you (even your Weakness becomes half damage).
- Existing Immunities and Absorbs stay as good as they are—Guarding never downgrades them.
- **Downside:** Your Evasion drops to 0 until the start of your next turn.

Guarding ends your turn immediately. You may only move before Guarding—no attacks, no items, no Actions.

---

## 11. Passing

You may voluntarily end your turn at any time, with no cost and no restriction.

- Before acting.
- After some attacks but not all.
- After moving.
- Whenever you want.

There is no penalty for passing.

---

## 12. Quick Reference: Turn Structure

1. **Start of Turn:** Reset movement speed. Tick down ailment/buff durations (a Paralysis, Frozen or Sleep then skips the turn).
2. **Move (optional):** Up to your speed, split however you like.
3. **Take Actions (in any order):**
   - Basic attacks (up to your `attack_limit`).
   - Imbue basic attacks with elements (costs 3 AP each).
   - Use **one** Action (costs AP, ends turn immediately).
   - Use **one** item (costs 1 attack, ends Action usage for the turn).
4. **Guard** (only if you haven't attacked or used an item yet).
5. **Pass** (end turn voluntarily at any point).
6. **End of Turn** (however it ends): gain **half your Technique** (rounded down) in Action Points, unless the turn was skipped. Burn, Poison and Regeneration trigger.

---

## 13. Strategy Mode (Gridless)

In Strategy mode, all of the above rules apply **except**:

- No movement, no positions.
- All attacks are always considered in range.
- Forced movement and facing rules do not apply.

Everything else—rolling, AP, affinities, Actions, items, Guarding—works identically.

---

## 14. Status Ailments

Ailments are lasting effects put on a character by Actions or Items. Most hurt; a couple (Regeneration, and in a way Enraged) help.

### Getting and Losing Them

- **From an Action:** when a hit lands, roll a separate d100 for its ailment (see "Ailment Rolls" in section 7). An ailment from an Action affects **3 of its owner's turns**.
- **From an Item:** always applies, and lasts for the number of turns the Item says.
- **Counting down:** an ailment counts down at the start of *its owner's own turn*. A 3-turn ailment affects its owner's next 3 turns (a Poison hurts at the end of all three) and is gone as their fourth begins. The battle screen shows how many turns each ailment has left after the current one ("last turn" on its final one).
- **Knocked out:** a knocked-out character's turns are skipped, but their ailments still count down. Burn and Poison don't hurt them while they're down.
- **Curing:** an Action or Item that cures an ailment removes it from each target it reaches (an Action's needs at least one of its hits to land on that target).
- **Technical hits** also remove the ailment that made them technical (see below).
- **No stacking:** getting an ailment you already have doesn't add a second one; it restarts the one you have at its full turns (it's never shortened, though). So being poisoned twice still only poisons you once, for 3 more turns.

### Damage and Healing Over Time

Burn, Poison, Regeneration and Sleep work **over time**: each time they trigger, they deal or heal **10% of the character's max health** (rounded down).

- **Burn** and **Poison** trigger at the end of the afflicted character's own turn, even a skipped one.
- **Regeneration** heals at the end of the character's own turn.
- **Sleep** heals at the end of **everyone's** turn.
- Damage over time **ignores Defense**, but follows the character's **affinity** to its element (Fire for Burn, Basic for Poison): resisting Fire halves a Burn, being immune to it stops it, and so on. A Reflect affinity acts as Immune, since there's nobody to reflect it onto.

### The Ailments

| Ailment | What it does | Technical against it |
|---|---|---|
| **Growing Weakness** | Every hit that lands on them is a **critical**. | A natural 20. |
| **Burn** | Fire damage over time. | Wind. |
| **Poison** | Basic damage over time. | — |
| **Paralysis** | Their turn is **skipped**. Attacks **can't miss** them (except on a natural 1). Hitting them with a melee weapon has a **50% chance** to pass the Paralysis to the attacker instead, with whatever time it had left. | Ground. |
| **Frozen** | Their turn is **skipped**. | Any element **except** Ice, Water, Light or Dark. |
| **Sleep** | Their turn is **skipped**, and they heal at the end of everyone's turn. A hit that lands has a **90% chance** to wake them. | — |
| **Prone** | They can still move and use Items, but **can't attack, use Actions or guard**. | — |
| **Locked** | They **can't move**, sprint or fly up or down, and can't use an Action that moves themselves. | Any Action that pushes them. |
| **Taunted** | They can only attack or use Actions on **whoever taunted them**. | Psychic. |
| **Forgetfulness** | They **can't use Actions** and **can't imbue** attacks with an element (Basic only). | Psychic. |
| **Regeneration** | Heals over time, and all healing they receive is **×1.25**. | — |
| **Enraged** | They **can't guard or use Items**, but deal **×1.25 damage**. | Psychic. |

### Technical Hits

Hitting someone with the right thing for one of their ailments (the right-hand column above) is a **technical hit**:

- It deals **×1.5 damage**, on top of everything else (crits, affinities, guarding and so on).
- It **removes** that ailment the moment it lands.
- On a basic attack or counter, it **doubles the Action Meter** you gain. (Actions never give meter.)
- It gives **1 Technique experience**.

Technical hits only happen when dealing damage, never when healing.

### Fine Print

- A natural 1 still misses a Paralyzed character.
- Counter-attacks follow all of these rules too (crits, can't-miss, technical hits, waking from Sleep), except Paralysis passing to the attacker.
- A Taunted character trying to target anyone else is simply not allowed to; nothing gets redirected.

---

## 15. Species

There are no classes — what a character can do comes from their **primary species**. A **secondary species** is optional (cross-species children exist) and is lineage only; it never changes your abilities.

- **Elements vs. forms.** Each species can only know so many **elements**; **forms** are the weapons/attacks you imbue with them.
- **Weapons** are built into your species, and everyone but a demon has **bare hands**. If the story gives you a weapon of your own, it's added to you as a **custom form**; it can also be your own version of one you already have.
- **Human** — no innate magic. Every human has the same weapons: battleaxe, spear, sword, bow, whip, maul and mace. Learns elements.
- **Dragonborn** — knows every element, and has one attack form per element (range 10, more damage up close). Using one costs no action points; it's simply that element. When your turn ends, you take on the strengths and weaknesses of the last element you used that turn, until a later turn ends on a different one.
- **Necrowitch** — pulls weapons from their back. You can carry one custom weapon for every 25 Strength, up to 8 (what's built in doesn't count). Their own set of weapons is still to be decided. Always cross-species: you must have a secondary species.
- **Origin** — has one attack (range 10; it looks different with each element you imbue) that works in any traversal form. **Traversal** forms are for moving around the map, not for fighting: you're in at most one at a time and can change once per turn, for free. A **runner** moves faster; a **flyer** isn't slowed or hurt by difficult or dangerous ground and can fly over void; a **digger** passes under other characters and dangerous ground; a **swimmer** swims and breathes underwater; a **light** form is a constant source of light. When your turn ends, you take on the strengths and weaknesses of the traversal form you're in.
- **Puppeteer** — fights with bare hands or a custom weapon, but mainly: spend a **full action** (ends your turn) and action points (the cost depends on the target) to take over an opponent's next turn — but first you must succeed a **Charisma roll** (d20 + your Charisma bonus) of at least that target's **puppet difficulty**. The cost and your turn are spent even if you fail. You play that turn, rolling for them: they act for **your** side that turn. Some things can't be controlled.
- **Skinwalker** — fights bare-handed in their own body. Killing an animal or mythical creature gives you its shapeshift form, one per species (some species, like the game's own peoples, never give one). In battle you can turn into any form you have, or back, once per turn, for free: you get that creature's attacks, speed, way of moving and size at once, and its strengths and weaknesses when your turn ends. A bigger body needs room around you. A **sea creature** (a shark, whale, dolphin, squid, octopus, jellyfish, ray, eel or sea serpent) needs water: you can only turn into one with part of its body on a Water tile, so never in a Strategy battle, which has no map. It can leave the water, but once none of it is on Water it's **beached**: it can't move (or use an Action that moves it) until you change form. Others can still push it, even back into the water.
- **Demon** — only ever played by the computer (as an enemy or an ally), never by a player or the DM. Every demon is one **type** of demon, which gives it just two attacks: a **light** one that uses one attack (normal damage and support, from range) and a **strong** one that uses two attacks (2.5× damage, half support, up close). Each type of demon can change those, and each type has its own size on the map (how many tiles across and long, and how tall). Demons have their own Actions, which no one else can learn — and they can't learn anyone else's. A demon doesn't pick its Actions either: each type of demon has its own list, and every demon of that type has exactly those. The same goes for its stats, skills and elements: they're its type's, and demons never level up.

---

---

## 16. Falling: Knocked Out, Death and Explosions

### When a Party Member Hits 0 HP

You're not dead. You're **knocked out**:

- You stay where you fell and can still be targeted, but you **skip your turns** and can't counter.
- You get a **Death Gauge** equal to **half your max HP**. Damage now comes off the Death Gauge instead.
- **Any healing** gets you back up, healing you from 0.
- Your Death Gauge **never refills during the battle**. If you get knocked out again, it's exactly where you left it. It only resets once the battle is over.
- If your Death Gauge runs out, you **die**. Death is permanent.

### Battles Where the Fallen Leave

Some battles are set up so that the fallen **leave the fight** instead. A party member who hits 0 HP is taken out of the battle (off the map, can't be targeted) until it's over, then rejoins the party at **full HP**. Nobody dies in these battles.

### When an Enemy Hits 0 HP

Depending on the enemy, it either:

- **Explodes** (the default), or
- **Is knocked out** and leaves the fight, disappearing from the map so nobody wastes attacks on it.

### Explosions

Anyone who **dies** explodes, enemy or party member:

- The dead take up no space and vanish from the map.
- The blast is a **sphere twice the size (volume) of their body**, centered on it. In Strategy mode it catches **everyone**.
- The blast is **half the exploder's max HP × the d100 of the hit that finished them** (a d100 of 60 means 60%; a critical's doubled d100 makes a bigger blast). Ailments, terrain, falls and other explosions count as 100.
- The exploder's **own side takes that much damage** (Basic element, reduced by Defense as usual), and the **other side is healed** by that much. An enemy's explosion can get knocked-out party members back up; a party member's explosion eats into knocked-out teammates' Death Gauges.
- An explosion can finish off the exploder's own teammates, who explode in turn.

### Winning

A side loses once **everyone on it is down**: knocked out, gone or dead.

