"""Junta acontecimentos em incidentes e mantém a nota de cada um.

Roda dentro da transação que grava os acontecimentos: fica tudo, ou nada. A nota é sempre refeita a partir do que
está no banco. Por isso, processar de novo os últimos segundos depois de uma queda não soma nada duas vezes.
"""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import ColumnElement, and_, exists, or_, select, true, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.behavior.registry import OCCURRENCES
from backend.behavior.text import title
from backend.database.models import BehaviorEvent, Incident, RiskChange
from backend.risk_engine import retention
from backend.risk_engine.assessment import (
    RESTRICTED_RULES,
    RESTRICTED_ZONES,
    THEMES,
    Assessment,
    Fact,
    Theme,
    assess,
    theme_of,
)
from backend.risk_engine.levels import LEVELS
from backend.risk_engine.policy import RiskPlan
from backend.risk_engine.retention import DISMISSED, keeps
from backend.risk_engine.text import heading

# Em um lugar movimentado sempre há algo novo. Passado isto, começa outro incidente. Um fogo não tem limite.
_LONGEST = timedelta(hours=1)

# Novo, mudou de nota ou de nome, ganhou um acontecimento, terminou, ou foi revisado por alguém.
News = Literal["new", "score", "update", "end", "review"]
_RANK: dict[News, int] = {"new": 2, "score": 1, "update": 0}


@dataclass(frozen=True, slots=True)
class IncidentNews:
    incident: Incident
    news: News
    lead: BehaviorEvent | None


@dataclass(frozen=True, slots=True)
class Entry:
    """Um acontecimento que acabou de ser gravado. ``changed``: é novo, ou ficou mais certo ou mais grave."""

    event: BehaviorEvent
    created: bool
    changed: bool


def _facts(events: Sequence[BehaviorEvent]) -> list[Fact]:
    # O que está em andamento vai até agora. No banco, a duração só é atualizada de tempos em tempos.
    latest = max(event.ended_at for event in events)
    return [
        Fact(
            id=event.id, rule=event.rule, stage=event.stage, level=event.level,  # type: ignore[arg-type]
            at=event.occurred_at, started=event.started_at, ended=latest if event.active else event.ended_at,
            kind=event.kind, person=event.person_id or event.track_id, camera_id=event.camera_id,
            camera=event.camera_name, sensor=event.sensor_name, zone=event.zone_name, zone_kind=event.zone_kind,
        )
        for event in events if event.rule in OCCURRENCES
    ]  # fmt: skip


def _sources(events: Iterable[BehaviorEvent]) -> list[dict[str, str | None]]:
    """Câmeras e sensores que perceberam, na ordem em que apareceram."""
    found = {}
    for event in events:
        kind, source, name = "camera", event.camera_id, event.camera_name
        if event.sensor_name:
            kind, source, name = "sensor", event.sensor_id, event.sensor_name
        found.setdefault((kind, name), {"kind": kind, "id": str(source) if source else None, "name": name})
    return [*found.values()]


@dataclass(slots=True)
class IncidentBook:
    plan: RiskPlan = field(default_factory=RiskPlan)
    # Entre o que a câmera vê e o que um sensor do mesmo lugar marca podem passar alguns minutos.
    environment_gap: timedelta = timedelta(minutes=10)

    def gap(self, theme: Theme) -> timedelta:
        own = timedelta(minutes=self.plan.settings.gap_minutes)
        return own if theme == "people" else max(own, self.environment_gap)

    async def follow(self, session: AsyncSession, entries: Iterable[Entry]) -> list[IncidentNews]:
        """Coloca cada acontecimento em um incidente e refaz a nota. Devolve uma notícia por incidente."""
        found: dict[uuid.UUID, IncidentNews] = {}
        for entry in sorted(entries, key=lambda entry: (entry.event.occurred_at, entry.event.id)):
            event = entry.event
            if event.rule not in OCCURRENCES:
                continue
            attached = event.incident_id is None
            if event.incident_id is None:
                event.incident_id = await self._near(session, event)
            if event.incident_id is None:
                if not self.plan.weight(event.rule):
                    continue
                event.incident_id = await _open(session, event)
            await session.flush()
            incident = await session.get_one(
                Incident, event.incident_id, with_for_update=True, populate_existing=True
            )
            if not (attached or entry.changed):
                # Só durou mais um pouco, ou acabou.
                incident.ended_at = max(incident.ended_at, event.ended_at)
                incident.open = incident.open or event.active
                continue
            news = await self._reassess(session, incident, event, created=entry.created)
            earlier = found.get(incident.id)
            if earlier and _RANK[earlier.news] > _RANK[news.news]:
                news = replace(news, news=earlier.news)
            found[incident.id] = news
        return [*found.values()]

    async def _near(self, session: AsyncSession, event: BehaviorEvent) -> uuid.UUID | None:
        """O incidente em que este acontecimento se encaixa: o da mesma pessoa ou, sem ele, o do mesmo lugar."""
        theme, other = theme_of(event.rule), BehaviorEvent
        gap, inside = self.gap(theme), other.incident_id == Incident.id
        places: list[ColumnElement[bool]] = []
        if event.camera_id:
            places.append(other.camera_id == event.camera_id)
        if event.sensor_id:
            places.append(other.sensor_id == event.sensor_id)
        if event.environment_id:
            # Câmeras diferentes do mesmo ambiente: só onde ninguém deveria estar, ou quando é fogo ou água.
            restricted = or_(other.zone_kind.in_(RESTRICTED_ZONES), other.rule.in_(RESTRICTED_RULES))
            if theme != "people":
                places.append(other.environment_id == event.environment_id)
            elif event.zone_kind in RESTRICTED_ZONES or event.rule in RESTRICTED_RULES:
                places.append(and_(other.environment_id == event.environment_id, restricted))
        here = and_(
            exists().where(inside, or_(*places)), Incident.review.not_in(DISMISSED),
            Incident.started_at > event.occurred_at - _LONGEST if theme == "people" else true(),
        )  # fmt: skip
        query = select(Incident.id).where(
            Incident.theme == theme, Incident.ended_at >= event.started_at - gap,
            Incident.started_at <= event.ended_at + gap,
        )  # fmt: skip
        if person := event.person_id or event.track_id:
            same = exists().where(inside, or_(other.person_id == person, other.track_id == person))
            query = query.where(or_(same, here)).order_by(same.desc())
        else:
            query = query.where(here)
        query = query.order_by(Incident.ended_at.desc(), Incident.id.desc()).limit(1)
        return await session.scalar(query.with_for_update())

    async def _reassess(
        self, session: AsyncSession, incident: Incident, event: BehaviorEvent, *, created: bool
    ) -> IncidentNews:
        mine = select(BehaviorEvent).where(BehaviorEvent.incident_id == incident.id)
        events = [*await session.scalars(mine.order_by(BehaviorEvent.occurred_at, BehaviorEvent.id))]
        found = assess(_facts(events), self.plan)
        lead = next(event for event in events if event.id == found.lead.id)
        new = incident.events == 0
        before = (incident.score, incident.title, incident.stage)
        if incident.review in DISMISSED and LEVELS.index(found.level) > LEVELS.index(incident.level):  # type: ignore[arg-type]
            # Alguém disse que não era nada, e depois disso piorou: precisa ser visto de novo.
            incident.review = "pending"
        if new or incident.score != found.score:
            moment = event.occurred_at if created else event.ended_at
            change = RiskChange(
                incident_id=incident.id, at=moment, score=found.score, level=found.level, cause=event.rule
            )
            session.add(change)
        _describe(incident, events, found, lead)
        if keeps(incident, self.plan):
            await retention.keep(session, incident, self.plan.settings.keep_days)
        await session.flush()
        changed = before != (incident.score, incident.title, incident.stage)
        return IncidentNews(incident, "new" if new else "score" if changed else "update", lead)

    async def close(self, session: AsyncSession, now: datetime) -> list[IncidentNews]:
        """Termina os incidentes em que nada mais acontece."""
        going_on = exists().where(BehaviorEvent.incident_id == Incident.id, BehaviorEvent.active)
        quiet = or_(*(and_(Incident.theme == name, Incident.ended_at < now - self.gap(name)) for name in THEMES))
        over = update(Incident).where(Incident.open, quiet, ~going_on).values(open=False).returning(Incident)
        closed = [*await session.scalars(over)]
        leads = await leads_of(session, closed)
        return [IncidentNews(incident, "end", leads.get(incident.lead_id)) for incident in closed]


async def _open(session: AsyncSession, event: BehaviorEvent) -> uuid.UUID:
    incident = Incident(
        theme=theme_of(event.rule), title="", started_at=event.started_at, ended_at=event.ended_at,
        score=0, level="info", stage=event.stage, open=True, events=0, review="pending",
    )  # fmt: skip
    session.add(incident)
    await session.flush()
    return incident.id


def _describe(incident: Incident, events: list[BehaviorEvent], found: Assessment, lead: BehaviorEvent) -> None:
    incident.score, incident.level, incident.stage = found.score, found.level, found.stage
    incident.reasons = [reason.dump() for reason in found.reasons]
    incident.title = heading(found, title(lead.rule, lead.zone_name, lead.stage))[:160]
    incident.lead_id, incident.events = lead.id, len(events)
    incident.started_at = min(event.started_at for event in events)
    incident.ended_at = max(event.ended_at for event in events)
    incident.open = True
    incident.notify = any(event.notify for event in events)
    incident.camera_ids = [*dict.fromkeys(event.camera_id for event in events if event.camera_id)]
    incident.sources = _sources(events)
    places = (event.environment_name for event in (lead, *events) if event.environment_name)
    incident.environment_name = next(places, None)
    incident.is_simulation = any(event.is_simulation for event in events)


async def leads_of(session: AsyncSession, incidents: Iterable[Incident]) -> dict[uuid.UUID | None, BehaviorEvent]:
    """O acontecimento que dá nome e foto a cada incidente."""
    wanted = [incident.lead_id for incident in incidents if incident.lead_id]
    if not wanted:
        return {}
    found = await session.scalars(select(BehaviorEvent).where(BehaviorEvent.id.in_(wanted)))
    return {event.id: event for event in found}
