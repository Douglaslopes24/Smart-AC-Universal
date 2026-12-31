"""Índice das gravações no banco."""

import asyncio
import logging
import uuid
from collections import deque
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, select, text, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.clock import utcnow
from backend.database.models import Recording
from backend.database.session import Database
from backend.recorder.files import Segment, days_on_disk, scan_day

logger = logging.getLogger(__name__)

# Uma câmera com poucos quadros-chave gera pedaços maiores que 10 s. A busca por período considera isso.
LONGEST = timedelta(minutes=5)
_BATCH = 500

# A câmera pode ter sido excluída entre a gravação e este momento: a linha dela é descartada sem perder o lote.
_INSERT = text("""
    INSERT INTO recordings (camera_id, started_at, duration_ms, size)
    SELECT v.* FROM unnest(:ids ::uuid[], :starts ::timestamptz[], :lengths ::int[], :sizes ::int[])
        AS v(camera_id, started_at, duration_ms, size)
    JOIN cameras c ON c.id = v.camera_id
    ON CONFLICT DO NOTHING
""")

_DAYS = text("""
    SELECT DISTINCT (started_at AT TIME ZONE 'UTC')::date::text FROM recordings WHERE camera_id = :id
""")


async def insert(session: AsyncSession, segments: Sequence[Segment]) -> None:
    await session.execute(
        _INSERT,
        {
            "ids": [s.camera_id for s in segments],
            "starts": [s.started_at for s in segments],
            "lengths": [s.duration_ms for s in segments],
            "sizes": [min(s.size, 2**31 - 1) for s in segments],
        },
    )


async def between(session: AsyncSession, camera_id: uuid.UUID, start: datetime, end: datetime) -> list[Segment]:
    """Pedaços que têm alguma imagem dentro do período, em ordem."""
    rows = await session.execute(
        select(Recording.started_at, Recording.duration_ms, Recording.size)
        .where(Recording.camera_id == camera_id, Recording.started_at < end, Recording.started_at > start - LONGEST)
        .order_by(Recording.started_at, Recording.duration_ms)
    )
    found = (Segment(camera_id, at, length, size) for at, length, size in rows)
    return [segment for segment in found if segment.ended_at > start]


class Index:
    """Guarda os pedaços novos no banco em lotes. Com o banco fora do ar, eles esperam aqui e no disco."""

    def __init__(self, db: Database, data_dir: Path) -> None:
        self.db = db
        self.data_dir = data_dir
        self.pending: deque[Segment] = deque()

    def add(self, segment: Segment) -> None:
        self.pending.append(segment)

    async def save(self) -> None:
        while self.pending:
            batch = [self.pending[i] for i in range(min(_BATCH, len(self.pending)))]
            async with self.db.session() as session:
                await insert(session, batch)
            for _ in batch:
                self.pending.popleft()

    async def reconcile(self, camera_ids: Iterable[uuid.UUID]) -> tuple[int, int]:
        """Compara o disco com o banco, do dia mais novo para o mais antigo. O disco é quem manda."""
        added = removed = 0
        for camera_id in camera_ids:
            days = set(await asyncio.to_thread(days_on_disk, self.data_dir, camera_id))
            async with self.db.session() as session:
                known = await session.execute(
                    _DAYS,
                    {"id": camera_id},
                )
                days |= set(known.scalars())
            for day in sorted(days, reverse=True):
                more, less = await self._reconcile_day(camera_id, day)
                added, removed = added + more, removed + less
                await asyncio.sleep(0.01)  # trabalho de fundo: não disputa o disco com a gravação
        if added or removed:
            logger.info("Índice refeito a partir do disco: %d trechos incluídos, %d retirados", added, removed)
        return added, removed

    async def _reconcile_day(self, camera_id: uuid.UUID, day: str) -> tuple[int, int]:
        start = datetime.fromisoformat(day).replace(tzinfo=UTC)
        async with self.db.session() as session:
            rows = await session.execute(
                select(Recording.started_at, Recording.duration_ms).where(
                    Recording.camera_id == camera_id,
                    Recording.started_at >= start, Recording.started_at < start + timedelta(days=1),
                )
            )  # fmt: skip
            in_database = {(at, length) for at, length in rows}
        missing, gone = await asyncio.to_thread(self._compare, camera_id, day, in_database)
        async with self.db.session() as session:
            for i in range(0, len(missing), _BATCH):
                await insert(session, missing[i : i + _BATCH])
            for i in range(0, len(gone), _BATCH):
                await session.execute(
                    delete(Recording).where(
                        Recording.camera_id == camera_id,
                        tuple_(Recording.started_at, Recording.duration_ms).in_(gone[i : i + _BATCH]),
                    )
                )
        return len(missing), len(gone)

    def _compare(
        self, camera_id: uuid.UUID, day: str, in_database: set[tuple[datetime, int]]
    ) -> tuple[list[Segment], list[tuple[datetime, int]]]:
        try:
            on_disk = set(scan_day(self.data_dir, camera_id, day))
        except FileNotFoundError:
            on_disk = set()
        missing = []
        for at, length in on_disk - in_database:
            try:
                size = (self.data_dir / Segment(camera_id, at, length).path).stat().st_size
            except FileNotFoundError:
                continue
            missing.append(Segment(camera_id, at, length, size))
        # Pedaços muito novos podem ter sido gravados depois da listagem.
        recent = utcnow() - timedelta(minutes=2)
        gone = [
            (at, length)
            for at, length in in_database - on_disk
            if at < recent and not (self.data_dir / Segment(camera_id, at, length).path).exists()
        ]
        return missing, gone
