class Action:
    """A special move — see BATTLE_RULES.md. Resolution lives on core.battle.Battle,
    since it needs turn/positioning context an Action instance doesn't have on its own."""

    def __init__(
        self,
        name: str,
        description: str,
        cost: int,
        hits: int = 1,
        damage_multiplier: float = 1.0,
        heal_multiplier: float = 1.0,
        attacks: int = 1,
        targets: int = 1,
        range: int = 1,
        available_elements: list[str] = None,
        ailments: list[tuple] = None,
        self_move: tuple = None,    # (distance, direction) forced movement on the user
        target_move: tuple = None,  # (distance, direction) forced movement on each hit target
        desc: str = None,  # accepted as an alias for `description` (matches BATTLE_RULES.md's field name)
    ):
        self.name = name
        self.description = desc if desc is not None else description
        self.hits = hits
        self.damage_multiplier = damage_multiplier
        self.heal_multiplier = heal_multiplier
        self.cost = cost
        self.attacks = attacks
        self.targets = targets
        self.range = range
        self.available_elements = list(available_elements or [])
        # each entry: (ailment: str, chance: int, hits: list[int] | "ALL")
        self.ailments = [tuple(a) for a in (ailments or [])]
        # (distance: int, direction: "forward" | "back" | "left" | "right") — see BATTLE_RULES.md
        self.self_move = tuple(self_move) if self_move else None
        self.target_move = tuple(target_move) if target_move else None

    def __iter__(self):
        yield from vars(self).items()

# Ready-made actions by name. Empty for now — fill it like
#   {a.name: a for a in (Action("Name", "description", cost=3), ...)}
ACTION_POOL: dict[str, Action] = {}