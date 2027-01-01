"""Incidentes: lista, explicação da nota, histórico e o que uma pessoa concluiu."""

from datetime import datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime, StringConstraints

from backend.api.deps import Bus, ClientIp, DbSession, Principal, require
from backend.api.errors import not_found
from backend.api.routers.behavior import EventOut, event_out, read_cursor
from backend.api.schemas import Input, Output, Page
from backend.auth import audit
from backend.auth.permissions import Permission
from backend.behavior.registry import OCCURRENCES
from backend.core.clock import utcnow
from backend.database.models import BehaviorEvent, Incident
from backend.risk_engine import history, retention
from backend.risk_engine.assessment import Theme
from backend.risk_engine.incidents import leads_of
from backend.risk_engine.levels import LEVELS, Level
from backend.risk_engine.policy import RiskPlan, RiskSettings
from backend.risk_engine.view import UPDATED, summary
from backend.system import settings as system_settings

router = APIRouter(prefix="/api/v1/incidents", tags=["incidentes"])
Viewer = Annotated[Principal, Depends(require(Permission.INCIDENTS_VIEW))]
Reviewer = Annotated[Principal, Depends(require(Permission.INCIDENTS_REVIEW))]
Review = Literal["pending", "confirmed", "harmless", "mistaken"]


class ReasonOut(Output):
    """Uma linha da explicação. A soma dos pontos é a nota."""

    key: str
    points: int
    text: str


class SourceOut(Output):
    kind: Literal["camera", "sensor"]
    id: UUID | None
    name: str


class IncidentOut(Output):
    id: UUID
    theme: Theme
    title: str
    started_at: datetime
    ended_at: datetime
    open: bool
    score: int
    level: Level
    stage: str
    notify: bool
    events: int
    camera_ids: list[UUID]
    sources: list[SourceOut]
    environment_name: str | None
    is_simulation: bool
    keep_until: datetime | None
    review: Review
    note: str | None
    reviewer: str | None
    reviewed_at: datetime | None
    reasons: list[ReasonOut]
    # O acontecimento que dá nome e foto ao incidente.
    lead: EventOut | None


class ChangeOut(Output):
    at: datetime
    score: int
    level: Level
    # O que mudou a nota.
    cause: str
    text: str


class IncidentDetailOut(IncidentOut):
    timeline: list[EventOut]
    history: list[ChangeOut]


class NowOut(Output):
    score: int
    level: Level
    incident_id: UUID | None
    open: int
    critical_today: int
    pending: int


class ReviewIn(Input):
    review: Review
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] | None = None


@router.get("")
async def list_incidents(
    _: Viewer,
    session: DbSession,
    camera_id: UUID | None = None,
    theme: Theme | None = None,
    rule: Annotated[list[str] | None, Query(max_length=40)] = None,
    level: Level = LEVELS[0],
    review: Annotated[list[Review] | None, Query(max_length=4)] = None,
    open: bool | None = None,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    cursor: Annotated[str | None, Query(max_length=80)] = None,
) -> Page[IncidentOut]:
    """``level`` é o menor nível que interessa."""
    rows = await history.page(
        session, camera_id=camera_id, theme=theme, rules=rule, level=level, reviews=review, is_open=open,
        since=since, until=until, after=read_cursor(cursor) if cursor else None, limit=limit + 1,
    )  # fmt: skip
    shown = rows[:limit]
    leads = await leads_of(session, shown)
    last = shown[-1] if len(rows) > limit else None
    return Page(
        items=[IncidentOut.model_validate(summary(row, leads.get(row.lead_id))) for row in shown],
        next=f"{last.started_at.isoformat()}_{last.id}" if last else None,
    )


@router.get("/now")
async def now(_: Viewer, session: DbSession) -> NowOut:
    """O risco deste momento e o que espera por alguém."""
    zone = ZoneInfo((await system_settings.load_general(session)).timezone)
    midnight = utcnow().astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    return NowOut.model_validate(await history.now(session, midnight))


async def _get(session: DbSession, incident_id: UUID, *, lock: bool = False) -> Incident:
    incident = await session.get(Incident, incident_id, with_for_update=lock)
    if incident is None:
        raise not_found("Incidente")
    return incident


async def _lead(session: DbSession, incident: Incident) -> BehaviorEvent | None:
    return (await leads_of(session, [incident])).get(incident.lead_id)


@router.get("/{incident_id}")
async def read_incident(incident_id: UUID, _: Viewer, session: DbSession) -> IncidentDetailOut:
    incident = await _get(session, incident_id)
    return IncidentDetailOut(
        **summary(incident, await _lead(session, incident)),
        timeline=[event_out(event) for event in await history.events_of(session, incident_id)],
        history=[
            ChangeOut(
                at=change.at, score=change.score, level=change.level,  # type: ignore[arg-type]
                cause=change.cause, text=OCCURRENCES[change.cause].label if change.cause in OCCURRENCES else "",
            )
            for change in await history.changes_of(session, incident_id)
        ],
    )  # fmt: skip


@router.put("/{incident_id}/review")
async def review(
    incident_id: UUID, body: ReviewIn, principal: Reviewer, session: DbSession, bus: Bus, ip: ClientIp
) -> IncidentOut:
    """O que aconteceu de verdade. ``pending`` volta atrás."""
    incident = await _get(session, incident_id, lock=True)
    settings = await system_settings.load(session, "risk", RiskSettings)
    incident.review, incident.note = body.review, body.note or None
    undone = body.review == "pending"
    incident.reviewed_by = None if undone else principal.user.id
    incident.reviewer = None if undone else principal.user.full_name
    incident.reviewed_at = None if undone else utcnow()
    kept = retention.keeps(incident, RiskPlan(settings))
    incident.keep_until = utcnow() + timedelta(days=settings.keep_days) if kept else None
    audit.record(
        session, "incident.reviewed", user=principal.user, entity="incident", entity_id=incident.id, ip=ip,
        details={"name": incident.title, "review": body.review, "from": incident.started_at.isoformat()},
    )  # fmt: skip
    found = summary(incident, await _lead(session, incident))
    # Antes dos vídeos: o motor pode estar com um deles, à espera deste incidente.
    await session.commit()
    await retention.after_review(session, incident_id)
    await bus.publish(UPDATED, {"news": "review", "incident": found})
    return IncidentOut.model_validate(found)
