"""Contas com as formas desenhadas sobre a imagem. Pontos entre 0 e 1, com o vertical crescendo para baixo."""

import math
from collections.abc import Sequence
from itertools import pairwise

Point = tuple[float, float]
# Um ponto em cima da borda da imagem não está dentro de forma nenhuma.
_EDGE = 0.999


def foot(box: Sequence[float]) -> Point:
    """Onde alguém pisa: o meio da base da caixa [x, y, largura, altura]. É o que decide em que zona está.

    Quem para colado na câmera tem os pés fora da imagem, e a caixa termina na borda. Conta como dentro dela.
    """
    x, y, width, height = box
    return min(x + width / 2, _EDGE), min(y + height, _EDGE)


def _turn(start: Point, end: Point, point: Point) -> float:
    """Positivo se ``point`` está à direita de quem vai de ``start`` para ``end``."""
    return (end[0] - start[0]) * (point[1] - start[1]) - (end[1] - start[1]) * (point[0] - start[0])


def inside(point: Point, polygon: Sequence[Point]) -> bool:
    x, y = point
    within = False
    for (x1, y1), (x2, y2) in zip(polygon, (*polygon[1:], polygon[0]), strict=True):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            within = not within
    return within


def crossed(start: Point, end: Point, line: Sequence[Point]) -> int:
    """Quem foi de ``start`` a ``end`` passou a linha? 1 do lado A para o B, -1 do B para o A, 0 se não passou.

    O lado A é o da esquerda de quem percorre a linha do primeiro ao último ponto. Passar e voltar dá 0.
    """
    total = 0
    for first, last in pairwise(line):
        before, after = _turn(first, last, start) >= 0, _turn(first, last, end) >= 0
        if before != after and (_turn(start, end, first) >= 0) != (_turn(start, end, last) >= 0):
            total += 1 if after else -1
    return max(-1, min(1, total))


def nearest(point: Point, line: Sequence[Point], aspect: float = 1.0) -> Point:
    """Ponto da linha mais próximo. ``aspect`` é a largura da imagem dividida pela altura."""
    best, shortest = line[0], math.inf
    x, y = point[0] * aspect, point[1]
    for (x1, y1), (x2, y2) in pairwise(line):
        ax, bx = x1 * aspect, x2 * aspect
        length = (bx - ax) ** 2 + (y2 - y1) ** 2
        part = 0.0 if length == 0 else max(0.0, min(1.0, ((x - ax) * (bx - ax) + (y - y1) * (y2 - y1)) / length))
        found = (ax + (bx - ax) * part, y1 + (y2 - y1) * part)
        apart = math.hypot(found[0] - x, found[1] - y)
        if apart < shortest:
            best, shortest = (found[0] / aspect, found[1]), apart
    return best


def area(polygon: Sequence[Point]) -> float:
    pairs = zip(polygon, (*polygon[1:], polygon[0]), strict=True)
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in pairs)) / 2


def length(line: Sequence[Point]) -> float:
    return sum(math.dist(first, last) for first, last in pairwise(line))


def tangled(polygon: Sequence[Point]) -> bool:
    """Lados que se cruzam: a forma não tem um "dentro" claro."""
    sides = [*pairwise((*polygon, polygon[0]))]
    for index, (a, b) in enumerate(sides):
        for other, (c, d) in enumerate(sides[index + 1 :], index + 1):
            if other == index + 1 or (index == 0 and other == len(sides) - 1):
                continue  # lados vizinhos sempre se tocam
            if (_turn(a, b, c) > 0) != (_turn(a, b, d) > 0) and (_turn(c, d, a) > 0) != (_turn(c, d, b) > 0):
                return True
    return False
