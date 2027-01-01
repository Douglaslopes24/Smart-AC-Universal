"""Histórico de passagens: linhas no banco, fotos no disco e o resumo por hora."""

import asyncio
import logging
import re
import shutil
import uuid
from collections import OrderedDict
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.clock import utcnow
from backend.database.models import Camera, ObjectTrack, TrackHour
from backend.database.session import Database
from backend.detection.visits import TrackRow
from backend.tracking.files import TRACKS, photo_path
from backend.tracking.history import PASSING_METERS

logger = logging.getLogger(__name__)

_BATCH = 200
_DELETE_BATCH = 2000
# Com o banco fora do ar, as passagens esperam na memória até este limite. Depois as mais antigas são perdidas.
_MAX_PENDING = 5000
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
_ID = re.compile(r"[0-9a-f-]{36}")
# O resumo por hora é refeito para este período. Recalcular, em vez de somar, impede contagem dobrada.
_SUMMARY = timedelta(hours=3)
_SUMMARY_KEPT = timedelta(days=800)

_SUMMARIZE = text("""
    WITH spans AS (
        SELECT t.camera_id, t.kind, h.hour,
            t.started_at >= h.hour AND (t.kind = 'person' OR t.moved >= :passing) AS arrived,
            greatest(t.started_at, h.hour) AS start, least(t.ended_at, h.hour + interval '1 hour') AS finish
        FROM generate_series(:since ::timestamptz, :now ::timestamptz, interval '1 hour') AS h(hour)
        JOIN tracks t ON t.started_at < h.hour + interval '1 hour' AND t.ended_at >= h.hour
    ), steps AS (
        SELECT camera_id, kind, hour, start AS at, 1 AS change FROM spans
        UNION ALL SELECT camera_id, kind, hour, finish, -1 FROM spans
    ), levels AS (
        SELECT camera_id, kind, hour,
            sum(change) OVER (PARTITION BY camera_id, kind, hour ORDER BY at, change DESC) AS level
        FROM steps
    ), peaks AS (
        SELECT camera_id, kind, hour, max(level) AS peak FROM levels GROUP BY 1, 2, 3
    )
    INSERT INTO track_hours (camera_id, kind, hour, passages, peak, seconds)
    SELECT s.camera_id, s.kind, s.hour, count(*) FILTER (WHERE s.arrived), min(p.peak),
        round(sum(extract(epoch FROM s.finish - s.start)))
    FROM spans s JOIN peaks p USING (camera_id, kind, hour)
    GROUP BY 1, 2, 3
    ON CONFLICT (camera_id, kind, hour) DO UPDATE
        SET passages = excluded.passages, peak = excluded.peak, seconds = excluded.seconds
""")
_CHANGING = (
    "kind", "score", "ended_at", "active", "still_ms", "moved", "distance", "top_speed", "heading", "path",
)  # fmt: skip


def _when(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, tz=UTC)


def _hour(moment: datetime) -> datetime:
    return moment.replace(minute=0, second=0, microsecond=0)


class TrackStore:
    def __init__(self, db: Database, data_dir: Path) -> None:
        self.db = db
        self.data_dir = data_dir
        self.pending: OrderedDict[uuid.UUID, TrackRow] = OrderedDict()
        self._warned = False

    def put(self, row: TrackRow) -> None:
        """Só a versão mais nova de cada passagem interessa. A foto pendente não se perde na troca."""
        older = self.pending.pop(row.id, None)
        if older is not None and row.photo is None:
            row = replace(row, photo=older.photo)
        self.pending[row.id] = row
        if len(self.pending) > _MAX_PENDING:
            self.pending.popitem(last=False)
            if not self._warned:
                self._warned = True
                logger.error("O banco está fora do ar há muito tempo e o histórico de passagens está incompleto")

    async def save(self) -> None:
        while self.pending:
            batch = [self.pending.popitem(last=False)[1] for _ in range(min(_BATCH, len(self.pending)))]
            try:
                await self._save(batch)
            except BaseException:
                self._give_back(batch)
                raise
        self._warned = False

    def _give_back(self, batch: list[TrackRow]) -> None:
        """Devolve à fila o que não foi salvo, sem passar por cima de uma versão mais nova que tenha chegado."""
        for row in reversed(batch):
            newer = self.pending.get(row.id)
            if newer is None:
                self.pending[row.id] = row
            elif newer.photo is None:
                self.pending[row.id] = replace(newer, photo=row.photo)
            self.pending.move_to_end(row.id, last=False)

    async def _save(self, batch: list[TrackRow]) -> None:
        async with self.db.session() as session:
            # Uma câmera excluída neste intervalo não pode derrubar o lote das outras.
            wanted = {row.camera_id for row in batch}
            known = set(
                await session.scalars(
                    select(Camera.id).where(Camera.id.in_(wanted)).with_for_update(key_share=True)
                )
            )
            rows = [row for row in batch if row.camera_id in known]
            if rows:
                photos = await asyncio.to_thread(self._write_photos, rows)
                await _upsert(session, rows, photos)

    def _write_photos(self, rows: list[TrackRow]) -> set[uuid.UUID]:
        written = set()
        for row in rows:
            if row.photo is None:
                continue
            path = self.data_dir / photo_path(row.id, row.camera_id, _when(row.started_at))
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                # Grava ao lado e troca: quem estiver lendo nunca encontra uma foto pela metade.
                part = path.with_suffix(".part")
                part.write_bytes(row.photo)
                part.replace(path)
            except OSError as exc:
                logger.warning("A foto de uma passagem não foi salva: %s", exc.strerror or exc)
                continue
            written.add(row.id)
        return written

    async def recover(self) -> None:
        """Ao ligar: encerra as passagens que ficaram abertas em uma queda e completa o resumo que faltou."""
        async with self.db.session() as session:
            # Quem continua em cena para o Frigate é reaberto assim que ele der notícia.
            await session.execute(update(ObjectTrack).where(ObjectTrack.active).values(active=False))
            last = await session.scalar(select(func.max(TrackHour.hour)))
            first = last or await session.scalar(select(func.min(ObjectTrack.started_at)))
            if first is not None:
                await self._summarize(session, first)

    async def summarize(self) -> None:
        async with self.db.session() as session:
            await self._summarize(session, utcnow() - _SUMMARY)

    async def _summarize(self, session: AsyncSession, since: datetime) -> None:
        now = utcnow()
        since = max(min(since, now - _SUMMARY), now - _SUMMARY_KEPT)
        await session.execute(_SUMMARIZE, {"since": _hour(since), "now": now, "passing": PASSING_METERS})

    async def expire(self, days: int) -> int:
        """Apaga as passagens mais antigas do que o prazo e as fotos delas."""
        limit, removed = utcnow() - timedelta(days=days), 0
        while True:
            async with self.db.session() as session:
                old = select(ObjectTrack.id).where(ObjectTrack.ended_at < limit).limit(_DELETE_BATCH)
                result = await session.execute(delete(ObjectTrack).where(ObjectTrack.id.in_(old)))
            removed += result.rowcount  # type: ignore[attr-defined]
            if result.rowcount < _DELETE_BATCH:  # type: ignore[attr-defined]
                break
        async with self.db.session() as session:
            await session.execute(delete(TrackHour).where(TrackHour.hour < utcnow() - _SUMMARY_KEPT))
            cameras = {str(camera_id) for camera_id in await session.scalars(select(Camera.id))}
        # A pasta é a do dia em que a passagem começou, e ela pode ter terminado no dia seguinte.
        await asyncio.to_thread(self._remove_photos, f"{limit - timedelta(days=1):%Y-%m-%d}", cameras)
        return removed

    def _remove_photos(self, oldest_day: str, cameras: set[str]) -> None:
        root = self.data_dir / TRACKS
        for day in [*root.iterdir()] if root.is_dir() else ():
            if not _DAY.fullmatch(day.name):
                continue
            if day.name < oldest_day:
                shutil.rmtree(day, ignore_errors=True)
                continue
            # Câmera excluída: as imagens de quem passou por ela vão junto.
            for folder in [*day.iterdir()]:
                if folder.name not in cameras and _ID.fullmatch(folder.name):
                    shutil.rmtree(folder, ignore_errors=True)


async def _upsert(session: AsyncSession, rows: list[TrackRow], photos: set[uuid.UUID]) -> None:
    statement = insert(ObjectTrack).values(
        [
            {
                "id": row.id, "camera_id": row.camera_id, "number": row.number, "kind": row.kind,
                "score": row.score, "started_at": _when(row.started_at),
                "ended_at": _when(max(row.ended_at, row.started_at)), "active": row.active,
                "still_ms": row.still_ms, "moved": row.moved, "distance": row.distance,
                "top_speed": row.top_speed, "heading": row.heading, "path": row.path, "photo": row.id in photos,
                "engine": row.engine,
            }
            for row in rows
        ]
    )  # fmt: skip
    # Uma foto já salva continua valendo quando esta versão não traz outra.
    photo = ObjectTrack.photo | statement.excluded.photo
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[ObjectTrack.id],
            set_={**{name: statement.excluded[name] for name in _CHANGING}, "photo": photo},
        )
    )
