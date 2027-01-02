"""Aparência de uma pessoa resumida em 28 números: as cores da roupa na metade de cima e na de baixo.

Serve para não trocar duas pessoas que se cruzam e para reconhecer que alguém parecido voltou alguns minutos depois.
Não usa o rosto, não diz quem é e não serve para isso: duas pessoas de casaco preto e calça jeans ficam iguais.
"""

from collections.abc import Sequence

import cv2
import numpy as np

from backend.tracking.likeness import GREYS, HUES, PARTS

# Cada recorte é reduzido a este tamanho. As linhas escolhidas ficam no tronco e nas pernas.
_WIDTH, _HEIGHT = 16, 40
_PARTS = (slice(6, 19), slice(21, 35))
SIZE = PARTS * (HUES + GREYS)
# Menor do que isto, em pontos da imagem analisada, a cor já se misturou com o fundo.
_MIN_HEIGHT = 24
# Parte da caixa coberta por outra a partir da qual a cor pode ser a do vizinho.
_MAX_COVERED = 0.25

_ROWS = np.r_[_PARTS[0], _PARTS[1]]
_PART_OF_ROW = np.repeat(np.arange(PARTS), [part.stop - part.start for part in _PARTS])
# O meio do recorte é a pessoa; as beiradas são quase sempre o fundo, que é descontado.
_CENTER = np.exp(-(((np.arange(_WIDTH) - 7.5) / 3.0) ** 2)).astype(np.float32)
_EDGE = np.zeros(_WIDTH, np.float32)
_EDGE[[0, 1, -2, -1]] = 1
_BACKGROUND = 0.5

Box = tuple[float, float, float, float]


def _table(size: int, bins: int, *, circular: bool) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Divide cada valor entre as duas faixas vizinhas, para uma cor na fronteira não pular de uma para a outra."""
    place = np.arange(size) * bins / size
    if not circular:
        place = np.clip(np.arange(size) / 255 * bins - 0.5, 0, bins - 1.001)
    low = np.floor(place).astype(np.int64)
    return low, (low + 1) % bins, (place - low).astype(np.float32)


_HUE = _table(180, HUES, circular=True)
_GREY = _table(256, GREYS, circular=False)


def measure(image: np.ndarray, boxes: Sequence[Box]) -> np.ndarray:
    """Uma linha por caixa, com as proporções de cada cor. ``image`` em RGB."""
    if not boxes:
        return np.empty((0, SIZE), np.float32)
    height, width = image.shape[:2]
    crops = np.empty((len(boxes), _HEIGHT, _WIDTH, 3), np.uint8)
    for index, (x, y, w, h) in enumerate(boxes):
        left, top = min(max(int(x), 0), width - 2), min(max(int(y), 0), height - 2)
        right, bottom = max(left + 2, min(round(x + w), width)), max(top + 2, min(round(y + h), height))
        cv2.resize(image[top:bottom, left:right], (_WIDTH, _HEIGHT), crops[index], interpolation=cv2.INTER_AREA)
    rows = crops[:, _ROWS]
    hsv = cv2.cvtColor(rows.reshape(-1, _WIDTH, 3), cv2.COLOR_RGB2HSV).reshape(len(boxes), len(_ROWS), _WIDTH, 3)
    hue, saturation, value = hsv[..., 0], hsv[..., 1].astype(np.float32), hsv[..., 2]
    # Cor fraca ou muito escura não tem um tom confiável: conta como cinza.
    color = np.clip((saturation - 20) / 40, 0, 1) * np.clip(value / np.float32(60), 0, 1)
    bins = HUES + GREYS
    base = (np.arange(len(boxes))[:, None] * PARTS + _PART_OF_ROW[None]) * bins
    places, shares = [], []
    for (low, high, part), source, amount, offset in (
        (_HUE, hue, color, 0), (_GREY, value, 1 - color, HUES),
    ):  # fmt: skip
        places += [base[..., None] + offset + low[source], base[..., None] + offset + high[source]]
        shares += [amount * (1 - part[source]), amount * part[source]]
    place, share = np.stack(places).ravel(), np.stack(shares)

    def counted(weights: np.ndarray) -> np.ndarray:
        total = np.bincount(place, (share * weights).ravel(), len(boxes) * PARTS * bins)
        table = total.reshape(-1, bins)
        return table / np.maximum(table.sum(1, keepdims=True), 1e-9)

    whole = counted(_CENTER)
    person = np.maximum(0, whole - _BACKGROUND * counted(_EDGE))
    left_over = person.sum(1, keepdims=True)
    # Roupa da cor do fundo: descontar apagaria a pessoa.
    person = np.where(left_over > 0.15, person / np.maximum(left_over, 1e-9), whole)
    return person.reshape(len(boxes), SIZE).astype(np.float32)


def encode(colors: np.ndarray) -> str:
    """Texto curto para as mensagens entre os serviços. Quem recebe compara com ``likeness``."""
    return np.rint(np.sqrt(colors.clip(0, 1)) * 255).astype(np.uint8).tobytes().hex()


def similarity(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """De 0 a 1 entre todas as linhas de ``a`` e de ``b``."""
    return np.sqrt(a) @ np.sqrt(b).T / PARTS


def clear(boxes: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    """Quais caixas mostram uma pessoa inteira, de bom tamanho e sem ninguém na frente."""
    left, top, width, height = boxes.T
    right, bottom = left + width, top + height
    across = np.minimum(right[:, None], right[None]) - np.maximum(left[:, None], left[None])
    down = np.minimum(bottom[:, None], bottom[None]) - np.maximum(top[:, None], top[None])
    covered = np.clip(across, 0, None) * np.clip(down, 0, None) / np.maximum(width * height, 1e-9)[:, None]
    np.fill_diagonal(covered, 0)
    inside = (left > 1) & (top > 1) & (right < size[0] - 1) & (bottom < size[1] - 1)
    return inside & (height >= _MIN_HEIGHT) & (covered.max(1, initial=0) < _MAX_COVERED)
