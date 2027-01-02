"""O que um módulo conclui sobre uma região da imagem."""

from dataclasses import dataclass, field
from typing import Any

from backend.risk_engine.levels import Level


@dataclass(frozen=True, slots=True)
class Verdict:
    level: Level
    # Números e avisos a mais, que o texto do acontecimento usa.
    details: dict[str, Any] = field(default_factory=dict)
