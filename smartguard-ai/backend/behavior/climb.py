"""Quem sobe ou desce sem sair do lugar, como ao passar por cima de um muro. Experimental.

A câmera já sabe que altura uma pessoa tem na imagem em cada ponto do chão (``Plane``). Quem anda para longe sobe na
imagem e diminui. Quem escala sobe na imagem e continua do mesmo tamanho: a diferença diz a quantos metros do chão
está. Conferido com vídeo real só para alarmes falsos. Falta vídeo real de escaladas para medir quantas são vistas.
"""

from dataclasses import dataclass
from typing import Literal

from backend.behavior.measure import Measure, Spot
from backend.tracking.plane import PERSON

# Com os pés a menos do que isto do chão, em metros, está no chão.
_GROUND_METERS = 0.4
# Quanto tempo no alto, e no chão depois de descer, para não ser um engano da caixa.
_UP_SECONDS = 0.8
_LANDED_SECONDS = 0.6
# Entre o chão e o alto passa pouco tempo. Mais do que isto, a pessoa andou, e a comparação não vale.
_WAY_SECONDS = 3.0
# Duas medidas mais separadas do que isto não são o mesmo trecho.
_BREAK_SECONDS = 1.0
# Altura de alguém em relação à comum: de uma criança a uma pessoa alta.
_SIZES = (0.7, 1.2)
_LEARNING = 0.15


@dataclass(slots=True)
class Level:
    """Um trecho seguido no chão ou no alto: o primeiro, o último e o mais alto lugar dele, em metros do chão."""

    first: float
    spot: Spot
    above: float
    top: Spot
    # No alto: se chegou ali subindo. Vazio enquanto não há tempo para dizer.
    climbed: bool | None = None

    @property
    def seconds(self) -> float:
        return self.spot.at - self.first


@dataclass(slots=True)
class Climb:
    # Altura da pessoa em relação à comum, medida enquanto está no chão. Vazia até a primeira vez no chão.
    size: float | None = None
    low: Level | None = None
    high: Level | None = None
    # Última subida ou descida percebida: desde quando, em que sentido e de quantos metros.
    at: float | None = None
    since: float = 0.0
    way: Literal["up", "down", "over"] = "up"
    meters: float = 0.0

    def step(self, spot: Spot, measure: Measure) -> None:
        above = measure.above(spot, self.size or 1.0)
        if above is None:
            return
        expected = measure.plane.expected(spot.y)
        actual = spot.height / expected if expected else None
        if self.size is None and actual is not None and _SIZES[0] <= actual <= _SIZES[1]:
            self.size, above = actual, 0.0
        if above <= _GROUND_METERS:
            self._learn(actual)
            # Muito abaixo do chão, é a altura da pessoa que ainda não está certa, ou ela está encoberta.
            if above >= -_GROUND_METERS:
                self.low = _next(self.low, spot, above)
                self._land(measure)
        elif above >= measure.reliable_height:
            self.high = _next(self.high, spot, above)
            if self.high.climbed is False:
                # As pernas apareceram, e a altura conhecida era a de quem estava encoberto.
                self._learn(actual)
            self._rise(measure)

    def _learn(self, actual: float | None) -> None:
        if self.size is not None and actual is not None:
            self.size += _LEARNING * (min(max(actual, _SIZES[0]), _SIZES[1]) - self.size)

    def _rise(self, measure: Measure) -> None:
        low, high = self.low, self.high
        assert high is not None
        if high.climbed is None and high.seconds >= _UP_SECONDS:
            quick = low is not None and 0 <= high.first - low.spot.at <= _WAY_SECONDS
            high.climbed = quick and self._straight(low, high.spot, high.above, measure)  # type: ignore[arg-type]
        if high.climbed and low is not None:
            self.way, self.at, self.since = "up", high.spot.at, low.spot.at
            self.meters = self._feet(low.spot, high.top) + low.above

    def _land(self, measure: Measure) -> None:
        low, high = self.low, self.high
        assert low is not None
        if high is None or low.first < high.spot.at or low.seconds < _LANDED_SECONDS:
            return
        self.high = None
        quick = low.first - high.spot.at <= _WAY_SECONDS
        if quick and high.seconds >= _UP_SECONDS and self._straight(low, high.spot, high.above, measure):
            self.since = self.since if high.climbed else high.first
            self.way, self.at = "over" if high.climbed else "down", low.spot.at
            self.meters = max(self._feet(low.spot, high.top) + low.above, self.meters if high.climbed else 0.0)

    def _feet(self, low: Spot, high: Spot) -> float:
        return (low.y - high.y) * self._scale(low, high)

    def _scale(self, low: Spot, high: Spot) -> float:
        """Metros por altura da imagem. Quem sobe chega mais perto da câmera e cresce: vale o meio do caminho."""
        return PERSON * (self.size or 1.0) * 2 / (low.height + high.height)

    def _straight(self, ground: Level, high: Spot, above: float, measure: Measure) -> bool:
        """Entre o chão e o alto, o corpo inteiro subiu quase reto. Em uma escada, a pessoa também anda para o lado.

        Com os braços para cima só a caixa cresce, e duas pessoas vistas como uma só mudam a cabeça ou os pés.
        """
        low = ground.spot
        scale, feet = self._scale(low, high), self._feet(low, high)
        head = (low.y - low.height - high.y + high.height) * scale
        side = abs(high.x - low.x) * measure.aspect * scale
        return feet >= 0.5 * above and head >= 0.5 * feet and side <= max(0.8, 0.6 * feet)


def _next(level: Level | None, spot: Spot, above: float) -> Level:
    if level is None or spot.at - level.spot.at > _BREAK_SECONDS:
        return Level(spot.at, spot, above, spot)
    level.spot, level.above = spot, above
    if spot.y < level.top.y:
        level.top = spot
    return level
