"""Medida do chão de cada câmera, aprendida com as pessoas que passam. Ninguém precisa calibrar nada.

Quanto mais longe alguém está, menor aparece e mais alto na imagem ficam os pés. Para uma câmera fixa, essas duas
medidas seguem uma reta. Com algumas dezenas de pessoas em pontos diferentes, a reta diz quantos metros vale cada
pedaço do chão. Conferido em vídeos reais de vigilância: erro mediano de 4 % a 9 %.

Só alturas são guardadas. Nada aqui identifica alguém.
"""

from collections import deque
from typing import Any

import numpy as np

# Altura média de quem passa, em metros.
PERSON = 1.7
_BINS = 16
_PER_BIN = 40
# Alcance da lente, em alturas da imagem. As lentes comuns de segurança (2,8 a 4 mm) ficam entre 0,8 e 1,3. Com uma
# lente mais fechada, quem anda em direção à câmera parece um pouco mais lento do que é.
_LENS = 1.0
_MIN_PER_BIN = 6
_MIN_BINS = 3
_MIN_SPAN = 0.15
# A reta é refeita a cada tantas medidas novas.
_REFIT = 15
_MAX_ERROR = 0.15
# Câmera virada para outro lado: a reta deixa de servir, e o aprendizado recomeça depois destas tentativas.
_FAILURES = 6


class Ground:
    def __init__(self, saved: Any = None) -> None:
        self._bins: list[deque[tuple[float, float]]] = [deque(maxlen=_PER_BIN) for _ in range(_BINS)]
        self._new = self._failed = 0
        # Altura de uma pessoa = ``slope`` vezes a distância dos pés até o horizonte, em alturas da imagem.
        self.slope = self.horizon = 0.0
        self._smallest = 1.0
        if isinstance(saved, list):
            for foot, height in saved:
                self._put(float(foot), float(height))
            self._fit()

    @property
    def ready(self) -> bool:
        return self.slope > 0

    def learn(self, top: float, height: float) -> None:
        """Uma pessoa em pé, inteira na imagem. Medidas entre 0 e 1."""
        self._put(top + height, height)
        self._new += 1
        if self._new >= _REFIT:
            self._new = 0
            self._fit()

    def dump(self) -> list[list[float]]:
        return [[round(foot, 4), round(height, 4)] for samples in self._bins for foot, height in samples]

    def expected(self, foot: float) -> float | None:
        """Altura que uma pessoa teria com os pés neste ponto. Vazio perto do horizonte, onde não há medida."""
        height = self.slope * (foot - self.horizon)
        return height if self.ready and height > 0.5 * self._smallest else None

    def foot_of(self, top: float, height: float) -> float:
        """Onde estão os pés. Cortados pela borda de baixo, são calculados pela posição da cabeça."""
        foot = top + height
        if foot < 0.99 or not self.ready or self.slope > 0.85:
            return foot
        return max(foot, (top - self.slope * self.horizon) / (1 - self.slope))

    def place(self, center: float, foot: float) -> tuple[float, float] | None:
        """Posição no chão, vista de cima: metros para o lado e de distância. ``center`` em alturas da imagem."""
        height = self.expected(foot)
        if height is None:
            return None
        return center * PERSON / height, _LENS * PERSON / height

    def _put(self, foot: float, height: float) -> None:
        if 0 < height < 1 and 0 < foot <= 1:
            self._bins[min(int(foot * _BINS), _BINS - 1)].append((foot, height))

    def _fit(self) -> None:
        rows = []
        for samples in self._bins:
            if len(samples) >= _MIN_PER_BIN:
                table = np.array(samples)
                # Um pouco acima do meio: quem está parcialmente encoberto só puxa a medida para baixo.
                rows.append((table[:, 0].mean(), np.quantile(table[:, 1], 0.6), len(samples)))
        if len(rows) < _MIN_BINS or rows[-1][0] - rows[0][0] < _MIN_SPAN:
            return
        feet, heights, weights = np.array(rows).T
        # Erro relativo: quem está longe pesa tanto quanto quem está perto.
        weights = np.sqrt(weights) / heights
        table = np.stack([feet, np.ones_like(feet)], axis=1)
        (slope, offset), *_ = np.linalg.lstsq(table * weights[:, None], heights * weights, rcond=None)
        found = slope * feet + offset
        error = float(np.median(np.abs(found / heights - 1)))
        if slope > 0.05 and found.min() > 0 and error <= _MAX_ERROR:
            self.slope, self.horizon = float(slope), float(-offset / slope)
            self._smallest, self._failed = float(heights.min()), 0
            return
        self._failed += 1
        if self._failed >= _FAILURES:
            self._failed, self.slope = 0, 0.0
            for samples in self._bins:
                samples.clear()
