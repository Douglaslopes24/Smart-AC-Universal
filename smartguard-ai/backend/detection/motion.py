"""Percebe movimento na imagem. É o que decide quando vale a pena chamar a IA."""

import math
from collections import deque
from typing import Literal

import cv2
import numpy as np

# "usual" é o que se mexe sempre no mesmo lugar: o relógio da própria câmera, uma folha ao vento, uma luz piscando.
Motion = Literal["none", "usual", "new"]

_WIDTH = 160
# A imagem é comparada com a de um segundo atrás: quem anda devagar já saiu do lugar, e a luz do dia não mudou.
_BEFORE_SECONDS = 1.0
# Baixo de propósito: à noite, alguém de roupa escura muda pouco a imagem.
_MIN_DIFFERENCE = 10
# Parte da imagem que precisa mudar em um só lugar.
_MIN_AREA = 0.0011
# Tempo para um movimento que se repete no mesmo lugar virar costume.
_HABIT_SECONDS = 60
_HABIT = 0.35


class MotionDetector:
    def __init__(self) -> None:
        self._before: deque[tuple[float, np.ndarray]] = deque()
        self._habit: np.ndarray | None = None
        self._noise = 2.0
        # Quanto cada ponto da última imagem mudou em um segundo, em tons de cinza.
        self.change: np.ndarray | None = None

    def look(self, luma: np.ndarray, at: float) -> Motion:
        """``luma`` é a imagem em tons de cinza. A primeira imagem conta como movimento novo."""
        height = max(24, round(luma.shape[0] * _WIDTH / luma.shape[1]))
        small = cv2.GaussianBlur(cv2.resize(luma, (_WIDTH, height), interpolation=cv2.INTER_AREA), (5, 5), 0)
        current = small.astype(np.float32)
        if self._before and (self._before[-1][1].shape != current.shape or at < self._before[-1][0]):
            self._before.clear()
            self._habit = self.change = None
        seconds = at - self._before[-1][0] if self._before else 0.0
        self._before.append((at, current))
        while len(self._before) > 2 and at - self._before[1][0] >= _BEFORE_SECONDS:
            self._before.popleft()
        if len(self._before) == 1:
            return "new"

        reference = self._before[0][1]
        # Uma nuvem ou o ajuste de brilho da câmera muda a imagem toda por igual: não é movimento.
        shift = float(np.median(current - reference))
        difference = self.change = np.abs(current - reference - shift)
        # À noite a imagem tem mais chuvisco, e o limite sobe junto com ele.
        self._noise += min(seconds, 1.0) * 0.3 * (float(np.median(difference)) - self._noise)
        changed = cv2.dilate(
            (difference > max(_MIN_DIFFERENCE, 5 * self._noise)).astype(np.uint8), np.ones((3, 3), np.uint8)
        )
        if self._habit is None:
            self._habit = np.zeros_like(current)
        usual = (self._habit > _HABIT).astype(np.uint8)
        self._habit += (1 - math.exp(-min(seconds, 5.0) / _HABIT_SECONDS)) * (changed - self._habit)
        if self._large(changed & (1 - usual)):
            return "new"
        return "usual" if self._large(changed) else "none"

    @staticmethod
    def _large(mask: np.ndarray) -> bool:
        """Há uma área contínua grande o bastante para ser alguém."""
        count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        return count > 1 and int(stats[1:, cv2.CC_STAT_AREA].max()) >= _MIN_AREA * mask.size + 8
