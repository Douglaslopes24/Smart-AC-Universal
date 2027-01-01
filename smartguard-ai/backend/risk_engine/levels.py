"""Níveis de risco. A nota de 0 a 100 de um incidente cai em um deles."""

from typing import Literal

Level = Literal["info", "attention", "suspect", "critical"]
LEVELS: tuple[Level, ...] = ("info", "attention", "suspect", "critical")
LABELS: dict[Level, str] = {
    "info": "Informativo", "attention": "Atenção", "suspect": "Suspeito", "critical": "Crítico",
}  # fmt: skip

# A partir de que nota cada nível começa.
FLOORS: dict[Level, int] = {"info": 0, "attention": 25, "suspect": 50, "critical": 75}


def at_least(level: Level, minimum: Level) -> bool:
    return LEVELS.index(level) >= LEVELS.index(minimum)


def level_of(score: int) -> Level:
    return next(level for level in reversed(LEVELS) if score >= FLOORS[level])
