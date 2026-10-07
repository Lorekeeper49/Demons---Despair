"""SoulAttachment — a stat-buffing attachment worn in a body slot — and the pool of ready-made ones."""


class SoulAttachment:
    def __init__(
        self,
        name: str,
        description: str,
        can_be_on: list[str] = None,
        stat_buffs: dict = None,
        **stat_buff_kwargs,
    ):
        self.name = name
        self.description = description
        self.can_be_on = can_be_on or ["head", "chest", "arms", "legs", "feet", "hands"]
        # Buffs can be given as a `stat_buffs` dict (what __iter__ exports, so it round-trips)
        # or as plain keyword arguments, e.g. SoulAttachment("Ring", "...", strength=2).
        self.stat_buffs = {**(stat_buffs or {}), **stat_buff_kwargs}

    def __iter__(self):
        yield from vars(self).items()


# Ready-made soul attachments by name. Empty for now.
SOUL_ATTACHMENT_POOL: dict[str, SoulAttachment] = {}
