"""Single-user desktop app state shared between pages."""
from __future__ import annotations
import asyncio
from dataclasses import dataclass, field
from core.models import DemonCharacter
from core.battle import Battle

selected_character: DemonCharacter | None = None
page_subroute: str = ""
sheet_back: str = "/characters"  # where that sheet's back button leads (desktop/table.py's open_sheet)
current_battle: Battle | None = None
placement_facing: str = "right"  # the facing a player picks while placing their character (battle setup)
current_battle_is_test: bool = False  # the battle in progress is a test battle (on copies — see battle_copy)
battle_screen: tuple | None = None    # the battle screen on show: (an element that dies with it, its refresh)
cpu_loop: asyncio.Task | None = None  # the one loop playing CPU turns (desktop/pages/battle.py), if running
cpu_loop_client = None                # the client that loop rolls any dice dialogs on
cpu_stalled: bool = False             # the CPUs couldn't hurt each other, so control was handed back
cpu_waiting: bool = False             # a CPU has done something and its wait (the enemy speed) isn't over
cpu_next: bool = False                # Next was clicked: end that wait now
# What the last CPU step did, shown until anything else happens: (battle, who, log lines, the log's length)
cpu_report: tuple | None = None
# What the person whose turn it is is setting up on the battle screen, kept across redraws (the screen
# redraws after anything happens): user, mode (attack/action/item/control or None), form, element,
# action (None = the Action list is showing), elements (one per hit), targets, center (an area Action's
# aimed tile), aiming (the next map click aims it). See desktop/pages/battle.py's _turn_pick.
turn_pick: dict | None = None

# The DM Operator's manuscript, kept while the DM is on another screen (a battle, say): its text, file
# name and how far down it's scrolled (pixels). `video` is the loaded video's path.
manuscript: dict = {"text": "", "name": "", "scroll": 0}
video: str | None = None


@dataclass
class MusicTrack:
    """The simple bg-music channel's track (desktop/audio.py) -- empty by default: the title screen's
    music is the title-theme song now, played through desktop/music_player.py."""
    src: str = ""
    loop_start: float = 0.0   # seconds
    loop_end: float = 0.0     # seconds
    title: str = ""


@dataclass
class AmbienceTrack:
    src: str = ""
    loop_start: float = 0.0
    loop_end: float = 0.0
    title: str = ""


current_music: MusicTrack = MusicTrack()
current_ambience: AmbienceTrack = AmbienceTrack()
