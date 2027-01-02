"""Consultas ao histórico de passagens."""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

from sqlalchemy import ARRAY, ColumnElement, Date, Float, cast, func, or_, select, text, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.models import ObjectTrack, TrackHour
from backend.detection.catalog import KINDS, Group

# Veículo, animal ou objeto que não saiu do lugar não é uma passagem: um carro estacionado não entra na contagem.
# Pessoa conta sempre, porque ficar parada também interessa.
PASSING_METERS = 1.0
# Passagens próximas viram uma só marca na linha do tempo.
_MARK_GAP = timedelta(seconds=5)
_MAX_MARKS = 20_000

_BUCKETS = text("""
    SELECT CASE WHEN :daily THEN date_trunc('day', hour, :zone) ELSE hour END AS start,
        kind, sum(passages) AS passages, max(peak) AS peak, sum(seconds) AS seconds
    FROM track_hours
    WHERE hour >= :since AND hour < :until AND (:camera_id ::uuid IS NULL OR camera_id = :camera_id)
    GROUP BY 1, 2 ORDER BY 1, 2
""")

_RHYTHM = text("""
    SELECT extract(isodow FROM timezone(:zone, hour))::int - 1 AS weekday,
        extract(hour FROM timezone(:zone, hour))::int AS hour, kind, sum(passages) AS passages
    FROM track_hours
    WHERE hour >= :since AND hour < :until AND (:camera_id ::uuid IS NULL OR camera_id = :camera_id)
    GROUP BY 1, 2, 3 ORDER BY 1, 2, 3
""")
# Um dia conta como observado quando alguma câmera registrou algo nele. Antes da primeira passagem da câmera
# escolhida, ela ainda não existia.
_OBSERVED = text("""
    WITH days AS (
        SELECT DISTINCT timezone(:zone, hour)::date AS day FROM track_hours
        WHERE hour >= :since AND hour < :until AND passages > 0
    ), began AS (
        SELECT min(timezone(:zone, hour)::date) AS day FROM track_hours
        WHERE passages > 0 AND (:camera_id ::uuid IS NULL OR camera_id = :camera_id)
    )
    SELECT extract(isodow FROM days.day)::int - 1 AS weekday, count(*) AS days
    FROM days, began WHERE days.day >= began.day GROUP BY 1
""")

# Limites, em segundos, para agrupar o tempo que cada um ficou à vista.
STAYS = (10, 30, 60, 180, 600, 1800)


def passing() -> ColumnElement[bool]:
    return or_(ObjectTrack.kind == "person", ObjectTrack.moved >= PASSING_METERS)


@dataclass(frozen=True, slots=True)
class Mark:
    """Período em que algo de um mesmo grupo esteve em frente à câmera."""

    group: Group
    started_at: datetime
    ended_at: datetime
    count: int


@dataclass(frozen=True, slots=True)
class Bucket:
    start: datetime
    kind: str
    passages: int
    # Maior quantidade ao mesmo tempo em uma câmera.
    peak: int
    seconds: int


@dataclass(frozen=True, slots=True)
class CameraTotal:
    camera_id: uuid.UUID
    kind: str
    passages: int
    peak: int
    seconds: int


@dataclass(frozen=True, slots=True)
class Slot:
    """Uma hora de um dia da semana, somada em todas as semanas do período. 0 é segunda-feira."""

    weekday: int
    hour: int
    kind: str
    passages: int


@dataclass(frozen=True, slots=True)
class Stays:
    """Tempo à vista. ``counts`` tem uma posição a mais que ``STAYS``: a última é de quem passou do maior limite."""

    counts: list[int]
    median: float
    longest: list[ObjectTrack]


async def page(
    session: AsyncSession,
    *,
    camera_id: uuid.UUID | None,
    kinds: frozenset[str] | None,
    since: datetime | None,
    until: datetime | None,
    parked: bool,
    after: tuple[datetime, uuid.UUID] | None,
    limit: int,
) -> list[ObjectTrack]:
    """Da mais nova para a mais antiga. ``after`` é a última da página anterior."""
    query = select(ObjectTrack).order_by(ObjectTrack.started_at.desc(), ObjectTrack.id.desc()).limit(limit)
    if camera_id:
        query = query.where(ObjectTrack.camera_id == camera_id)
    if kinds is not None:
        query = query.where(ObjectTrack.kind.in_(kinds))
    if since:
        query = query.where(ObjectTrack.started_at >= since)
    if until:
        query = query.where(ObjectTrack.started_at < until)
    if not parked:
        query = query.where(passing())
    if after:
        query = query.where(tuple_(ObjectTrack.started_at, ObjectTrack.id) < after)
    return list(await session.scalars(query))


async def marks(session: AsyncSession, camera_id: uuid.UUID, since: datetime, until: datetime) -> list[Mark]:
    rows = await session.execute(
        select(ObjectTrack.kind, ObjectTrack.started_at, ObjectTrack.ended_at)
        .where(
            ObjectTrack.camera_id == camera_id,
            # O segundo limite deixa o índice trabalhar. Ninguém fica à vista por mais de um dia seguido.
            ObjectTrack.started_at < until,
            ObjectTrack.started_at > since - timedelta(days=1),
            ObjectTrack.ended_at > since,
            passing(),
        )
        .order_by(ObjectTrack.started_at)
        .limit(_MAX_MARKS)
    )
    open_marks: dict[Group, Mark] = {}
    done: list[Mark] = []
    for kind, start, end in rows:
        known = KINDS.get(kind)
        if known is None:
            continue
        last = open_marks.get(known.group)
        if last is not None and start <= last.ended_at + _MARK_GAP:
            open_marks[known.group] = Mark(last.group, last.started_at, max(last.ended_at, end), last.count + 1)
            continue
        if last is not None:
            done.append(last)
        open_marks[known.group] = Mark(known.group, start, end, 1)
    return sorted([*done, *open_marks.values()], key=lambda mark: mark.started_at)


async def counts_since(session: AsyncSession, since: datetime) -> dict[uuid.UUID, dict[str, int]]:
    """Passagens por câmera e tipo desde um instante."""
    rows = await session.execute(
        select(ObjectTrack.camera_id, ObjectTrack.kind, func.count())
        .where(ObjectTrack.started_at >= since, passing())
        .group_by(ObjectTrack.camera_id, ObjectTrack.kind)
    )
    found: dict[uuid.UUID, dict[str, int]] = {}
    for camera_id, kind, count in rows:
        found.setdefault(camera_id, {})[kind] = count
    return found


async def buckets(
    session: AsyncSession,
    *,
    since: datetime,
    until: datetime,
    by: Literal["hour", "day"],
    zone: str,
    camera_id: uuid.UUID | None,
) -> list[Bucket]:
    rows = await session.execute(
        _BUCKETS, {"since": since, "until": until, "daily": by == "day", "zone": zone, "camera_id": camera_id}
    )
    return [Bucket(row.start, row.kind, int(row.passages), int(row.peak), int(row.seconds)) for row in rows]


async def camera_totals(session: AsyncSession, since: datetime, until: datetime) -> list[CameraTotal]:
    """Movimento de cada câmera no período, a partir do resumo por hora."""
    rows = await session.execute(
        select(
            TrackHour.camera_id, TrackHour.kind, func.sum(TrackHour.passages), func.max(TrackHour.peak),
            func.sum(TrackHour.seconds),
        )
        .where(TrackHour.hour >= since, TrackHour.hour < until)
        .group_by(TrackHour.camera_id, TrackHour.kind)
    )  # fmt: skip
    return [CameraTotal(camera, kind, int(a), int(b), int(c)) for camera, kind, a, b, c in rows]


async def days(session: AsyncSession, zone: str, camera_id: uuid.UUID | None) -> list[date]:
    """Dias em que passou alguém ou algo, no fuso do local."""
    day = cast(func.timezone(zone, TrackHour.hour), Date)
    query = select(day).where(TrackHour.passages > 0).group_by(day).order_by(day)
    if camera_id:
        query = query.where(TrackHour.camera_id == camera_id)
    return list(await session.scalars(query))


async def rhythm(
    session: AsyncSession, *, since: datetime, until: datetime, zone: str, camera_id: uuid.UUID | None
) -> tuple[list[int], list[Slot]]:
    """Quantos dias de cada dia da semana foram observados, e o movimento de cada hora deles."""
    period = {"since": since, "until": until, "zone": zone, "camera_id": camera_id}
    days = [0] * 7
    for row in await session.execute(_OBSERVED, period):
        days[row.weekday] = row.days
    rows = await session.execute(_RHYTHM, period)
    return days, [Slot(row.weekday, row.hour, row.kind, int(row.passages)) for row in rows]


async def stays(
    session: AsyncSession,
    *,
    since: datetime,
    until: datetime,
    kinds: frozenset[str],
    camera_id: uuid.UUID | None,
    longest: int = 5,
) -> Stays:
    """Por quanto tempo cada um ficou à vista. Quem ainda está em cena não entra na conta."""
    seconds = cast(func.extract("epoch", ObjectTrack.ended_at - ObjectTrack.started_at), Float)
    chosen = [
        ObjectTrack.started_at >= since, ObjectTrack.started_at < until, ObjectTrack.kind.in_(kinds),
        ObjectTrack.active.is_(False), passing(),
    ]  # fmt: skip
    if camera_id:
        chosen.append(ObjectTrack.camera_id == camera_id)
    step = func.width_bucket(seconds, cast(list(STAYS), ARRAY(Float)))
    counts = [0] * (len(STAYS) + 1)
    for place, count in await session.execute(select(step, func.count()).where(*chosen).group_by(step)):
        counts[place] = count
    if not any(counts):
        return Stays(counts, 0.0, [])
    median = await session.scalar(select(func.percentile_cont(0.5).within_group(seconds)).where(*chosen))
    tracks = await session.scalars(
        select(ObjectTrack).where(*chosen).order_by(seconds.desc(), ObjectTrack.id).limit(longest)
    )
    return Stays(counts, round(float(median or 0), 1), [*tracks])
