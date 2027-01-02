"""Observa o ambiente em uma câmera: escolhe as imagens, passa pelo modelo e conta o que ele viu em cada pedaço.

Não decide nada. O que é alerta e o que é costume fica com o serviço ``engine``.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import cv2
import numpy as np

from backend.detection.frames import Frame
from backend.detection.pool import AnalysisPool
from backend.detection.yolo import Shape
from backend.environmental.catalog import HAZARDS, Hazard
from backend.zones.ignored import Ignored

# Segundos entre duas imagens avaliadas: quando há suspeita, e quando não há nada.
_ALERT_SECONDS = 1.0
_CALM_SECONDS = 3.0
# As imagens não chegam no instante exato: por pouco, não vale esperar a seguinte.
_TOLERANCE = 0.1
# Depois de ver alguma coisa, continua atento por este tempo. É também quanto demora para contar que ela sumiu.
_ATTENTIVE_SECONDS = 20.0
# Sem nada para contar, ainda assim diz que está olhando.
_SIGN_SECONDS = 10.0
# Certeza a partir da qual vale contar. Quem decide exige bem mais.
_WORTH = 0.15
# Tempo para a medida de movimento de cada pedaço acompanhar a imagem.
_STIR_SECONDS = 1.5

Examine = Callable[[np.ndarray], np.ndarray]


@dataclass(frozen=True, slots=True)
class Sighting:
    """Uma imagem avaliada. ``seen`` traz, por perigo, [posição na grade, certeza em %, movimento]."""

    camera_id: UUID
    at: float
    # Colunas e linhas da grade.
    size: tuple[int, int]
    seen: dict[Hazard, list[list[float]]]

    def message(self) -> dict[str, Any]:
        return {"camera": self.camera_id, "at": round(self.at * 1000), "size": self.size, **self.seen}


class Lookout:
    def __init__(
        self,
        camera_id: UUID,
        shape: Shape,
        pool: AnalysisPool,
        examine: Examine,
        deliver: Callable[[Sighting], None],
    ) -> None:
        """``deliver`` é chamado a partir de outra linha de execução."""
        self.camera_id = camera_id
        self.shape = shape
        self.pool = pool
        self.examine = examine
        self.deliver = deliver
        # Podem ser trocados a qualquer momento.
        self.hazards: frozenset[Hazard] = frozenset()
        self.ignored = Ignored()
        # A maior certeza de cada perigo na última imagem, para o painel.
        self.peaks: dict[Hazard, float] = {}
        self.broken = False
        self._key = (camera_id, "environment")
        self._looked_at = self._saw_at = self._told_at = 0.0
        self._stir: np.ndarray | None = None
        self._stirred_at = 0.0

    def receive(self, frame: Frame, change: np.ndarray | None) -> None:
        """Na linha de execução que lê o vídeo. ``change`` é quanto cada ponto da imagem mudou em um segundo."""
        if not self.hazards:
            return
        if frame.at < self._looked_at:
            self._looked_at = self._saw_at = self._told_at = 0.0  # o relógio foi acertado para trás
        self._feel(change, frame.at)
        attentive = frame.at - self._saw_at < _ATTENTIVE_SECONDS
        if frame.at - self._looked_at < (_ALERT_SECONDS if attentive else _CALM_SECONDS) - _TOLERANCE:
            return
        self._looked_at = frame.at
        stir = self._stir
        self.pool.submit(self._key, lambda: self._look(frame, stir))

    def _feel(self, change: np.ndarray | None, at: float) -> None:
        if change is None:
            return
        # A mediana é o chuvisco da câmera, igual na imagem toda.
        now = np.maximum(change - np.median(change), 0)
        if self._stir is None or self._stir.shape != now.shape:
            self._stir = now
        else:
            gain = 1 - np.exp(-min(max(at - self._stirred_at, 0.0), 5.0) / _STIR_SECONDS)
            self._stir = self._stir + np.float32(gain) * (now - self._stir)
        self._stirred_at = at

    def _look(self, frame: Frame, stir: np.ndarray | None) -> None:
        """Em uma das linhas de análise, nunca duas ao mesmo tempo para a mesma câmera."""
        try:
            image = cv2.cvtColor(frame.planes(self.shape), cv2.COLOR_YUV2RGB_I420)
            sighting = self.read(self.examine(image), stir, frame.at)
        except Exception:
            self.broken = True
            raise
        self.broken = False
        if sighting.seen:
            self._saw_at = frame.at
        if frame.at - self._saw_at < _ATTENTIVE_SECONDS or frame.at - self._told_at >= _SIGN_SECONDS:
            self._told_at = frame.at
            self.deliver(sighting)

    def read(self, scores: np.ndarray, stir: np.ndarray | None, at: float) -> Sighting:
        """Transforma a resposta do modelo no que é contado a quem decide."""
        rows, columns = scores.shape[1:]
        moves = np.zeros((rows, columns), np.float32)
        if stir is not None:
            moves = cv2.resize(stir, (columns, rows), interpolation=cv2.INTER_AREA)
        seen: dict[Hazard, list[list[float]]] = {}
        peaks: dict[Hazard, float] = {}
        for number, hazard in enumerate(HAZARDS):
            if hazard not in self.hazards:
                continue
            found, peak = [], 0.0
            for row, column in np.argwhere(scores[number] >= _WORTH):
                place = ((column + 0.5) / columns, (row + 0.5) / rows)
                if self.ignored.covers(hazard, place, at):
                    continue
                score = float(scores[number, row, column])
                peak = max(peak, score)
                found.append([int(row * columns + column), round(score * 100), round(float(moves[row, column]), 1)])
            if found:
                seen[hazard] = found
            peaks[hazard] = round(peak or min(float(scores[number].max()), _WORTH), 3)
        self.peaks = peaks
        return Sighting(self.camera_id, at, (columns, rows), seen)

    def forget(self) -> None:
        """O vídeo caiu: o que foi visto antes não serve de comparação."""
        self._stir = None
        self._looked_at = self._saw_at = self._told_at = 0.0
        self.peaks = {}
