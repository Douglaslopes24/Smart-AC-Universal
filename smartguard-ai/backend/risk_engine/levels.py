"""Níveis de risco. A nota de 0 a 100 de um incidente cai em um deles."""

from typing import Literal

Level = Literal["info", "attention", "suspect", "critical"]
LEVELS: tuple[Level, ...] = ("info", "attention", "suspect", "critical")
LABELS: dict[Level, str] = {
    "info": "Informativo", "attention": "Atenção", "suspect": "Suspeito", "critical": "Crítico",
}  # fmt: skip


def at_least(level: Level, minimum: Level) -> bool:
    return LEVELS.index(level) >= LEVELS.index(minimum)
