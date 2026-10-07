"""DemonAlly — a party character whose decisions the DM makes."""
from core.characters.demon_character import DemonCharacter


class DemonAlly(DemonCharacter):
    """A character fighting for the party whose decisions the DM makes (an NPC companion)."""
    _CONTROLLER = "dm"
    _ROLE = "DM ally"
