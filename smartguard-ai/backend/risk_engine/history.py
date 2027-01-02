"""Consultas aos incidentes."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.clock import utcnow
from backend.database.models import BehaviorEvent, Incident, RiskChange
from backend.risk_engine.levels import LEVELS, Level, level_of
from backend.risk_engine.retention import DISMISSED

# Um incidente que ninguém olhou em tanto tempo não precisa mais ficar cobrando atenção.
_WAITING = timedelta(days=30)


@dataclass(frozen=True, slots=True)
class Now:
    """O risco do momento: a maior nota entre os incidentes abertos que ninguém descartou."""

    score: int
    level: Level
    incident_id: uuid.UUID | None
    open: int
    critical_today: int
    # Suspeitos ou críticos que ninguém conferiu.
    pending: int


async def page(
    session: AsyncSession,
    *,
    camera_id: uuid.UUID | None,
    theme: str | None,
    rules: Sequence[str] | None,
    level: Level,
    reviews: Sequence[str] | None,
    is_open: bool | None,
    since: datetime | None,
    until: datetime | None,
    after: tuple[datetime, uuid.UUID] | None,
    limit: int,
) -> list[Incident]:
    """Do mais novo para o mais antigo. ``level`` é o menor nível que interessa."""
    query = select(Incident).order_by(Incident.started_at.desc(), Incident.id.desc()).limit(limit)
    if camera_id:
        query = query.where(Incident.camera_ids.contains([camera_id]))
    if theme:
        query = query.where(Incident.theme == theme)
    if rules:
        query = query.where(
            select(BehaviorEvent.id)
            .where(BehaviorEvent.incident_id == Incident.id, BehaviorEvent.rule.in_(rules))
            .exists()
        )
    if level != LEVELS[0]:
        query = query.where(Incident.level.in_(LEVELS[LEVELS.index(level) :]))
    if reviews:
        query = query.where(Incident.review.in_(reviews))
    if is_open is not None:
        query = query.where(Incident.open == is_open)
    if since:
        query = query.where(Incident.started_at >= since)
    if until:
        query = query.where(Incident.started_at < until)
    if after:
        query = query.where(tuple_(Incident.started_at, Incident.id) < after)
    return [*await session.scalars(query)]


async def now(session: AsyncSession, midnight: datetime) -> Now:
    counts = Incident.review.not_in(DISMISSED)
    opened = select(Incident.id, Incident.score).where(Incident.open, counts)
    rows = [*await session.execute(opened.order_by(Incident.score.desc(), Incident.started_at.desc()))]
    score = rows[0].score if rows else 0
    critical = select(func.count()).where(Incident.started_at >= midnight, Incident.level == "critical", counts)
    waiting = select(func.count()).where(
        Incident.review == "pending", Incident.level.in_(("suspect", "critical")),
        Incident.started_at >= utcnow() - _WAITING,
    )  # fmt: skip
    return Now(
        score=score, level=level_of(score), incident_id=rows[0].id if rows else None, open=len(rows),
        critical_today=await session.scalar(critical) or 0, pending=await session.scalar(waiting) or 0,
    )  # fmt: skip


async def events_of(session: AsyncSession, incident_id: uuid.UUID) -> list[BehaviorEvent]:
    query = select(BehaviorEvent).where(BehaviorEvent.incident_id == incident_id)
    return [*await session.scalars(query.order_by(BehaviorEvent.occurred_at, BehaviorEvent.id))]


async def changes_of(session: AsyncSession, incident_id: uuid.UUID) -> list[RiskChange]:
    query = select(RiskChange).where(RiskChange.incident_id == incident_id)
    return [*await session.scalars(query.order_by(RiskChange.at, RiskChange.id))]


async def by_camera(session: AsyncSession, since: datetime, until: datetime) -> dict[uuid.UUID, int]:
    """Incidentes em que cada câmera apareceu, menos os que alguém descartou."""
    camera = func.unnest(Incident.camera_ids).label("camera")
    found = (
        select(camera)
        .where(Incident.started_at >= since, Incident.started_at < until, Incident.review.not_in(DISMISSED))
        .subquery()
    )
    rows = await session.execute(select(found.c.camera, func.count()).group_by(found.c.camera))
    return {camera_id: count for camera_id, count in rows}
