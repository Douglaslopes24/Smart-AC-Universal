"""Uma câmera de mentira diante de gente de mentira, que anda em um chão medido em metros.

O rastreamento e o motor de comportamento recebem daqui o mesmo que receberiam de uma imagem analisada, com o tremor
normal das caixas. Assim cada regra é testada com alguém que faz o que ela procura e com alguém que só se parece.
"""

import math
import random
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from itertools import pairwise
from typing import Any

from backend.behavior.ledger import Change, Occurrence
from backend.behavior.policy import CameraPlan, ZonePlan
from backend.behavior.scene import CameraScene, Visit
from backend.core.ids import uuid7
from backend.detection.catalog import KINDS
from backend.tracking.ground import Ground
from backend.tracking.likeness import GREYS, HUES
from backend.tracking.trail import Trail

Place = tuple[float, float]
# Uma sexta-feira, às 3 da tarde.
START = datetime(2027, 1, 1, 15, tzinfo=UTC).timestamp()


class Camera:
    """Câmera de verdade no papel: presa a ``height`` metros, inclinada para baixo, com lente comum."""

    def __init__(self, height: float, tilt: float, focal: float = 1.0) -> None:
        self.height, self.focal = height, focal
        self.cos, self.sin = math.cos(math.radians(tilt)), math.sin(math.radians(tilt))

    def _pixel(self, side: float, up: float, far: float) -> tuple[float, float]:
        drop = self.height - up
        depth = far * self.cos + drop * self.sin
        return self.focal * side / depth, 0.5 + self.focal * (drop * self.cos - far * self.sin) / depth

    def foot(self, side: float, far: float) -> tuple[float, float]:
        """Um ponto do chão na imagem de 16:9."""
        x, y = self._pixel(side, 0, far)
        return x * 9 / 16 + 0.5, y

    def see(self, side: float, far: float, tall: float = 1.7, up: float = 0) -> tuple[float, float, float, float]:
        """Caixa de uma pessoa parada em um ponto do chão, ou ``up`` metros acima dele. Imagem de 16:9."""
        x, foot = self._pixel(side, up, far)
        _, top = self._pixel(side, up + tall, far)
        height = foot - top
        return x * 9 / 16 + 0.5 - height * 0.1, top, height * 0.2, height


def taught(camera: Camera, near: float, far: float, seed: int = 1) -> Ground:
    source, ground = random.Random(seed), Ground()
    for _ in range(150):
        _, top, _, height = camera.see(0, source.uniform(near, far), source.gauss(1.7, 0.08))
        ground.learn(top, height * source.gauss(1, 0.03))
    return ground


YARD = Camera(4, 25)


# Cor principal do tronco e das pernas: de 0 a 7 são as cores, e daí em diante os tons do preto ao branco.
CLOTHES = {"vermelho e jeans": (0, 5), "azul e branco": (5, 12), "verde e preto": (2, 8), "preto": (8, 8)}


def clothes(name: str, noise: random.Random) -> str:
    """As cores como ``look.encode`` as escreve, com a diferença normal de uma imagem para a outra."""
    shares: list[float] = []
    for main in CLOTHES[name]:
        part = [0.1 / (HUES + GREYS)] * (HUES + GREYS)
        part[main] += 0.7
        part[main + 1 if main != HUES - 1 else 0] += 0.2
        part = [max(0.0, value * noise.gauss(1, 0.15)) for value in part]
        shares += [value / sum(part) for value in part]
    return bytes(round(math.sqrt(value) * 255) for value in shares).hex()


@dataclass
class Walker:
    """Alguém que segue um roteiro: ``path`` é uma lista de (segundo, lugar), com linha reta entre um e outro."""

    path: Sequence[tuple[float, Place]]
    kind: str = "person"
    # Momentos em que ninguém o vê, como ao passar atrás de um carro: (começo, fim).
    hidden: Sequence[tuple[float, float]] = ()
    # Momentos com as pernas atrás de algo, e agachado: (começo, fim, parte do corpo que deixa de aparecer).
    legless: Sequence[tuple[float, float, float]] = ()
    crouched: Sequence[tuple[float, float, float]] = ()
    tall: float = 1.7
    # Metros acima do chão em cada momento, com linha reta entre um e outro. Antes e depois, no chão.
    climbs: Sequence[tuple[float, float]] = ()
    # Roupa de ``CLOTHES``. Vazio: nunca aparece bem o bastante para se ver a cor.
    wears: str | None = None

    def at(self, moment: float) -> Place | None:
        if not self.path[0][0] <= moment <= self.path[-1][0] or any(a <= moment < b for a, b in self.hidden):
            return None
        for (start, a), (end, b) in zip(self.path, self.path[1:], strict=False):
            if moment <= end:
                part = (moment - start) / (end - start) if end > start else 1.0
                return a[0] + (b[0] - a[0]) * part, a[1] + (b[1] - a[1]) * part
        return self.path[-1][1]

    def up(self, moment: float) -> float:
        for (start, a), (end, b) in pairwise(self.climbs):
            if start <= moment <= end:
                return a + (b - a) * ((moment - start) / (end - start) if end > start else 1.0)
        return 0.0

    def seen(self, box: tuple[float, float, float, float], moment: float) -> tuple[float, float, float, float]:
        """A parte da caixa que aparece neste momento."""
        x, y, width, height = box
        for start, end, part in self.legless:
            if start <= moment < end:
                return x, y, width, height * (1 - part)
        for start, end, part in self.crouched:
            if start <= moment < end:
                return x, y + height * part, width, height * (1 - part)
        return box


def walk(*stops: Place | float, speed: float = 1.3, start: float = 0.0, **options: Any) -> Walker:
    """Roteiro de quem vai de um lugar a outro. Um número no meio dos lugares é uma parada, em segundos."""
    path: list[tuple[float, Place]] = []
    now = start
    for stop in stops:
        if isinstance(stop, tuple):
            if path:
                now += math.dist(path[-1][1], stop) / speed
            path.append((now, stop))
        else:
            now += stop
            path.append((now, path[-1][1]))
    return Walker(path, **options)


def area(kind: str, *corners: Place, camera: Camera = YARD, name: str = "", **options: Any) -> ZonePlan:
    """Zona desenhada no chão, em metros."""
    values: dict[str, Any] = {"groups": frozenset({"person"}), "level": "attention", "version": "1", **options}
    points = tuple(camera.foot(*corner) for corner in corners)
    return ZonePlan(id=str(uuid7()), name=name or kind, kind=kind, points=points, **values)  # type: ignore[arg-type]


def square(kind: str, side: float, far: float, size: float = 4, **options: Any) -> ZonePlan:
    left, right, near, back = side - size / 2, side + size / 2, far - size / 2, far + size / 2
    return area(kind, (left, near), (right, near), (right, back), (left, back), **options)


def _cut(box: Iterable[float]) -> list[float]:
    """Como a detecção entrega: a caixa termina onde a imagem termina, mesmo que a pessoa continue."""
    x, y, width, height = box
    left, top, right, bottom = max(0.0, x), max(0.0, y), min(1.0, x + width), min(1.0, y + height)
    return [left, top, max(0.0, right - left), max(0.0, bottom - top)]


@dataclass
class Log:
    """Tudo o que o motor disse durante uma cena."""

    changes: list[Change] = field(default_factory=list)
    visits: list[Visit] = field(default_factory=list)
    # Estado de cada acontecimento a cada aviso, na ordem.
    states: list[Occurrence] = field(default_factory=list)

    def add(self, items: Iterable[Change | Visit]) -> None:
        for item in items:
            if isinstance(item, Visit):
                self.visits.append(item)
            else:
                self.changes.append(item)
                self.states.append(replace(item.occurrence))

    @property
    def rules(self) -> list[str]:
        """Regras dos acontecimentos novos, na ordem em que surgiram."""
        return [change.occurrence.rule for change in self.changes if change.news == "new"]

    def one(self, rule: str) -> Occurrence:
        every = [change.occurrence for change in self.changes if change.occurrence.rule == rule]
        found = {id(occurrence): occurrence for occurrence in every}
        assert len(found) == 1, f"{rule}: {len(found)} acontecimentos"
        return next(iter(found.values()))


class Stage:
    """A câmera inteira, do rastreamento ao motor de comportamento."""

    def __init__(
        self, *zones: ZonePlan, camera: Camera = YARD, clock: Callable[[float], datetime] | None = None,
        learned: bool = True, **options: Any,
    ) -> None:  # fmt: skip
        self.camera = camera
        self.plan = CameraPlan(id=str(uuid7()), name="Quintal", zones=zones, **options)
        self.clock = clock or (lambda at: datetime.fromtimestamp(at, UTC))
        self.scene = CameraScene(self.plan, self.clock)
        self.ground = taught(camera, 5, 20) if learned else Ground()
        self.log = Log()
        # Tudo o que o motor ouviu, como o serviço de análise escreveria: (posições, roupas).
        self.messages: list[tuple[dict[str, Any], dict[str, str]]] = []
        self.now = 0.0
        self.number = 0
        self._noise = random.Random(7)
        self._trails: dict[int, tuple[str, int, Trail, float, list[float]]] = {}

    def play(self, *walkers: Walker, seconds: float | None = None, fps: float = 5, tail: float = 30) -> Log:
        """Passa a cena inteira e mais ``tail`` segundos vazios. Pode ser chamada de novo: o tempo continua."""
        start = self.now
        end = seconds if seconds is not None else max(walker.path[-1][0] for walker in walkers) + tail
        for step in range(round(end * fps)):
            moment = step / fps
            self.hear(start + moment, [(i, walker, walker.at(moment)) for i, walker in enumerate(walkers)], moment)
        self.now = start + end
        return self.log

    def hear(self, moment: float, seen: Iterable[tuple[int, Walker, Place | None]], step: float) -> None:
        at, tracks, looks = START + moment, [], {}
        for index, walker, place in seen:
            known = self._trails.get(index)
            if place is None:
                # O rastreador espera um pouco antes de desistir, com a última posição.
                if known is not None and at - known[3] > 2.5:
                    del self._trails[index]
                elif known is not None:
                    tracks.append(self._public(known, walker, known[4], seen=False))
                continue
            body = walker.seen(self.camera.see(*place, walker.tall, walker.up(step)), step)
            box = _cut(value * self._noise.gauss(1, 0.006) for value in body)
            if known is None:
                self.number += 1
                trail = Trail(16 / 9, KINDS[walker.kind].height, self.ground, person=walker.kind == "person")
                known = (str(uuid7()), self.number, trail, at, box)
            track_id, number, trail, _, _ = known
            trail.add(at, (box[0], box[1], box[2], box[3]))
            known = self._trails[index] = (track_id, number, trail, at, box)
            tracks.append(self._public(known, walker, box, seen=True))
            if walker.wears:
                looks[track_id] = clothes(walker.wears, self._noise)
        message = {
            "camera": self.plan.id, "at": round(at * 1000), "tracks": tracks, "ended": [], "aspect": 1.778,
            "plane": self.ground.plane.dump(),
        }  # fmt: skip
        self.messages.append((message, looks))
        self.log.add(self.scene.hear(message, looks))

    def _public(self, known: tuple[str, int, Trail, float, list[float]], walker: Walker, box: list[float],
                *, seen: bool) -> dict[str, Any]:  # fmt: skip
        track_id, number, trail, at, _ = known
        feet = {} if trail.foot is None else {"foot": round(trail.foot, 4)}
        return {
            "id": track_id, "n": number, "kind": walker.kind, "score": 0.9, "box": [round(v, 4) for v in box],
            "seen": seen, "since": round((at - trail.seconds) * 1000), "speed": round(trail.speed, 1),
            "still": round(trail.still, 1), **feet,
        }  # fmt: skip
