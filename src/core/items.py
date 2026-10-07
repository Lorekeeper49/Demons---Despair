"""Item — a consumable — and the pool of ready-made ones."""


class Item:
    """A consumable. See BATTLE_RULES.md — an item can cure ailments, inflict ailments,
    and/or buff or debuff a stat for a number of turns; any of these may be empty."""

    def __init__(
        self,
        name: str,
        description: str,
        value: int,
        cures: list[str] = None,
        inflicts: list[tuple] = None,          # [(ailment, turns), ...]
        stat_modifiers: list[tuple] = None,     # [(stat, amount, turns), ...]
    ):
        self.name = name
        self.description = description
        self.value = value
        self.cures = list(cures or [])
        self.inflicts = [tuple(i) for i in (inflicts or [])]
        self.stat_modifiers = [tuple(s) for s in (stat_modifiers or [])]

    def __iter__(self):
        yield from vars(self).items()


# Ready-made items by name. Empty for now.
ITEM_POOL: dict[str, Item] = {}
