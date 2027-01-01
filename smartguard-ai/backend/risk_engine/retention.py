"""Por quanto tempo um incidente e os vídeos dele ficam guardados."""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, Update, exists, false, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.clock import utcnow
from backend.database.models import BehaviorEvent, Clip, Incident
from backend.recorder import policy
from backend.risk_engine.policy import RiskPlan

# Uma pessoa olhou e disse que não era nada.
DISMISSED = ("harmless", "mistaken")


def keeps(incident: Incident, plan: RiskPlan) -> bool:
    """Grave e ainda não descartado, ou confirmado por alguém."""
    if incident.review in DISMISSED:
        return False
    return incident.review == "confirmed" or plan.keeps(incident.level)  # type: ignore[arg-type]


def is_kept() -> ColumnElement[bool]:
    return func.coalesce(Incident.keep_until > func.now(), false())


async def keep(session: AsyncSession, incident: Incident, days: int) -> None:
    """Guarda o incidente e os vídeos por mais tempo. Nunca encurta um prazo."""
    until = utcnow() + timedelta(days=days)
    incident.keep_until = max(until, incident.keep_until or until)
    videos = select(BehaviorEvent.clip_id).where(
        BehaviorEvent.incident_id == incident.id, BehaviorEvent.clip_id.is_not(None)
    )
    await session.execute(_extend(until).where(Clip.id.in_(videos)))


def _extend(until: datetime) -> Update:
    # Um dia de folga, para não gravar de novo a cada notícia.
    late = Clip.expires_at < until - timedelta(days=1)
    change = update(Clip).where(~Clip.protected, late).values(expires_at=until)
    return change.execution_options(synchronize_session=False)


async def after_review(session: AsyncSession, incident_id: uuid.UUID) -> None:
    """Estende ou devolve o prazo dos vídeos, conforme o que ficou gravado no incidente.

    Uma transação para cada vídeo. O motor pode segurar um enquanto espera por outro: com um só de cada vez, aqui
    nunca se forma uma fila em círculo.
    """
    until = await session.scalar(select(Incident.keep_until).where(Incident.id == incident_id))
    mine = select(BehaviorEvent.clip_id).where(
        BehaviorEvent.incident_id == incident_id, BehaviorEvent.clip_id.is_not(None)
    )
    videos = [*await session.scalars(mine.distinct())]
    usual = Clip.created_at + timedelta(days=(await policy.load_defaults(session)).clip_retention_days)
    # Acontecimentos próximos dividem o vídeo: ele só volta ao prazo comum se nenhum outro incidente o guarda.
    shared = exists().where(BehaviorEvent.clip_id == Clip.id, BehaviorEvent.incident_id == Incident.id, is_kept())
    change = (
        update(Clip).where(~Clip.protected, Clip.expires_at > usual, ~shared).values(expires_at=usual)
        if until is None else _extend(until)
    )  # fmt: skip
    await session.commit()
    for clip_id in videos:
        await session.execute(change.where(Clip.id == clip_id).execution_options(synchronize_session=False))
        await session.commit()
