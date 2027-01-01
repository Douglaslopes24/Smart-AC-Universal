"""Quem está em cena em uma câmera: o caminho, a foto e o registro de cada um, venha de que motor vier."""

import math
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, Protocol
from uuid import UUID

import cv2
import numpy as np

from backend.detection.catalog import KINDS
from backend.tracking import look
from backend.tracking.ground import Ground
from backend.tracking.plane import Plane
from backend.tracking.trail import Trail
from backend.zones.geometry import Point, foot

# Um objeto que continua em cena é salvo de tempos em tempos, para uma queda de energia não apagar a passagem dele.
_SAVE_SECONDS = 15
_PHOTO_SIDE = 360
_PHOTO_QUALITY = 84

Box = tuple[float, float, float, float]


class Seen(Protocol):
    """Objeto acompanhado por um motor de análise. Caixas em pontos da imagem analisada."""

    id: UUID
    number: int
    score: float
    first_at: float
    last_at: float
    # Por onde passou antes de ser anunciado. A última posição é a atual.
    early: list[tuple[float, Box]]

    # Cores da roupa, quando o motor consegue vê-las.
    look: np.ndarray | None

    @property
    def group(self) -> str: ...
    @property
    def kind(self) -> str: ...
    @property
    def visible(self) -> bool: ...
    @property
    def box(self) -> Box: ...
    @property
    def seen_box(self) -> Box:
        """A última medida, sem suavização."""
        ...


class Step(Protocol):
    """O que mudou de uma imagem para a outra."""

    @property
    def tracks(self) -> list[Any]: ...
    @property
    def started(self) -> list[Any]: ...
    @property
    def ended(self) -> list[Any]: ...


@dataclass(frozen=True, slots=True)
class TrackRow:
    """Resumo de um objeto para o histórico."""

    id: UUID
    camera_id: UUID
    number: int
    kind: str
    score: float
    started_at: float
    ended_at: float
    active: bool
    still_ms: int
    moved: float
    distance: float
    top_speed: float
    heading: int | None
    path: list[tuple[int, float, float, float, float]]
    # Foto em JPEG, quando há uma melhor do que a já salva.
    photo: bytes | None = field(default=None, repr=False)
    engine: str = "native"


@dataclass(frozen=True, slots=True)
class Scene:
    """O que foi visto em uma imagem."""

    camera_id: UUID
    at: float
    tracks: list[dict[str, Any]]
    ended: list[str]
    rows: list[TrackRow]
    # Largura da imagem dividida pela altura e a medida do chão: com elas, distâncias na imagem viram metros.
    aspect: float
    plane: Plane
    # Cores da roupa de quem foi bem visto, pelo identificador. Não vão para o banco nem para o navegador.
    looks: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class _Visit:
    track: Seen
    trail: Trail
    best_score: float = 0.0
    saved_at: float = -math.inf
    # Recorte da imagem analisada, ou a foto já pronta quando o motor é outro.
    photo: np.ndarray | bytes | None = None
    photo_value: float = 0.0
    # Onde e quando serviu de medida para o chão pela última vez.
    measured: tuple[float, float, float] = (0.0, -1.0, -1.0)
    # Meio da caixa em que apareceu, em alturas da imagem.
    origin: tuple[float, float] | None = None
    roamed: bool = False

    def place(self, box: Box, aspect: float) -> None:
        x, y, width, height = (box[0] * aspect, box[1], box[2] * aspect, box[3])
        middle = (x + width / 2, y + height / 2)
        self.origin = self.origin or middle
        if math.hypot(middle[0] - self.origin[0], middle[1] - self.origin[1]) > max(width, height):
            self.roamed = True

    @property
    def convincing(self) -> bool:
        """Sacos, pedras e arbustos são confundidos com animais. Um animal só vale depois de sair do lugar."""
        return self.roamed or self.track.group != "animal"


class Visits:
    def __init__(
        self,
        camera_id: UUID,
        size: tuple[int, int],
        deliver: Callable[[Scene], None],
        *,
        ground: Ground | None = None,
        engine: str = "native",
    ) -> None:
        """``size`` é a largura e a altura da imagem analisada. ``deliver`` roda em quem chamou ``update``."""
        self.camera_id = camera_id
        self.width, self.height = size
        self.aspect = self.width / self.height
        self.deliver = deliver
        self.ground = ground or Ground()
        self.engine = engine
        self.counts: dict[str, int] = {}
        self._visits: dict[UUID, _Visit] = {}

    def update(self, step: Step, at: float, image: np.ndarray | None = None) -> None:
        """Registra o que mudou e avisa quem acompanha."""
        before = any(visit.convincing for visit in self._visits.values())
        for track in step.started:
            trail = Trail(
                self.aspect, KINDS[track.kind].height, self.ground, sparse=self.engine != "native",
                person=track.group == "person",
            )  # fmt: skip
            self._visits[track.id] = _Visit(track, trail)
            for earlier, box in track.early[:-1]:
                trail.add(earlier, self._normal(box))
        rows = []
        for track in step.tracks:
            visit = self._visits[track.id]
            if track.visible:
                box = self._normal(track.box)
                visit.trail.add(at, box)
                visit.place(box, self.aspect)
                visit.best_score = max(visit.best_score, track.score)
                if track.group == "person":
                    self._learn_ground(visit, at)
                if image is not None:
                    self._consider_photo(visit, image)
            if visit.convincing and at - visit.saved_at >= _SAVE_SECONDS:
                visit.saved_at = at
                rows.append(self._row(visit, active=True))
        gone = [visit for track in step.ended if (visit := self._visits.pop(track.id)).convincing]
        rows += [self._row(visit, active=False) for visit in gone]
        present = [track for track in step.tracks if self._visits[track.id].convincing]
        self.counts = dict(Counter(track.kind for track in present))
        if before or present:
            self.deliver(
                Scene(
                    self.camera_id, at, [self._public(track) for track in present],
                    [str(visit.track.id) for visit in gone], rows, self.aspect, self.ground.plane,
                    {str(track.id): look.encode(track.look) for track in present if track.look is not None},
                )
            )  # fmt: skip

    def leave(self, tracks: Iterable[Seen]) -> None:
        """A imagem acabou: estes não estão mais à vista, e ninguém mais está."""
        ended = [self._visits.pop(track.id) for track in tracks if track.id in self._visits]
        rows = [self._row(visit, active=False) for visit in ended if visit.convincing]
        self._visits.clear()
        self.counts = {}
        if rows:
            at = max(row.ended_at for row in rows)
            ended_ids = [str(row.id) for row in rows]
            self.deliver(Scene(self.camera_id, at, [], ended_ids, rows, self.aspect, self.ground.plane))

    def walk(self, track_id: UUID, places: Iterable[tuple[float, Box]]) -> None:
        """Por onde o objeto passou entre duas notícias do motor."""
        visit = self._visits.get(track_id)
        for at, box in places if visit else ():
            visit.trail.add(at, self._normal(box))

    def foot_of(self, box: Box, track_id: UUID | None = None) -> Point:
        """Onde pisa quem está nesta caixa, de 0 a 1, mesmo que as pernas tenham sumido atrás de algo.

        Sem ``track_id``, procura entre quem está em cena alguém com a cabeça no mesmo lugar.
        """
        mine = self._normal(box)
        x, y, width, _ = mine
        for visit in self._visits.values():
            left, top, across, tall = self._normal(visit.track.box)
            near = abs(y - top) < 0.25 * tall and abs(x + width / 2 - left - across / 2) < 0.5 * max(width, across)
            if visit.track.id == track_id or (track_id is None and near):
                hidden = visit.trail.stand(mine)
                if hidden is not None:
                    return foot((x, y, width, hidden - y))
        return foot(mine)

    def set_photo(self, track_id: UUID, jpeg: bytes) -> None:
        """Foto feita por outro motor. Vai para o histórico na próxima notícia do objeto."""
        if visit := self._visits.get(track_id):
            visit.photo, visit.saved_at = jpeg, -math.inf

    def _normal(self, box: Box) -> Box:
        """Caixa entre 0 e 1, cortada no limite da imagem."""
        x, y, width, height = box
        left, top = max(0.0, x / self.width), max(0.0, y / self.height)
        right, bottom = min(1.0, (x + width) / self.width), min(1.0, (y + height) / self.height)
        return left, top, max(0.0, right - left), max(0.0, bottom - top)

    def _public(self, track: Seen) -> dict[str, Any]:
        trail = self._visits[track.id].trail
        public = {
            "id": str(track.id), "n": track.number, "kind": track.kind, "score": round(track.score, 2),
            "box": [round(value, 4) for value in self._normal(track.box)], "seen": track.visible,
            "since": round(track.first_at * 1000), "speed": round(trail.speed, 1), "still": round(trail.still, 1),
        }  # fmt: skip
        if trail.foot is not None:
            public["foot"] = round(trail.foot, 4)
        return public

    def _learn_ground(self, visit: _Visit, at: float) -> None:
        """Uma medida por segundo de quem está andando e aparece por inteiro. Gente parada pesaria demais."""
        track = visit.track
        x, y, width, height = self._normal(track.seen_box)
        before, old_x, old_y = visit.measured
        if track.score < 0.5 or y < 0.01 or y + height > 0.99 or height < 1.2 * width or at - before < 1:
            return
        if abs(x - old_x) + abs(y - old_y) < 0.25 * height:
            return
        visit.measured = (at, x, y)
        self.ground.learn(y, height)

    def _consider_photo(self, visit: _Visit, image: np.ndarray) -> None:
        """Guarda o recorte em que o objeto aparece maior, mais nítido para a IA e inteiro na imagem."""
        x, y, width, height = visit.track.seen_box
        whole = x > 2 and y > 2 and x + width < self.width - 2 and y + height < self.height - 2
        value = visit.track.score * (width * height) ** 0.5 * (1 if whole else 0.6)
        if value < 1.15 * visit.photo_value:
            return
        margin = 0.12 * max(width, height)
        left, top = max(0, int(x - margin)), max(0, int(y - margin))
        right, bottom = int(x + width + margin) + 1, int(y + height + margin) + 1
        visit.photo, visit.photo_value = image[top:bottom, left:right].copy(), value

    def _row(self, visit: _Visit, *, active: bool) -> TrackRow:
        track, trail = visit.track, visit.trail
        photo, visit.photo = visit.photo, None
        return TrackRow(
            id=track.id, camera_id=self.camera_id, number=track.number, kind=track.kind,
            score=round(visit.best_score, 3), started_at=track.first_at, ended_at=track.last_at, active=active,
            still_ms=round(trail.still_total * 1000), moved=round(trail.moved, 1),
            distance=round(trail.distance, 1), top_speed=round(trail.top_speed, 1), heading=trail.heading,
            path=list(trail.path), photo=_jpeg(photo) if isinstance(photo, np.ndarray) else photo,
            engine=self.engine,
        )  # fmt: skip


def _jpeg(image: np.ndarray) -> bytes | None:
    height, width = image.shape[:2]
    scale = _PHOTO_SIDE / max(height, width, 1)
    if scale < 1:
        size = (max(1, round(width * scale)), max(1, round(height * scale)))
        image = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
    settings = [cv2.IMWRITE_JPEG_QUALITY, _PHOTO_QUALITY]
    done, data = cv2.imencode(".jpg", cv2.cvtColor(image, cv2.COLOR_RGB2BGR), settings)
    return data.tobytes() if done else None
