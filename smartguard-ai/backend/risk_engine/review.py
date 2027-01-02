"""O que uma pessoa concluiu sobre um incidente, no painel ou pelo celular."""

import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from backend.auth import audit
from backend.core.bus import EventBus
from backend.core.clock import utcnow
from backend.database.models import Incident, User
from backend.risk_engine import retention
from backend.risk_engine.incidents import leads_of
from backend.risk_engine.policy import RiskPlan, RiskSettings
from backend.risk_engine.view import UPDATED, summary
from backend.system import settings as system_settings

Review = Literal["pending", "confirmed", "harmless", "mistaken"]


@dataclass(frozen=True, slots=True)
class Reviewer:
    """Quem concluiu. Quem responde pelo celular não tem conta no painel."""

    name: str
    user: User | None = None
    ip: str | None = None


async def review(
    session: AsyncSession,
    bus: EventBus,
    incident: Incident,
    conclusion: Review,
    note: str | None,
    reviewer: Reviewer,
) -> dict[str, Any]:
    """Grava, ajusta o prazo dos vídeos e avisa todos. ``pending`` volta atrás.

    Quem chama já tem o incidente só para si, com ``with_for_update``. A transação é confirmada aqui.
    """
    settings = await system_settings.load(session, "risk", RiskSettings)
    incident.review, incident.note = conclusion, note
    undone = conclusion == "pending"
    incident.reviewed_by = None if undone or reviewer.user is None else reviewer.user.id
    incident.reviewer = None if undone else reviewer.name
    incident.reviewed_at = None if undone else utcnow()
    kept = retention.keeps(incident, RiskPlan(settings))
    incident.keep_until = utcnow() + timedelta(days=settings.keep_days) if kept else None
    audit.record(
        session, "incident.reviewed", user=reviewer.user, username=reviewer.name if reviewer.user is None else None,
        entity="incident", entity_id=incident.id, ip=reviewer.ip,
        details={"name": incident.title, "review": conclusion, "from": incident.started_at.isoformat()},
    )  # fmt: skip
    incident_id: uuid.UUID = incident.id
    found = summary(incident, (await leads_of(session, [incident])).get(incident.lead_id))
    # Antes dos vídeos: o motor pode estar com um deles, à espera deste incidente.
    await session.commit()
    await retention.after_review(session, incident_id)
    await bus.publish(UPDATED, {"news": "review", "incident": found})
    return found
