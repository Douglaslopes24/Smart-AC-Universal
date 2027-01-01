"""Rastreamento: liga as detecções de uma imagem às da anterior e dá um número temporário a cada objeto.

Segue o método ByteTrack (Zhang e outros, 2022): primeiro casa as detecções com mais certeza e depois usa as de
pouca certeza para não perder quem foi parcialmente encoberto. Três diferenças, por causa das câmeras de segurança:
trabalha com o horário real das imagens, porque a análise não tem cadência fixa; alarga as caixas conforme a dúvida
sobre a posição, porque com poucas imagens por segundo quem corre não se sobrepõe à posição anterior; e compara as
cores da roupa, para duas pessoas que se cruzam não trocarem de número.

O número vale enquanto o objeto está à vista daquela câmera. Não identifica ninguém.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from uuid import UUID

import lap
import numpy as np

from backend.core.ids import uuid7
from backend.detection.catalog import KINDS
from backend.detection.yolo import Detection, iou_matrix
from backend.tracking import look
from backend.tracking.kalman import Box, BoxFilter

# Certeza somada que transforma uma suspeita em objeto rastreado: duas detecções boas ou três medianas.
_CONFIRM_EVIDENCE = 1.2
_CONFIRM_HITS = 2
_TENTATIVE_SECONDS = 1.0
_LOW_SCORE = 0.1
# Abaixo desta semelhança de roupa é outra pessoa. Medido com vídeo real: a mesma pessoa cai abaixo disso em uma
# imagem de cada mil, e quem está ao lado dela em quase metade.
_STRANGER = 0.65
# Daqui para cima, a roupa não pesa na escolha.
_ALIKE = 0.9
_LOOK_WEIGHT = 0.4


@dataclass(slots=True)
class Track:
    filter: BoxFilter
    first_at: float
    last_at: float
    score: float
    group: str
    id: UUID = field(default_factory=uuid7)
    number: int = 0
    hits: int = 1
    misses: int = 0
    evidence: float = 0.0
    votes: dict[str, float] = field(default_factory=dict)
    # Última caixa medida, sem suavização.
    seen_box: Box = (0.0, 0.0, 0.0, 0.0)
    # Média das cores da roupa nas imagens em que apareceu inteiro, e quantas foram.
    look: np.ndarray | None = None
    looks: int = 0
    # Por onde passou antes de ser confirmado. Depois disso, quem cuida do caminho é o ``Trail``.
    early: list[tuple[float, Box]] = field(default_factory=list)

    @property
    def confirmed(self) -> bool:
        return self.number > 0

    @property
    def visible(self) -> bool:
        return self.misses == 0

    @property
    def kind(self) -> str:
        """O tipo mais votado até agora: um carro não vira caminhão por causa de uma imagem ruim."""
        return max(self.votes, key=self.votes.__getitem__)

    @property
    def box(self) -> Box:
        return self.filter.box


@dataclass(slots=True)
class Step:
    """O que mudou em uma imagem."""

    tracks: list[Track]
    started: list[Track]
    ended: list[Track]


class ByteTracker:
    def __init__(self, *, start_score: float = 0.45, patience: float = 2.5, first_number: int = 1) -> None:
        # Certeza mínima para começar a acompanhar um objeto novo.
        self.start_score = start_score
        # Segundos sem ver um objeto antes de considerá-lo fora da cena.
        self.patience = patience
        self._tracks: list[Track] = []
        self._at: float | None = None
        self._next = first_number

    @property
    def tracks(self) -> list[Track]:
        return [track for track in self._tracks if track.confirmed]

    @property
    def next_number(self) -> int:
        return self._next

    @property
    def undecided(self) -> bool:
        """Há alguma detecção recente que ainda não virou objeto: a próxima imagem decide."""
        return any(not track.confirmed for track in self._tracks)

    def update(self, detections: Iterable[Detection], at: float, size: tuple[int, int]) -> Step:
        """``at`` em segundos. ``size`` é a largura e a altura da imagem, para saber quem saiu pela borda."""
        elapsed = at - self._at if self._at is not None else 0.0
        self._at = at
        for track in self._tracks:
            track.filter.advance(elapsed)

        found = [item for item in detections if item.score >= _LOW_SCORE]
        sure_score = max(_LOW_SCORE, self.start_score - 0.1)
        sure = [item for item in found if item.score >= sure_score]
        unsure = [item for item in found if item.score < sure_score]

        confirmed = [track for track in self._tracks if track.confirmed]
        tentative = [track for track in self._tracks if not track.confirmed]
        # 1. Quem já é acompanhado escolhe primeiro, entre as detecções com mais certeza.
        left, sure = self._match(confirmed, sure, at, limit=0.8)
        # 2. As de pouca certeza só servem para continuar quem estava à vista até agora.
        recent = [track for track in left if track.visible]
        _, _ = self._match(recent, unsure, at, limit=0.5, use_score=False)
        # 3. Suspeitas de uma imagem só disputam o que sobrou.
        _, sure = self._match(tentative, sure, at, limit=0.8)
        # 4. O restante, com certeza suficiente, são objetos novos.
        for item in sure:
            if item.score >= self.start_score:
                self._tracks.append(self._new(item, at))

        started: list[Track] = []
        ended: list[Track] = []
        alive: list[Track] = []
        for track in self._tracks:
            if track.last_at < at:
                track.misses += 1
            if not track.confirmed and track.hits >= _CONFIRM_HITS and track.evidence >= _CONFIRM_EVIDENCE:
                track.number, self._next = self._next, self._next + 1
                started.append(track)
            if self._gone(track, at, size):
                if track.confirmed:
                    ended.append(track)
            else:
                alive.append(track)
        self._tracks = alive
        return Step([track for track in alive if track.confirmed], started, ended)

    def finish(self) -> list[Track]:
        """Encerra tudo, por exemplo quando a câmera cai."""
        ended = self.tracks
        self._tracks, self._at = [], None
        return ended

    def _gone(self, track: Track, at: float, size: tuple[int, int]) -> bool:
        if track.visible:
            return False
        unseen = at - track.last_at
        if not track.confirmed:
            return unseen > _TENTATIVE_SECONDS or track.misses >= 3
        x, y, width, height = track.box
        center_x, center_y = x + width / 2, y + height / 2
        if not (0 <= center_x <= size[0] and 0 <= center_y <= size[1]):
            return True
        # Quem está há mais tempo na cena merece mais paciência: alguém parado some atrás de um carro e volta.
        patience = min(self.patience + 0.05 * (track.last_at - track.first_at), 4 * self.patience)
        return unseen > patience and track.misses >= 3

    def _new(self, item: Detection, at: float) -> Track:
        return Track(
            BoxFilter(item.box), at, at, item.score, KINDS[item.kind].group,
            evidence=item.score, votes={item.kind: item.score}, seen_box=item.box, early=[(at, item.box)],
            look=item.look, looks=int(item.look is not None),
        )  # fmt: skip

    def _match(
        self,
        tracks: Sequence[Track],
        detections: Sequence[Detection],
        at: float,
        *,
        limit: float,
        use_score: bool = True,
    ) -> tuple[list[Track], list[Detection]]:
        """Casa os dois lados pelo menor custo total. Devolve quem ficou sem par."""
        if not tracks or not detections:
            return list(tracks), list(detections)
        boxes = np.array([item.box for item in detections])
        predicted = np.array([track.box for track in tracks])
        margins = np.array([min(0.1 + track.filter.doubt(), 0.6) for track in tracks])
        likeness = np.maximum(
            iou_matrix(_corners(predicted), _corners(boxes)),
            # Com a folga, a posição incerta de quem anda depressa ainda encontra o par. Vale um pouco menos.
            0.9 * _loose_iou(predicted, boxes, margins),
        )
        if use_score:
            likeness = likeness * np.array([item.score for item in detections])[None, :] ** 0.5
        cost = 1 - likeness
        groups = np.array([KINDS[item.kind].group for item in detections])
        strange = _strangeness(tracks, detections)
        never = (
            (cost > limit)
            | (strange >= 1)
            | (np.array([track.group for track in tracks])[:, None] != groups[None, :])
        )
        # A roupa decide entre dois pares possíveis, mas sozinha não impede ninguém de continuar.
        cost = np.where(never, 9.0, cost + _LOOK_WEIGHT * strange)
        _, chosen, _ = lap.lapjv(cost, extend_cost=True, cost_limit=limit + _LOOK_WEIGHT)
        taken = set()
        left = []
        for track, column in zip(tracks, chosen, strict=True):
            if column < 0:
                left.append(track)
                continue
            taken.add(int(column))
            self._hit(track, detections[column], at)
        return left, [item for index, item in enumerate(detections) if index not in taken]

    @staticmethod
    def _hit(track: Track, item: Detection, at: float) -> None:
        track.filter.correct(item.box)
        track.last_at = at
        track.seen_box = item.box
        track.score = item.score
        track.hits += 1
        track.misses = 0
        track.evidence += item.score
        track.votes[item.kind] = track.votes.get(item.kind, 0.0) + item.score
        if item.look is not None:
            track.looks += 1
            # A luz muda devagar ao longo do caminho: as últimas imagens continuam pesando.
            share = max(1 / track.looks, 0.1)
            track.look = item.look if track.look is None else (1 - share) * track.look + share * item.look
        if not track.confirmed:
            track.early.append((at, item.box))


def _strangeness(tracks: Sequence[Track], detections: Sequence[Detection]) -> np.ndarray:
    """De 0, roupa igual ou desconhecida, a 1, que é certamente outra pessoa."""
    strange = np.zeros((len(tracks), len(detections)))
    rows = [index for index, track in enumerate(tracks) if track.look is not None and track.looks >= 2]
    columns = [index for index, item in enumerate(detections) if item.look is not None]
    if rows and columns:
        known = np.stack([tracks[index].look for index in rows])
        alike = look.similarity(known, np.stack([detections[index].look for index in columns]))
        strange[np.ix_(rows, columns)] = np.clip((_ALIKE - alike) / (_ALIKE - _STRANGER), 0, 1)
    return strange


def _corners(boxes: np.ndarray) -> np.ndarray:
    return np.concatenate([boxes[:, :2], boxes[:, :2] + boxes[:, 2:]], axis=1)


def _grow(boxes: np.ndarray, margins: np.ndarray) -> np.ndarray:
    extra = margins[:, None] * boxes[:, 3:4]
    corners = _corners(boxes)
    return np.concatenate([corners[:, :2] - extra, corners[:, 2:] + extra], axis=1)


def _loose_iou(tracks: np.ndarray, detections: np.ndarray, margins: np.ndarray) -> np.ndarray:
    """Sobreposição com as duas caixas alargadas pela mesma folga, que muda de objeto para objeto."""
    grown = _grow(tracks, margins)
    rows = [
        iou_matrix(grown[index : index + 1], _grow(detections, np.full(len(detections), margin)))
        for index, margin in enumerate(margins)
    ]
    return np.concatenate(rows, axis=0)
