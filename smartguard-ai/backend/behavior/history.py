"""Consultas ao que o motor de comportamento percebeu e a quem passou por cada zona."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import Float, Integer, cast, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from backend.behavior.catalog import REPEATING
from backend.behavior.text import title
from backend.database.models import BehaviorEvent, Zone, ZoneVisit
from backend.risk_engine.levels import LEVELS, Level

_MAX_MARKS = 2000


@dataclass(frozen=True, slots=True)
class Mark:
    id: uuid.UUID
    occurred_at: datetime
    ended_at: datetime
    level: str
    title: str
    clip_id: uuid.UUID | None


@dataclass(frozen=True, slots=True)
class ZoneTotal:
    """Movimento de uma zona em um período. Em uma linha, ``ab`` e ``ba`` contam as passagens para cada lado."""

    zone_id: uuid.UUID
    camera_id: uuid.UUID
    visits: int
    ab: int
    ba: int
    average: float
    longest: float


@dataclass(frozen=True, slots=True)
class Crossed:
    """Uma zona por onde alguém passou."""

    zone_id: uuid.UUID
    name: str
    kind: str
    entered_at: datetime
    left_at: datetime
    side: str | None


@dataclass(frozen=True, slots=True)
class Repeat:
    """Idas e vindas de um mesmo tipo em um mesmo lugar."""

    camera_id: uuid.UUID | None
    camera_name: str | None
    zone_id: uuid.UUID | None
    zone_name: str | None
    rule: str
    events: int
    # Maior número de passagens de uma só vez, e segundos entre uma passagem e outra, quando a regra mede isso.
    most: int | None
    interval: float | None


async def page(
    session: AsyncSession,
    *,
    camera_id: uuid.UUID | None,
    zone_id: uuid.UUID | None,
    rules: Sequence[str] | None,
    level: Level,
    since: datetime | None,
    until: datetime | None,
    after: tuple[datetime, uuid.UUID] | None,
    limit: int,
) -> list[BehaviorEvent]:
    """Do mais novo para o mais antigo. ``level`` é o menor nível que interessa."""
    query = select(BehaviorEvent).order_by(BehaviorEvent.occurred_at.desc(), BehaviorEvent.id.desc()).limit(limit)
    if camera_id:
        query = query.where(BehaviorEvent.camera_id == camera_id)
    if zone_id:
        query = query.where(BehaviorEvent.zone_id == zone_id)
    if rules:
        query = query.where(BehaviorEvent.rule.in_(rules))
    if level != LEVELS[0]:
        query = query.where(BehaviorEvent.level.in_(LEVELS[LEVELS.index(level) :]))
    if since:
        query = query.where(BehaviorEvent.occurred_at >= since)
    if until:
        query = query.where(BehaviorEvent.occurred_at < until)
    if after:
        query = query.where(tuple_(BehaviorEvent.occurred_at, BehaviorEvent.id) < after)
    return [*await session.scalars(query)]


async def marks(session: AsyncSession, camera_id: uuid.UUID, start: datetime, end: datetime) -> list[Mark]:
    """O que aconteceu em uma câmera, para a linha do tempo."""
    event = BehaviorEvent
    rows = await session.execute(
        select(
            event.id, event.occurred_at, event.ended_at, event.level, event.rule, event.zone_name, event.stage,
            event.clip_id,
        )
        .where(event.camera_id == camera_id, event.occurred_at >= start, event.occurred_at < end)
        .order_by(event.occurred_at.desc()).limit(_MAX_MARKS)
    )  # fmt: skip
    found = []
    for row in rows:
        name = title(row.rule, row.zone_name, row.stage)
        found.append(Mark(row.id, row.occurred_at, row.ended_at, row.level, name, row.clip_id))
    # Em um dia com acontecimentos demais, ficam os mais novos.
    return found[::-1]


async def counts_since(session: AsyncSession, since: datetime) -> list[tuple[uuid.UUID | None, str, str, int]]:
    """(câmera, comportamento, nível, quantidade)."""
    event = BehaviorEvent
    rows = await session.execute(
        select(event.camera_id, event.rule, event.level, func.count())
        .where(event.occurred_at >= since).group_by(event.camera_id, event.rule, event.level)
    )  # fmt: skip
    return [(camera_id, rule, level, count) for camera_id, rule, level, count in rows]


async def zone_totals(
    session: AsyncSession, start: datetime, end: datetime, camera_id: uuid.UUID | None
) -> list[ZoneTotal]:
    visit = ZoneVisit
    seconds = func.extract("epoch", visit.left_at - visit.entered_at)
    query = (
        select(
            visit.zone_id, visit.camera_id, func.count(), func.count().filter(visit.side == "ab"),
            func.count().filter(visit.side == "ba"), func.avg(seconds), func.max(seconds),
        )
        .where(visit.entered_at >= start, visit.entered_at < end).group_by(visit.zone_id, visit.camera_id)
    )  # fmt: skip
    if camera_id:
        query = query.where(visit.camera_id == camera_id)
    return [
        ZoneTotal(zone_id, camera, visits, ab, ba, round(float(average), 1), round(float(longest), 1))
        for zone_id, camera, visits, ab, ba, average, longest in await session.execute(query)
    ]


async def zones_of(session: AsyncSession, track_id: uuid.UUID) -> list[Crossed]:
    """Por onde alguém passou, na ordem."""
    rows = await session.execute(
        select(ZoneVisit, Zone.name, Zone.kind).join(Zone, Zone.id == ZoneVisit.zone_id)
        .where(ZoneVisit.track_id == track_id).order_by(ZoneVisit.entered_at, ZoneVisit.id)
    )  # fmt: skip
    return [
        Crossed(visit.zone_id, name, kind, visit.entered_at, visit.left_at, visit.side)
        for visit, name, kind in rows
    ]


async def of_track(session: AsyncSession, track_id: uuid.UUID) -> list[BehaviorEvent]:
    query = select(BehaviorEvent).where(BehaviorEvent.track_id == track_id).order_by(BehaviorEvent.occurred_at)
    return [*await session.scalars(query)]


async def repeats(
    session: AsyncSession,
    *,
    since: datetime,
    until: datetime,
    by: Literal["hour", "day"],
    zone: str,
    camera_id: uuid.UUID | None,
) -> tuple[list[tuple[datetime, int]], list[Repeat]]:
    """Quem voltou ao mesmo lugar: quantas vezes por hora ou por dia, e onde."""
    event = BehaviorEvent
    chosen = [event.rule.in_(REPEATING), event.occurred_at >= since, event.occurred_at < until]
    if camera_id:
        chosen.append(event.camera_id == camera_id)
    start = func.date_trunc(by, event.occurred_at, zone)
    times = await session.execute(select(start, func.count()).where(*chosen).group_by(start).order_by(start))
    place = (event.camera_id, event.zone_id, event.rule)
    rows = await session.execute(
        select(
            *place, func.max(event.camera_name), func.max(event.zone_name), func.count(),
            func.max(cast(event.details["count"].astext, Integer)),
            func.avg(cast(event.details["interval"].astext, Float)),
        )
        .where(*chosen).group_by(*place).order_by(func.count().desc(), event.rule)
    )  # fmt: skip
    return [(at, count) for at, count in times], [
        Repeat(camera, name, zone_id, zone_name, rule, count, most, round(interval, 1) if interval else None)
        for camera, zone_id, rule, name, zone_name, count, most, interval in rows
    ]


async def levels_by_camera(
    session: AsyncSession, since: datetime, until: datetime
) -> dict[uuid.UUID, dict[str, int]]:
    event = BehaviorEvent
    rows = await session.execute(
        select(event.camera_id, event.level, func.count())
        .where(event.occurred_at >= since, event.occurred_at < until, event.camera_id.is_not(None))
        .group_by(event.camera_id, event.level)
    )  # fmt: skip
    found: dict[uuid.UUID, dict[str, int]] = {}
    for camera_id, level, count in rows:
        found.setdefault(camera_id, {})[level] = count
    return found
