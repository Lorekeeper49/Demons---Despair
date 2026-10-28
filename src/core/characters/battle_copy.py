"""
Throwaway copies of characters, for test battles (see desktop/pages/battle.py).

A real battle changes the characters it uses — HP, action points, exp, a used item leaving the
locker — and every change autosaves to the roster. A test battle runs on `battle_copy`s instead:
independent copies that are never registered in core.store.characters, so nothing that happens to
them is saved to (or changes) the real characters.
"""
import copy

from core.characters.cpu_ally import CPUAlly
from core.characters.cpu_enemy import CPUEnemy
from core.characters.demon_ally import DemonAlly
from core.characters.demon_character import DemonCharacter
from core.characters.demon_enemy import DemonEnemy

# The class a character becomes when it's put on the other side — the equivalent that keeps who
# makes its decisions: a person-played character (player or DM) becomes DM-controlled, and a CPU one
# stays CPU.
_OTHER_SIDE: dict[type, type] = {
    DemonCharacter: DemonEnemy,
    DemonAlly: DemonEnemy,
    CPUAlly: CPUEnemy,
    DemonEnemy: DemonAlly,
    CPUEnemy: CPUAlly,
}


def battle_copy(character: DemonCharacter, *, ally: bool, name_suffix: str = "") -> DemonCharacter:
    """An independent copy of `character` that fights for the party (`ally=True`) or against it.

    The copy is never registered or saved, and shares nothing mutable with the original. If
    `character` is already on that side it keeps its class; otherwise it becomes the other side's
    equivalent (a DemonCharacter/DemonAlly becomes a DemonEnemy, a CPUAlly a CPUEnemy, and the
    other way round) — see _OTHER_SIDE. `name_suffix` is added to every one of its names (to tell
    two copies of the same character apart).
    """
    # Battle-only references to other characters would drag those characters into the copy.
    memo = {id(link): None for link in (character.taunted_by, character.controlled_by) if link is not None}
    clone = copy.deepcopy(character, memo)  # rebuilds through __setstate__: no __init__, so no registering/saving
    if clone.ally != ally:
        object.__setattr__(clone, "__class__", _OTHER_SIDE[type(clone)])
        clone.__setstate__(clone.__dict__)  # back-fill whatever the new class has that the old one didn't
    if name_suffix:
        object.__setattr__(clone, "names", {lang: f"{name}{name_suffix}" for lang, name in clone.names.items()})
    return clone
