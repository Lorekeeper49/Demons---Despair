"""Single-user desktop app state shared between pages."""
from __future__ import annotations
from dataclasses import dataclass, field
from core.models import DemonCharacter
from core.battle import Battle

selected_character: DemonCharacter | None = None
page_subroute: str = ""
current_battle: Battle | None = None


@dataclass
class MusicTrack:
    src: str = "background"
    loop_start: float = 29.650   # seconds
    loop_end: float = 108.002    # seconds
    title: str = "Background Music"


@dataclass
class AmbienceTrack:
    src: str = ""
    loop_start: float = 0.0
    loop_end: float = 0.0
    title: str = ""


current_music: MusicTrack = MusicTrack()
current_ambience: AmbienceTrack = AmbienceTrack()
