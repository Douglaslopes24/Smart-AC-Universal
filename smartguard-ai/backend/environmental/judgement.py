"""O que cada sensibilidade exige antes de um indício virar alerta."""

from dataclasses import dataclass, replace
from typing import Literal

Sensitivity = Literal["low", "normal", "high"]


@dataclass(frozen=True, slots=True)
class Demand:
    # Indício a partir do qual um pedaço da imagem conta, e o que pelo menos um deles precisa alcançar.
    floor: float
    peak: float
    # Por quanto tempo esse pedaço precisa continuar forte.
    seconds: float
    # Quanto precisa se mexer, em tons de cinza entre uma imagem e a seguinte, durante esse tempo todo.
    stir: float = 0.0
    # Parte da imagem que precisa ocupar.
    area: float = 0.0

    def to_continue(self) -> "Demand":
        """Começar exige mais do que continuar: sem isto, um fogo que oscila viraria vários acontecimentos."""
        return replace(self, peak=self.floor, seconds=0.0, stir=0.4 * self.stir, area=0.5 * self.area)
