"""O que um objeto fez enquanto esteve à vista: caminho, direção, velocidade aproximada e tempo parado.

As distâncias vêm da medida do chão que a câmera aprendeu (``Ground``). Enquanto ela não existe, são estimadas pelo
tamanho do próprio objeto, e quem anda em direção à câmera parece mais lento do que é. Servem para separar quem anda
de quem corre e quem passa de quem fica. Não servem como medida exata.
"""

import math
from collections import deque
from dataclasses import dataclass
from statistics import median

from backend.tracking.ground import Ground

# Intervalo entre os pontos guardados do caminho e quantidade máxima deles.
_PATH_SECONDS = 0.5
_PATH_POINTS = 160
# Janela usada para medir a velocidade, e por quanto tempo ela precisa se manter para valer como a máxima.
_SPEED_SECONDS = 1.5
_SUSTAINED_SECONDS = 1.0
# Duas posições muito próximas no tempo dizem mais sobre o tremor da caixa do que sobre a velocidade.
_MIN_APART = 0.35
# Quem não se afasta mais do que isto do lugar, em alturas do próprio objeto, está parado.
_STILL_RADIUS = 0.5
STILL_SECONDS = 3.0
# Deslocamento mínimo, em metros, para falar em direção.
_MOVED = 0.8
# Uma pessoa vista inteira tem pelo menos esta parte da altura comum naquele ponto do chão.
_WHOLE = 0.82
# Com menos do que esta parte da própria altura, algo deixou de aparecer.
_SHORT = 0.8
# Ninguém é tão mais alto do que o comum: acima disto, duas pessoas juntas foram vistas como uma.
_TALLEST = 1.15
# De quantas medidas recentes sai a altura de alguém, e quantas são precisas para confiar nela.
_SIZES = 15
_FEW_SIZES = 5


@dataclass(frozen=True, slots=True)
class Spot:
    at: float
    # Centro da caixa e altura, em alturas da imagem. A largura entra na mesma unidade.
    x: float
    y: float
    height: float
    # Encostado na borda de cima ou de baixo: a altura não é a do objeto inteiro.
    cut: bool


class Trail:
    """``height`` é a altura típica do objeto, em metros. ``aspect`` é a largura da imagem dividida pela altura.

    ``sparse`` avisa que as posições chegam com segundos de intervalo.
    """

    def __init__(
        self, aspect: float, height: float, ground: Ground | None = None, *, sparse: bool = False,
        person: bool = True,
    ) -> None:  # fmt: skip
        self.sparse = sparse
        self.person = person
        # Onde estão os pés, de 0 a 1, quando as pernas estão escondidas. Ver ``stand``.
        self.foot: float | None = None
        self.aspect = aspect
        self.height = height
        self.ground = ground or Ground()
        self.top_speed = 0.0
        self.speed = 0.0
        self.distance = 0.0
        self.still_total = 0.0
        self.path: list[tuple[int, float, float, float, float]] = []
        self._step = _PATH_SECONDS
        self._recent: deque[Spot] = deque()
        self._speeds: deque[tuple[float, float]] = deque()
        self._first: Spot | None = None
        self._origin: Spot | None = None
        self._last: Spot | None = None
        self._anchor: Spot | None = None
        self._farthest = 0.0
        # Altura nas últimas vezes em que foi visto inteiro: em relação à comum no mesmo ponto do chão ou, enquanto
        # não há medida do chão, na própria imagem.
        self._sizes: deque[float] = deque(maxlen=_SIZES)
        self._measured = False

    def add(self, at: float, box: tuple[float, float, float, float]) -> None:
        """``box`` com canto superior esquerdo, largura e altura entre 0 e 1."""
        x, y, width, height = box
        height = max(height, 1e-3)
        self.foot = self.stand(box)
        if self.foot is None:
            self._learn(y, height)
        else:
            height = self.foot - y
        cut = y < 0.01 or y + height > 0.99
        spot = Spot(at, (x + width / 2) * self.aspect, y + height / 2, height, cut)
        if self._first is None or self._last is None or self._anchor is None:
            self._first = self._anchor = self._origin = spot
        else:
            self._wait(self._last, self._anchor, spot)
            self._measure(self._last, spot)
        assert self._origin is not None
        if self._origin.cut and not cut:
            # Entrou pela borda: a medida começa quando aparece inteiro.
            self._origin = spot
        self._farthest = max(self._farthest, math.hypot(*self._between(self._origin, spot)))
        self._last = spot
        self._remember(at, box)

    @property
    def seconds(self) -> float:
        return self._last.at - self._first.at if self._last and self._first else 0.0

    @property
    def still(self) -> float:
        """Há quantos segundos está no mesmo lugar."""
        return self._last.at - self._anchor.at if self._last and self._anchor else 0.0

    @property
    def moved(self) -> float:
        """Maior distância do ponto de partida, em metros aproximados."""
        return self._farthest

    @property
    def heading(self) -> int | None:
        """Para onde foi, vista de cima: 0 é a direita da imagem, 90 é em direção à câmera, 180 é a esquerda."""
        if self._origin is None or self._last is None:
            return None
        side, closer = self._between(self._origin, self._last)
        if math.hypot(side, closer) < _MOVED:
            return None
        return round(math.degrees(math.atan2(closer, side))) % 360

    def stand(self, box: tuple[float, float, float, float]) -> float | None:
        """Onde estão os pés de quem está com as pernas escondidas. Vazio para quem aparece por inteiro.

        Atrás de um carro ou de uma mureta, a caixa termina onde as pernas somem, e a pessoa pareceria estar metros
        mais longe, do outro lado de um muro. A altura dela já é conhecida, e diz onde os pés continuam. Quem se
        abaixa é o contrário: a cabeça desce e os pés ficam no lugar.
        """
        _, top, _, height = box
        last, seen = self._last, top + height
        if not self.person or last is None or top < 0.01 or seen > 0.99 or len(self._sizes) < _FEW_SIZES:
            return None
        plane = self.ground.plane
        size, usual = self._size(top, height), median(self._sizes)
        if size is None or self._measured != plane.ready:
            return None
        if plane.ready:
            usual = min(usual, _TALLEST)
            foot = plane.below(top, usual)
        else:
            foot = top + usual
        if size >= _SHORT * usual or (plane.ready and size >= _WHOLE) or foot is None:
            return None
        before = last.y + last.height / 2
        return foot if abs(foot - before) < abs(seen - before) else None

    def _size(self, top: float, height: float) -> float | None:
        if not self.ground.plane.ready:
            return height
        expected = self.ground.plane.expected(top + height)
        return height / expected if expected else None

    def _learn(self, top: float, height: float) -> None:
        ready, size = self.ground.plane.ready, self._size(top, height)
        if ready != self._measured:
            self._measured = ready
            self._sizes.clear()
        if size is None or top < 0.01 or top + height > 0.99:
            return
        # Abaixado, continua com a altura de antes. Sem a medida do chão, pode só estar indo para longe.
        if not ready or len(self._sizes) < _FEW_SIZES or size >= min(_WHOLE, _SHORT * median(self._sizes)):
            self._sizes.append(size)

    def _wait(self, last: Spot, anchor: Spot, spot: Spot) -> None:
        was_still = self.still
        apart = math.hypot(spot.x - anchor.x, spot.y - anchor.y) / ((anchor.height + spot.height) / 2)
        if apart > _STILL_RADIUS:
            self._anchor = spot
        elif was_still >= STILL_SECONDS:
            self.still_total += spot.at - last.at
        elif spot.at - anchor.at >= STILL_SECONDS:
            self.still_total += spot.at - anchor.at

    def _between(self, a: Spot, b: Spot) -> tuple[float, float]:
        """Deslocamento em metros: para o lado e em direção à câmera."""
        start, end = self._place(a), self._place(b)
        if start is not None and end is not None:
            return end[0] - start[0], start[1] - end[1]
        # Sem a medida do chão, vale a altura típica do objeto. Cortado, ele parece menor do que é.
        height = max(a.height, b.height) if a.cut or b.cut else (a.height + b.height) / 2
        return (b.x - a.x) * self.height / height, (b.y - a.y) * self.height / height

    def _place(self, spot: Spot) -> tuple[float, float] | None:
        foot = self.ground.plane.foot_of(spot.y - spot.height / 2, spot.height)
        return self.ground.plane.place(spot.x - self.aspect / 2, foot)

    def _measure(self, last: Spot, spot: Spot) -> None:
        recent = self._recent
        if not recent:
            recent.append(last)
        recent.append(spot)
        while len(recent) > 2 and spot.at - recent[1].at >= _SPEED_SECONDS:
            recent.popleft()
        # Mediana das velocidades entre pares de posições: uma caixa errada no meio não muda o resultado.
        sides, closers = [], []
        for index, start in enumerate(recent):
            for end in list(recent)[index + 1 :]:
                seconds = end.at - start.at
                if seconds >= _MIN_APART:
                    side, closer = self._between(start, end)
                    sides.append(side / seconds)
                    closers.append(closer / seconds)
        if not sides:
            return
        self.speed = math.hypot(median(sides), median(closers))
        self._speeds.append((spot.at, self.speed))
        while spot.at - self._speeds[0][0] > _SUSTAINED_SECONDS:
            self._speeds.popleft()
        if spot.at - self._speeds[0][0] >= 0.75 * _SUSTAINED_SECONDS and len(self._speeds) >= 3:
            self.top_speed = max(self.top_speed, median(speed for _, speed in self._speeds))
        elif self.sparse and spot.at - last.at >= _SUSTAINED_SECONDS:
            # Entre duas notícias distantes, a média já é uma velocidade que se manteve.
            self.top_speed = max(self.top_speed, self.speed)
        if self.still < STILL_SECONDS:
            self.distance += self.speed * (spot.at - last.at)

    def _remember(self, at: float, box: tuple[float, float, float, float]) -> None:
        assert self._first is not None
        offset = round((at - self._first.at) * 1000)
        point = (offset, *(round(value, 4) for value in box))
        if len(self.path) >= 2 and offset - self.path[-2][0] < self._step * 1000:
            # O último ponto acompanha a posição atual até completar o intervalo.
            self.path[-1] = point
            return
        self.path.append(point)
        if len(self.path) > _PATH_POINTS:
            # Quem fica muito tempo tem o caminho guardado com menos detalhe, e não um caminho cortado.
            self.path = [*self.path[:-1:2], self.path[-1]]
            self._step *= 2
