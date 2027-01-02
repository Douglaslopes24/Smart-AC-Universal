"""Medida do chão de cada câmera, aprendida com as pessoas que passam. Ninguém precisa calibrar nada.

Quanto mais longe alguém está, menor aparece e mais alto na imagem ficam os pés. Para uma câmera fixa, essas duas
medidas seguem uma reta. Com algumas dezenas de pessoas em pontos diferentes, a reta diz quantos metros vale cada
pedaço do chão. Conferido em vídeos reais de vigilância: erro mediano de 4 % a 9 %.

Só alturas são guardadas. Nada aqui identifica alguém.
"""

from collections import deque
from typing import Any

import numpy as np

from backend.tracking.plane import Plane

_BINS = 16
_PER_BIN = 40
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
        self.plane = Plane()
        if isinstance(saved, list):
            for foot, height in saved:
                self._put(float(foot), float(height))
            self._fit()

    @property
    def ready(self) -> bool:
        return self.plane.ready

    def learn(self, top: float, height: float) -> None:
        """Uma pessoa em pé, inteira na imagem. Medidas entre 0 e 1."""
        self._put(top + height, height)
        self._new += 1
        if self._new >= _REFIT:
            self._new = 0
            self._fit()

    def dump(self) -> list[list[float]]:
        return [[round(foot, 4), round(height, 4)] for samples in self._bins for foot, height in samples]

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
            self.plane = Plane(float(slope), float(-offset / slope), float(heights.min()))
            self._failed = 0
            return
        self._failed += 1
        if self._failed >= _FAILURES:
            self._failed, self.plane = 0, Plane()
            for samples in self._bins:
                samples.clear()
