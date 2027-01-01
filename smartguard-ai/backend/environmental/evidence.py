"""Onde um perigo aparece na imagem de uma câmera, há quanto tempo, e se aquilo já fazia parte da cena.

O modelo de imagem opina sobre cada pedaço da imagem, cerca de uma vez por segundo, e às vezes erra. Aqui as
opiniões viram indício: o que aparece uma vez só some, o que continua ganha peso, e o que está sempre no mesmo lugar
deixa de ser novidade. Sem bibliotecas de cálculo: o serviço que usa isto não vê imagem nenhuma.
"""

import math
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

from backend.environmental.judgement import Demand

# (posição na grade, certeza de 0 a 1, quanto esse pedaço da imagem se mexe)
Opinion = tuple[int, float, float]

# Abaixo disto, um pedaço não conta mais nada e é esquecido.
_TRACE = 0.05
# Para deixar de contar, o indício precisa cair bem abaixo do que foi preciso para começar: uma chama pisca.
_RELEASE = 0.6
# Intervalo mais longo que isto entre duas imagens conta como este tanto: a câmera pode ter ficado sem ser vista.
_LONGEST_STEP = 10.0


@dataclass(frozen=True, slots=True)
class Timing:
    """Os ritmos de um perigo, em segundos."""

    # Tempo para o indício acompanhar o que o modelo diz.
    settle: float
    # Presente por este tempo no mesmo lugar, passa a fazer parte da cena.
    habit: float
    # Tempo sem aparecer para voltar a ser novidade.
    forget: float
    # Ao ligar a câmera, o que já está lá é parte da cena: uma piscina não é um alagamento.
    learn_first: float = 0.0


@dataclass(slots=True)
class Spot:
    """Um pedaço da imagem onde o perigo apareceu."""

    now: float = 0.0
    stir: float = 0.0
    # De 0 a 1. A partir da metade, o que aparece aqui é costume.
    usual: float = 0.0
    # Desde quando o indício passa do mínimo, e desde quando é forte.
    since: float | None = None
    strong: float | None = None


@dataclass(frozen=True, slots=True)
class Region:
    """Pedaços vizinhos que mostram a mesma coisa."""

    # [x, y, largura, altura], de 0 a 1.
    box: list[float]
    # Parte da imagem que ocupa.
    area: float
    peak: float
    stir: float
    # Desde quando é forte em algum pedaço. Se não é em nenhum, desde quando aparece.
    since: float

    def meets(self, demand: Demand, at: float) -> bool:
        return (
            self.peak >= demand.peak and self.stir >= demand.stir and self.area >= demand.area
            and at - self.since >= demand.seconds
        )  # fmt: skip


def _held(since: float | None, value: float, threshold: float, at: float) -> float | None:
    """Desde quando ``value`` está acima do limite."""
    if value >= threshold:
        return at if since is None else since
    return since if value >= _RELEASE * threshold else None


@dataclass(slots=True)
class Field:
    """A imagem de uma câmera, aos olhos de um dos perigos."""

    size: tuple[int, int] = (0, 0)
    spots: dict[int, Spot] = field(default_factory=dict)
    at: float = 0.0
    # Quando a câmera começou a ser observada.
    began: float = 0.0

    def update(
        self, size: tuple[int, int], opinions: Iterable[Opinion], at: float, timing: Timing, demand: Demand
    ) -> None:
        if size != self.size or at < self.at - 1:
            # Outra resolução, ou o relógio voltou: as posições e os tempos guardados não servem mais.
            self.size, self.spots, self.began, self.at = size, {}, at, 0.0
        step = min(max(at - self.at, 0.0), _LONGEST_STEP) if self.at else 1.0
        self.at = at
        gain = 1 - math.exp(-step / timing.settle)
        seen = {index: (score, stir) for index, score, stir in opinions}
        for index in seen.keys() - self.spots.keys():
            self.spots[index] = Spot()
        learning = at - self.began < timing.learn_first
        for index, spot in [*self.spots.items()]:
            score, stir = seen.get(index, (0.0, 0.0))
            spot.now += gain * (score - spot.now)
            spot.stir += gain * (stir - spot.stir)
            spot.since = _held(spot.since, spot.now, demand.floor, at)
            spot.strong = _held(spot.strong, spot.now, demand.peak, at)
            if spot.since is not None:
                # Chega à metade, que é o costume, no tempo pedido.
                spot.usual = 1.0 if learning else min(1.0, spot.usual + step / (2 * timing.habit))
            else:
                spot.usual = max(0.0, spot.usual - step / (2 * timing.forget))
                if spot.now < _TRACE and not spot.usual:
                    del self.spots[index]

    def regions(self) -> list[Region]:
        """O que está presente e é novidade, do maior indício para o menor."""
        present = {index for index, spot in self.spots.items() if spot.since is not None}
        usual = {index for index, spot in self.spots.items() if spot.usual >= 0.5}
        # A borda do que é costume também é: a chama de uma lareira não fica sempre do mesmo tamanho.
        left = {index for index in present - usual if not usual or usual.isdisjoint(self._around(index))}
        found = []
        while left:
            group = [left.pop()]
            for index in group:
                near = left.intersection(self._around(index))
                left -= near
                group += near
            found.append(self._region(group))
        return sorted(found, key=lambda region: -region.peak)

    def accustomed(self) -> bool:
        """Continua aparecendo com força, mas em um lugar que já é costume."""
        return any(spot.strong is not None and spot.usual >= 0.5 for spot in self.spots.values())

    def _around(self, index: int) -> Iterator[int]:
        width, height = self.size
        x, y = index % width, index // width
        for row in range(max(0, y - 1), min(height, y + 2)):
            for column in range(max(0, x - 1), min(width, x + 2)):
                yield row * width + column

    def _region(self, group: list[int]) -> Region:
        width, height = self.size
        columns, rows = [i % width for i in group], [i // width for i in group]
        spots = [self.spots[i] for i in group]
        weight = sum(spot.now for spot in spots)
        box = [
            min(columns) / width, min(rows) / height,
            (max(columns) + 1 - min(columns)) / width, (max(rows) + 1 - min(rows)) / height,
        ]  # fmt: skip
        return Region(
            box=[round(value, 4) for value in box],
            area=len(group) / (width * height),
            peak=max(spot.now for spot in spots),
            stir=sum(spot.stir * spot.now for spot in spots) / weight if weight else 0.0,
            since=min(
                [spot.strong for spot in spots if spot.strong is not None]
                or [spot.since for spot in spots if spot.since is not None]
            ),
        )


_COLUMNS = ("à esquerda", "", "à direita")
_ROWS = ("no alto", "", "embaixo")


def where(box: list[float]) -> str:
    """Em que canto da imagem está, para quem lê a mensagem sem ver a foto."""
    x, y, width, height = box
    if width > 0.6 and height > 0.6:
        return "em quase toda a imagem"
    column = _COLUMNS[min(2, int((x + width / 2) * 3))]
    row = _ROWS[min(2, int((y + height / 2) * 3))]
    return " e ".join(part for part in (row, column) if part) or "no centro"


def joined(regions: list[Region]) -> Region | None:
    """Várias regiões do mesmo perigo são um acontecimento só."""
    if len(regions) < 2:
        return regions[0] if regions else None
    left = min(region.box[0] for region in regions)
    top = min(region.box[1] for region in regions)
    right = max(region.box[0] + region.box[2] for region in regions)
    bottom = max(region.box[1] + region.box[3] for region in regions)
    area = sum(region.area for region in regions)
    return Region(
        box=[round(value, 4) for value in (left, top, right - left, bottom - top)],
        area=area,
        peak=max(region.peak for region in regions),
        stir=sum(region.stir * region.area for region in regions) / area,
        since=min(region.since for region in regions),
    )
