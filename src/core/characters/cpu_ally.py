"""CPUAlly — a CPUEnemy that fights for the party."""
from core.characters.cpu_enemy import CPUEnemy


class CPUAlly(CPUEnemy):
    """A CPUEnemy that fights for the party instead of against it."""
    _IS_ALLY = True
    _ROLE = "CPU ally"
