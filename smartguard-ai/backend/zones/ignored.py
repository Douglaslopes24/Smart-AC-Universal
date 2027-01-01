"""Zonas ignoradas: o que acontece nelas não é acompanhado, contado nem guardado.

Vale na análise das imagens, antes do rastreamento. Quem sai de uma delas é visto como alguém que acabou de chegar.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from backend.zones.geometry import Point, inside
from backend.zones.schedule import Schedule, covered


@dataclass(frozen=True, slots=True)
class Area:
    points: tuple[Point, ...]
    # Tipos de objeto, como em ``backend.detection.catalog.KINDS``.
    kinds: frozenset[str]
    schedules: tuple[Schedule, ...] = ()


def _utc(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, tz=UTC)


class Ignored:
    """As zonas ignoradas de uma câmera. ``clock`` converte segundos no relógio do local."""

    def __init__(self, areas: tuple[Area, ...] = (), clock: Callable[[float], datetime] = _utc) -> None:
        self.areas = areas
        self._clock = clock
        self._minute = -1
        self._active: tuple[Area, ...] = ()

    def covers(self, kind: str, place: Point, at: float) -> bool:
        if not self.areas:
            return False
        minute = int(at // 60)
        if minute != self._minute:
            moment = self._clock(at)
            self._active = tuple(area for area in self.areas if covered(area.schedules, moment))
            self._minute = minute
        return any(kind in area.kinds and inside(place, area.points) for area in self._active)
