import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))

from core.models import DemonCharacter, Action, Item, SoulAttachment

test_character = DemonCharacter(
    **{
        "names": {
            "English": "Kael Ashveil",
            "日本語": "カエル・アッシュヴェイル",
        },
        "species":    "Half-Demon",
        "background": "A former soldier who made a pact with a minor demon to survive a losing battle. Now hunted by both sides.",
        "appearance": "Tall with ashen skin, a scar running across his left eye, and faintly glowing red irises.",
        "health":        80,
        "strength":      14,
        "defense":       10,
        "dexterity":     12,
        "technique":      9,
        "support":        5,
        "constitution":  11,
        "intelligence":   8,
        "wisdom":         7,
        "charisma":       6,
        "proficencies": [
            "intimidation",
            "survival",
        ],
        "proficiency_bonus":   3,
        "health_exp":        20,
        "strength_exp":       4,
        "dexterity_exp":      7,
        "credits":          150,
        "actions": [
            Action(
                name="Slash",
                description="A quick horizontal cut aimed at the torso.",
                multiplier=1.2,
                modifier=2,
                cost=1,
                range=1,
                aoe=0,
            ),
            Action(
                name="Demon Surge",
                description="Channels demonic energy into a powerful strike. Costs stamina.",
                multiplier=2.5,
                modifier=1,
                cost=3,
                range=1,
                aoe=1,
            ),
        ],
        "locker": [
            Item(name="Iron Ration",      description="Enough food for one day.",           value=2),
            Item(name="Worn Shortsword",  description="A backup blade, slightly rusted.",    value=15),
            Item(name="Demon Shard",      description="A fragment of his original pact stone.", value=80),
        ],
        "attachments": {
            "chest": SoulAttachment(
                name="Demon Husk",
                description="Hardened demonic skin fused to his torso. Increases defense.",
                can_be_on=["chest"],
                defense=3,
            ),
        },
    }
)
