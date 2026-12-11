GAME_TITLE = "Demons & Despair"
TITLE_WORDS = [
    "DEMONS", "DESPAIR", "DIVISIONS", "DEATH", "DUNGEONS", "DESTINY",
    "DRAGONS", "DESTRUCTION", "DESPERATION", "DEVASTATION", "DOOM",
    "DREAD", "DECREES", "DEITIES", "DYNASTIES", "DATA", "DIRGES", "DANGERS",
]
ALL_SKILLS = [
    "Acrobatics", 
    "Animal Handling", 
    "Ethereal", # Arcana
    "Athletics", 
    "Deception",
    "History", 
    "Insight", 
    "Intimidation", 
    "Investigation", 
    "Medicine",
    "Nature", 
    "Perception", 
    "Performance", 
    "Persuasion", 
    "Religion",
    "Sleight of Hand",
    "Stealth",
    "Survival",
]
# The tabs of a character's sheet, in display order. The DM can lock any of them for a player
# (see DemonCharacter.set_tab_locked).
CHARACTER_SHEET_TABS = ["overview", "stats", "experience", "skills", "actions", "locker"]
# The six DnD-style ability scores — roleplay stats. "Vigor" is DnD 5e's Strength, renamed so it
# isn't confused with the battle stat `strength` below.
ABILITY_SCORES = ["vigor", "dexterity", "constitution", "intelligence", "wisdom", "charisma"]
# The six battle stats (see BATTLE_RULES.md). `health` is the max-health stat; a character's
# current HP is the separate `DemonCharacter.health` attribute.
BATTLE_STATS = ["health", "strength", "defense", "speed", "technique", "support"]
# Which ability score each skill's bonus is based on (standard DnD 5e, with Arcana -> Ethereal
# and Strength -> Vigor).
SKILL_ABILITIES = {
    "Athletics":       "vigor",
    "Acrobatics":      "dexterity",
    "Sleight of Hand": "dexterity",
    "Stealth":         "dexterity",
    "Ethereal":        "intelligence",
    "History":         "intelligence",
    "Investigation":   "intelligence",
    "Nature":          "intelligence",
    "Religion":        "intelligence",
    "Animal Handling": "wisdom",
    "Insight":         "wisdom",
    "Medicine":        "wisdom",
    "Perception":      "wisdom",
    "Survival":        "wisdom",
    "Deception":       "charisma",
    "Intimidation":    "charisma",
    "Performance":     "charisma",
    "Persuasion":      "charisma",
}
ALL_ELEMENTS = [
    "BASIC", "FIRE", "ICE", "WATER", "ELECTRIC", "WIND", "GROUND", "LIGHT", "DARK", "PSYCHIC",
]
ELEMENT_AFFINITIES = ["normal", "weak", "resist", "immune", "absorb", "reflect"]