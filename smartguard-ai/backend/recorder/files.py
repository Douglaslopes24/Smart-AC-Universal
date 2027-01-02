"""Onde cada arquivo fica no disco.

    recordings/<câmera>/<AAAA-MM-DD>/<HH>/<HHMMSSmmm>-<duração em ms>.ts
    recordings/.open/<processo>/<câmera>_<captura>/<AAAAMMDDTHHMMSSZ>.ts
    clips/<AAAA-MM-DD>/<identificador>/{video.mp4, photo.jpg, thumb.jpg}

O nome do arquivo traz o início e a duração, então o índice do banco pode ser refeito só com a lista de arquivos.
Datas em UTC: não se repetem em uma mudança de horário.
"""

import re
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path, PurePosixPath

from backend.core.ids import uuid7

RECORDINGS = "recordings"
CLIPS = "clips"
OPEN = ".open"
# Existe na pasta de um clipe enquanto a foto dele foi tirada um pouco depois do acontecimento.
AFTERWARDS = "afterwards"
# Diferença entre dois instantes em que ninguém mudou de lugar. Acontecimentos próximos dividem um vídeo, e a foto
# dele é do mais grave. Só serve para apontar o que aconteceu neste mesmo instante.
SAME_MOMENT = timedelta(milliseconds=300)
_NAME = re.compile(r"(\d{2})(\d{2})(\d{2})(\d{3})-(\d{1,8})\.ts")
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
# Diferença tolerada entre o fim de um pedaço e o começo do próximo sem considerar uma falha.
JOIN = timedelta(milliseconds=500)


def from_seconds(epoch: float) -> datetime:
    """Horário com precisão de milésimo, a mesma do nome do arquivo."""
    return _EPOCH + timedelta(milliseconds=round(epoch * 1000))


def open_folder(camera_id: uuid.UUID) -> str:
    """Nome da pasta de uma captura. Ao trocar de endereço, a anterior ainda fecha o último pedaço na dela."""
    return f"{camera_id}_{uuid7().hex[-8:]}"


def open_pieces(data_dir: Path, camera_id: uuid.UUID) -> list[Path]:
    """O que está sendo gravado agora, do mais novo para o mais antigo."""
    files = (data_dir / RECORDINGS / OPEN).glob(f"*/{camera_id}_*/*.ts")
    return sorted(files, key=lambda file: file.name, reverse=True)


@dataclass(frozen=True, slots=True)
class Segment:
    camera_id: uuid.UUID
    started_at: datetime
    duration_ms: int
    size: int = 0

    @property
    def ended_at(self) -> datetime:
        return self.started_at + timedelta(milliseconds=self.duration_ms)

    @property
    def path(self) -> PurePosixPath:
        """Caminho a partir da pasta de dados."""
        at = self.started_at.astimezone(UTC)
        name = f"{at:%H%M%S}{at.microsecond // 1000:03d}-{self.duration_ms}.ts"
        return PurePosixPath(RECORDINGS, str(self.camera_id), f"{at:%Y-%m-%d}", f"{at:%H}", name)

    @property
    def key(self) -> tuple[datetime, int]:
        return self.started_at, self.duration_ms


def parse(camera_id: uuid.UUID, day: str, name: str) -> tuple[datetime, int] | None:
    """Início e duração a partir do nome, ou ``None`` se o arquivo não é uma gravação."""
    match = _NAME.fullmatch(name)
    if not match or not _DAY.fullmatch(day):
        return None
    hour, minute, second, millis, duration = map(int, match.groups())
    try:
        start = datetime.combine(date.fromisoformat(day), datetime.min.time(), UTC).replace(
            hour=hour, minute=minute, second=second, microsecond=millis * 1000
        )
    except ValueError:
        return None
    return (start, duration) if duration else None


def days_on_disk(data_dir: Path, camera_id: uuid.UUID) -> list[str]:
    folder = data_dir / RECORDINGS / str(camera_id)
    return (
        sorted((d.name for d in folder.iterdir() if _DAY.fullmatch(d.name)), reverse=True)
        if folder.is_dir()
        else []
    )


def scan_day(data_dir: Path, camera_id: uuid.UUID, day: str) -> Iterator[tuple[datetime, int]]:
    for hour in (data_dir / RECORDINGS / str(camera_id) / day).iterdir():
        if hour.is_dir():
            for entry in hour.iterdir():
                if found := parse(camera_id, day, entry.name):
                    yield found


def clip_folder(clip_id: uuid.UUID, created_at: datetime) -> PurePosixPath:
    """Pelo dia do pedido, que nunca muda. O começo do vídeo muda quando ele fica pronto, e pode ser da véspera."""
    return PurePosixPath(CLIPS, f"{created_at.astimezone(UTC):%Y-%m-%d}", str(clip_id))


def cover(segments: Iterable[Segment]) -> list[Segment]:
    """Sequência que cobre o período sem repetir imagem.

    Durante uma atualização, dois gravadores podem registrar o mesmo trecho. De cada grupo que começa junto,
    fica o pedaço que vai mais longe. ``segments`` precisa vir em ordem de início.
    """
    rows, chosen, index = list(segments), [], 0
    while index < len(rows):
        cursor = chosen[-1].ended_at if chosen else rows[index].started_at
        reach = max(cursor, rows[index].started_at) + JOIN
        best = rows[index]
        while index < len(rows) and rows[index].started_at <= reach:
            if rows[index].ended_at > best.ended_at:
                best = rows[index]
            index += 1
        if not chosen or best.ended_at > cursor + JOIN:
            chosen.append(best)
    return chosen


@dataclass(slots=True)
class Span:
    """Período contínuo com imagem."""

    started_at: datetime
    ended_at: datetime


def spans(segments: Iterable[Segment], tolerance: timedelta = timedelta(seconds=2)) -> list[Span]:
    result: list[Span] = []
    for item in segments:
        if result and item.started_at <= result[-1].ended_at + tolerance:
            result[-1].ended_at = max(result[-1].ended_at, item.ended_at)
        else:
            result.append(Span(item.started_at, item.ended_at))
    return result
