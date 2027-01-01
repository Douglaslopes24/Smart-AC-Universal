"""Da imagem da câmera às detecções, com modelos da família YOLO."""

from collections.abc import Iterable
from dataclasses import dataclass, field

import cv2
import numpy as np

from backend.detection.catalog import KINDS
from backend.detection.models import Model
from backend.detection.runtime import Runtime

# Cinza usado no treino do YOLO para completar a imagem.
_PAD = 114
# Abaixo disto nem o rastreador aproveita.
FLOOR = 0.1
_MAX_CANDIDATES = 300


@dataclass(frozen=True, slots=True)
class Detection:
    kind: str
    score: float
    # Canto superior esquerdo, largura e altura, em pixels da imagem analisada.
    box: tuple[float, float, float, float]
    # Cores da roupa, quando a pessoa aparece inteira e sem ninguém na frente. Ver ``backend.tracking.look``.
    look: np.ndarray | None = field(default=None, compare=False)


@dataclass(frozen=True, slots=True)
class Shape:
    """Tamanho em que a câmera é analisada. ``height`` e ``width`` do modelo são múltiplos do passo dele."""

    width: int
    height: int
    input_width: int
    input_height: int


def analysis_shape(aspect: float, longest: int, stride: int = 32) -> Shape:
    """Mantém a proporção da câmera e completa só o necessário, em vez de usar sempre um quadrado."""
    aspect = min(max(aspect, 0.25), 4.0)
    width, height = (longest, longest / aspect) if aspect >= 1 else (longest * aspect, longest)
    # Números pares: o vídeo guarda a cor com metade da resolução.
    width, height = max(32, 2 * round(width / 2)), max(32, 2 * round(height / 2))
    up = lambda value: -(-value // stride) * stride  # noqa: E731
    return Shape(width, height, up(width), up(height))


def iou_matrix(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Sobreposição entre todas as caixas de ``a`` e de ``b``, dadas como x1, y1, x2, y2."""
    left_top = np.maximum(a[:, None, :2], b[None, :, :2])
    right_bottom = np.minimum(a[:, None, 2:], b[None, :, 2:])
    inter = np.prod(np.clip(right_bottom - left_top, 0, None), axis=2)
    area = lambda boxes: np.prod(np.clip(boxes[:, 2:] - boxes[:, :2], 0, None), axis=1)  # noqa: E731
    return inter / np.maximum(area(a)[:, None] + area(b)[None, :] - inter, 1e-9)


def suppress(boxes: np.ndarray, scores: np.ndarray, limit: float) -> list[int]:
    """Remove as repetições: fica a caixa com mais certeza entre as que cobrem o mesmo objeto."""
    order = np.argsort(-scores)
    overlaps = iou_matrix(boxes[order], boxes[order])
    keep: list[int] = []
    alive = np.ones(len(order), bool)
    for position in range(len(order)):
        if alive[position]:
            keep.append(int(order[position]))
            alive &= overlaps[position] <= limit
    return keep


class YoloDetector:
    def __init__(self, model: Model, runtime: Runtime, overlap: float = 0.6) -> None:
        self.model = model
        self.runtime = runtime
        self.overlap = overlap
        self._known = model.known

    def shape(self, aspect: float, longest: int) -> Shape:
        return analysis_shape(aspect, longest, self.model.card.stride)

    def detect(
        self, image: np.ndarray, shape: Shape, wanted: Iterable[str], floor: float = FLOOR
    ) -> list[Detection]:
        """``image`` em RGB, já no tamanho ``shape.width`` por ``shape.height``."""
        top = (shape.input_height - shape.height) // 2
        left = (shape.input_width - shape.width) // 2
        padded = np.full((shape.input_height, shape.input_width, 3), _PAD, np.uint8)
        padded[top : top + shape.height, left : left + shape.width] = image
        output = self.runtime.run(cv2.dnn.blobFromImage(padded, 1 / 255))[0]
        return self._read(output, shape, left, top, frozenset(wanted), floor)

    def _read(
        self, output: np.ndarray, shape: Shape, left: int, top: int, wanted: frozenset[str], floor: float
    ) -> list[Detection]:
        columns = [index for index, label in self._known.items() if label in wanted]
        if not columns:
            return []
        if output.shape[-1] == 6 and output.shape[0] != 4 + len(self.model.card.labels):
            boxes, scores, labels = self._ready_made(output, columns, floor)
        else:
            boxes, scores, labels = self._raw(output, columns, floor)
        if not len(scores):
            return []
        boxes = boxes - np.array([left, top, left, top], np.float32)
        boxes[:, 0::2] = boxes[:, 0::2].clip(0, shape.width)
        boxes[:, 1::2] = boxes[:, 1::2].clip(0, shape.height)
        found = [
            Detection(self._known[int(label)], float(score), (float(x1), float(y1), float(x2 - x1), float(y2 - y1)))
            for (x1, y1, x2, y2), score, label in zip(boxes, scores, labels, strict=True)
            if x2 - x1 >= 2 and y2 - y1 >= 2
        ]
        return sorted(found, key=lambda item: -item.score)

    def _raw(
        self, output: np.ndarray, columns: list[int], floor: float
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Saída completa: (4 + objetos, posições), com centro, largura e altura. Precisa tirar as repetições."""
        table = output[[4 + column for column in columns]]
        best = table.argmax(axis=0)
        scores = table[best, np.arange(table.shape[1])]
        chosen = np.flatnonzero(scores >= floor)
        if len(chosen) > _MAX_CANDIDATES:
            chosen = chosen[np.argpartition(-scores[chosen], _MAX_CANDIDATES)[:_MAX_CANDIDATES]]
        scores = scores[chosen]
        labels = np.asarray(columns)[best[chosen]]
        center, half = output[:2, chosen].T, output[2:4, chosen].T / 2
        boxes = np.concatenate([center - half, center + half], axis=1)
        keep: list[int] = []
        # Carro, caminhão e ônibus disputam entre si: o mesmo veículo não pode virar dois objetos.
        groups = np.array([KINDS[self._known[int(label)]].group for label in labels])
        for group in set(groups.tolist()):
            members = np.flatnonzero(groups == group)
            keep.extend(members[suppress(boxes[members], scores[members], self.overlap)].tolist())
        return boxes[keep], scores[keep], labels[keep]

    @staticmethod
    def _ready_made(
        output: np.ndarray, columns: list[int], floor: float
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Saída já sem repetições: uma linha por objeto com x1, y1, x2, y2, certeza e tipo."""
        rows = output[(output[:, 4] >= floor) & np.isin(output[:, 5].astype(int), columns)]
        return rows[:, :4].copy(), rows[:, 4], rows[:, 5].astype(int)
