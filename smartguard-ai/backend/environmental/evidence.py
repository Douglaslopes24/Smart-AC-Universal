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

_NOTHING = (0.0, 0.0)
# Mexer muito não conta mais do que isto, em vezes o que foi pedido: quem passa na frente agita a imagem bem mais do
# que uma chama, e não pode valer como uma chama que dura.
_ENOUGH = 2.0
# Abaixo disto, um pedaço não conta mais nada e é esquecido.
_TRACE = 0.05
# Para deixar de contar, o indício precisa cair bem abaixo do que foi preciso para começar: uma chama pisca.
_RELEASE = 0.6
# Intervalo mais longo que isto entre duas imagens conta como este tanto: a câmera pode ter ficado sem ser vista.
_LONGEST_STEP = 10.0
# Quantos pedaços o centro de uma mancha pode balançar sem deixar de ser a mesma, no mesmo lugar.
_SWAY = 1.5
# Uma chama não fica parada. O que já foi visto parado, como um colete amarelo no chão, só conta depois de se mexer
# por tanto tempo quanto ficou assim, até este limite: quem passa na frente dele mexe a imagem por bem menos tempo.
# Parado é se mexer menos do que esta parte do que foi pedido.
_STILL, _MOST_STILL = 0.35, 120.0
# Cada segundo sem aparecer desconta este tanto do tempo parado: o que estava ali pode ter sido levado embora.
_MOVED_AWAY = 0.1
# Um pedaço ainda mostra o perigo enquanto o que aparece nele for ao menos esta parte do que aparece em volta.
_REMAINS = 0.7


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
    """Um pedaço da imagem onde o perigo apareceu, ou que fica ao lado de onde ele apareceu."""

    # O indício daqui e dos vizinhos, e só o daqui.
    now: float = 0.0
    own: float = 0.0
    stir: float = 0.0
    # De 0 a 1. A partir da metade, o que aparece aqui é costume.
    usual: float = 0.0
    # Desde quando o indício passa do mínimo, desde quando é forte, e desde quando se mexe o bastante.
    since: float | None = None
    strong: float | None = None
    moving: float | None = None
    # Por quanto tempo foi visto parado, descontado o que se mexeu depois.
    still: float = 0.0
    # Onde era o centro da mancha quando este pedaço ficou forte, em pedaços.
    centre: tuple[float, float] = (0.0, 0.0)

    def stayed(self, centre: tuple[float, float]) -> bool:
        """O perigo continua aqui, ou balançou em volta sem ir embora."""
        return self.own >= _REMAINS * self.now or math.dist(self.centre, centre) <= _SWAY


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
    # Desde quando se mexe o bastante.
    moving: float | None = None

    def meets(self, demand: Demand, at: float) -> bool:
        return (
            self.peak >= demand.peak and self.stir >= demand.stir and self.area >= demand.area
            and at - self.since >= demand.seconds and self._moved(demand, at)
        )  # fmt: skip

    def _moved(self, demand: Demand, at: float) -> bool:
        """Uma chama se mexe o tempo todo. Alguém que passa na frente de um cone laranja, só por um instante."""
        if not demand.stir or not demand.seconds:
            return True
        return self.moving is not None and at - self.moving >= demand.seconds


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
    ) -> list[Region]:
        """Junta uma opinião nova. Devolve o que está presente e é novidade, do maior indício para o menor."""
        if size != self.size or at < self.at - 1:
            # Outra resolução, ou o relógio voltou: as posições e os tempos guardados não servem mais.
            self.size, self.spots, self.began, self.at = size, {}, at, 0.0
        step = min(max(at - self.at, 0.0), _LONGEST_STEP) if self.at else 1.0
        self.at = at
        gain = 1 - math.exp(-step / timing.settle)
        here = {index: (score, stir) for index, score, stir in opinions}
        seen = self._spread(here)
        for index in seen.keys() - self.spots.keys():
            self.spots[index] = Spot()
        learning = at - self.began < timing.learn_first
        for index, spot in [*self.spots.items()]:
            score, stir = seen.get(index, _NOTHING)
            spot.now += gain * (score - spot.now)
            spot.own += gain * (here.get(index, _NOTHING)[0] - spot.own)
            spot.stir += gain * (min(stir, _ENOUGH * demand.stir or stir) - spot.stir)
            spot.since = _held(spot.since, spot.now, demand.floor, at)
            spot.strong = _held(spot.strong, spot.now, demand.peak, at)
            spot.moving = _held(spot.moving, spot.stir, demand.stir, at)
            if spot.since is not None:
                # Chega à metade, que é o costume, no tempo pedido.
                spot.usual = 1.0 if learning else min(1.0, spot.usual + step / (2 * timing.habit))
                if spot.stir < _STILL * demand.stir:
                    spot.still = min(_MOST_STILL, spot.still + step)
                elif spot.moving is not None:
                    spot.still = max(0.0, spot.still - step)
            else:
                spot.usual = max(0.0, spot.usual - step / (2 * timing.forget))
                spot.still = max(0.0, spot.still - step * _MOVED_AWAY)
                if spot.now < _TRACE and not spot.usual:
                    del self.spots[index]
        return sorted((self._region(group) for group in self._groups()), key=lambda region: -region.peak)

    def _spread(self, here: dict[int, tuple[float, float]]) -> dict[int, tuple[float, float]]:
        """Cada pedaço escuta também os vizinhos: uma chama balança, e o modelo a vê ora em um, ora no do lado."""
        seen: dict[int, tuple[float, float]] = {}
        for index, (score, stir) in here.items():
            for near in self._around(index):
                known = seen.get(near, _NOTHING)
                seen[near] = (max(known[0], score), max(known[1], stir))
        return seen

    def _groups(self) -> Iterator[list[int]]:
        """Os pedaços presentes que são novidade, separados em manchas."""
        present = {index for index, spot in self.spots.items() if spot.since is not None}
        usual = {index for index, spot in self.spots.items() if spot.usual >= 0.5}
        # A borda do que é costume também é: a chama de uma lareira não fica sempre do mesmo tamanho.
        left = {index for index in present - usual if not usual or usual.isdisjoint(self._around(index))}
        while left:
            group = [left.pop()]
            for index in group:
                near = left.intersection(self._around(index))
                left -= near
                group += near
            yield group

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
        spots = [self.spots[i] for i in group]
        # O contorno é de onde aparece mesmo, sem a margem dos vizinhos.
        clear = [i for i, spot in zip(group, spots, strict=True) if spot.own >= spot.now / 2] or group
        columns, rows = [i % width for i in clear], [i // width for i in clear]
        weight = sum(spot.now for spot in spots)
        centre = (sum(columns) / len(clear), sum(rows) / len(clear))
        strong = [spot for spot in spots if spot.strong is not None]
        alive = [spot.moving for spot in strong or spots if spot.moving is not None and not spot.still]
        for spot in strong:
            if spot.strong == self.at:
                spot.centre = centre
        if strong:
            # O tempo só conta onde o perigo ficou. Um farol que cruza a imagem não fica em lugar nenhum.
            since = min((spot.strong for spot in strong if spot.stayed(centre)), default=self.at)
        else:
            since = min(spot.since for spot in spots)
        box = [
            min(columns) / width, min(rows) / height,
            (max(columns) + 1 - min(columns)) / width, (max(rows) + 1 - min(rows)) / height,
        ]  # fmt: skip
        return Region(
            box=[round(value, 4) for value in box],
            area=len(clear) / (width * height),
            peak=max(spot.now for spot in spots),
            stir=sum(spot.stir * spot.now for spot in spots) / weight if weight else 0.0,
            since=since,
            moving=min(alive, default=None),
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
        moving=min((region.moving for region in regions if region.moving is not None), default=None),
    )
