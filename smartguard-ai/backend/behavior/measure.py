"""Distâncias em metros aproximados entre pontos da imagem de uma câmera."""

import math
from dataclasses import dataclass
from typing import Any

from backend.detection.catalog import KINDS
from backend.tracking.plane import Plane
from backend.zones.geometry import foot

_UNKNOWN = Plane()


@dataclass(slots=True)
class Spot:
    """Onde alguém estava: os pés e a altura na imagem, entre 0 e 1."""

    at: float
    x: float
    y: float
    height: float

    @classmethod
    def of(cls, at: float, track: dict[str, Any]) -> "Spot":
        """Com as pernas escondidas, ``foot`` diz onde os pés estão. Fora isso, é a base da caixa."""
        x, top, width, height = track["box"]
        whole = max(height, track.get("foot", 0.0) - top, 1e-3)
        return cls(at, *foot((x, top, width, whole)), whole)


@dataclass(frozen=True, slots=True)
class Measure:
    """``aspect`` é a largura da imagem dividida pela altura."""

    aspect: float = 16 / 9
    plane: Plane = _UNKNOWN

    def bodies(self, a: Spot, b: Spot) -> float:
        """Distância na imagem, em alturas do próprio objeto. Não depende de medida nenhuma do chão."""
        height = (a.height + b.height) / 2
        return math.hypot((b.x - a.x) * self.aspect, b.y - a.y) / height

    def meters(self, a: Spot, b: Spot, kind: str = "person") -> float:
        first, second = self._place(a), self._place(b)
        if first is not None and second is not None:
            return math.dist(first, second)
        return self.bodies(a, b) * KINDS[kind].height

    def direction(self, a: Spot, b: Spot) -> float:
        """Para onde foi na imagem, em graus: 0 é a direita e 90 é para baixo."""
        return math.degrees(math.atan2(b.y - a.y, (b.x - a.x) * self.aspect)) % 360

    def to_point(self, spot: Spot, point: tuple[float, float], kind: str = "person") -> float:
        """Distância de alguém a um ponto do chão."""
        return self.meters(spot, Spot(spot.at, point[0], point[1], spot.height), kind)

    def _place(self, spot: Spot) -> tuple[float, float] | None:
        return self.plane.place((spot.x - 0.5) * self.aspect, spot.y)
