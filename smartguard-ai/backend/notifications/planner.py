"""Compara o que está acontecendo com o que já foi dito, e põe na fila o que falta.

O banco é a verdade. Uma notícia perdida, ou uma hora com o serviço parado, não faz diferença: na próxima volta ele
olha de novo todos os incidentes recentes e descobre sozinho o que alguém ainda não sabe.
"""

import logging
import math
import uuid
from collections import defaultdict
from collections.abc import Collection, Sequence
from datetime import datetime, timedelta

from redis.asyncio import Redis
from sqlalchemy import Row, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.behavior.text import title
from backend.core.clock import utcnow
from backend.database.models import BehaviorEvent, Clip, Incident, Notification, Recipient
from backend.database.session import Database
from backend.notifications import outbox
from backend.notifications.decision import decide, hurries
from backend.notifications.message import Place
from backend.notifications.policy import AlertSettings, Wants, active, wants_of
from backend.risk_engine.retention import DISMISSED
from backend.system import settings as system_settings

logger = logging.getLogger(__name__)

# Até quando a fila foi planejada pela última vez.
SEEN_KEY = "sg:notifier:seen"
_RECENT, _OLDEST = timedelta(minutes=15), timedelta(hours=24)
# Um vídeo que chega muito depois do alerta já não interessa.
_VIDEO_WITHIN = timedelta(minutes=30)
# Mais do que tantos alertas atrasados viram um resumo.
_MOST_LATE, _LATE = 3, timedelta(minutes=30)
_HOUR = timedelta(hours=1)


class Planner:
    def __init__(self, db: Database, redis: Redis) -> None:
        self.db = db
        self.redis = redis

    async def plan(self, channels: Collection[str]) -> int:
        """Devolve quantas mensagens novas entraram na fila."""
        now = utcnow()
        raw = await self.redis.get(SEEN_KEY)
        seen = datetime.fromisoformat(raw) if raw else now
        since = max(now - _OLDEST, min(now - _RECENT, seen - timedelta(minutes=1)))
        created = 0
        async with self.db.session() as session:
            people = active(await session.scalars(select(Recipient).order_by(Recipient.created_at)), channels)
            if people:
                settings = await system_settings.load(session, "alerts", AlertSettings)
                place = Place.of(await system_settings.load_general(session))
                created = await self._incidents(session, people, since, now, place, settings)
        await self.redis.set(SEEN_KEY, now.isoformat())
        return created

    async def _incidents(
        self, session: AsyncSession, people: Sequence[Wants], since: datetime, now: datetime, place: Place,
        settings: AlertSettings,
    ) -> int:  # fmt: skip
        query = select(Incident).where(
            Incident.notify, Incident.review.not_in(DISMISSED), or_(Incident.open, Incident.ended_at >= since)
        )
        incidents = {row.id: row for row in await session.scalars(query.order_by(Incident.started_at))}
        if not incidents:
            return 0
        events: dict[uuid.UUID, list[BehaviorEvent]] = defaultdict(list)
        mine = select(BehaviorEvent).where(BehaviorEvent.incident_id.in_(incidents))
        for event in await session.scalars(mine.order_by(BehaviorEvent.occurred_at)):
            assert event.incident_id is not None
            events[event.incident_id].append(event)
        told: dict[tuple[uuid.UUID | None, uuid.UUID | None], list[Notification]] = defaultdict(list)
        known = select(Notification).where(Notification.kind == "incident", Notification.incident_id.in_(incidents))
        for message in await session.scalars(known):
            told[message.recipient_id, message.incident_id].append(message)
        lately = await _lately(session, now)

        created = 0
        for incident in incidents.values():
            for wants in people:
                before = told[wants.id, incident.id]
                for message in before:
                    if hurries(incident, message, now):
                        message.next_at = now
                step = decide(wants, incident, events[incident.id], before, now, place.zone, settings)
                if step is None:
                    continue
                if settings.most_per_hour and step.level != "critical":
                    if lately[wants.id] >= settings.most_per_hour:
                        # Nada é marcado: se ainda estiver acontecendo quando a hora virar, o aviso sai.
                        created += await _flood(session, wants, lately[wants.id], now)
                        continue
                    lately[wants.id] += 1
                added = await outbox.put(
                    session, wants, "incident", step.key, title=incident.title, happened_at=step.happened_at,
                    level=step.level, incident_id=incident.id, event_id=step.event_id, next_at=step.at,
                    details={"reason": step.reason},
                )  # fmt: skip
                created += added is not None
        return created

    async def videos(self, channels: Collection[str]) -> int:
        """Põe na fila o vídeo de cada alerta que já chegou, assim que o vídeo fica pronto."""
        now, created = utcnow(), 0
        query = (
            select(Notification, Recipient, BehaviorEvent)
            .join(Recipient, Recipient.id == Notification.recipient_id)
            .join(BehaviorEvent, BehaviorEvent.id == Notification.event_id)
            .join(Clip, Clip.id == BehaviorEvent.clip_id)
            .where(
                Notification.kind == "incident", Notification.status == "sent",
                Notification.sent_at > now - _VIDEO_WITHIN, Notification.channel.in_(channels),
                Recipient.enabled, Recipient.video, Clip.status == "ready",
            )
            .order_by(Notification.sent_at)
        )  # fmt: skip
        async with self.db.session() as session:
            for alert, recipient, event in await session.execute(query):
                added = await outbox.put(
                    session, wants_of(recipient), "video", f"video:{event.clip_id}", happened_at=event.occurred_at,
                    title=title(event.rule, event.zone_name, event.stage), level=alert.level,
                    incident_id=alert.incident_id, event_id=event.id, clip_id=event.clip_id, parent_id=alert.id,
                    next_at=now,
                )  # fmt: skip
                created += added is not None
        return created

    async def digest(self, channel: str) -> None:
        """Depois de muito tempo sem contato, um resumo no lugar de dezenas de alertas atrasados."""
        now = utcnow()
        late = (
            select(Notification, Incident.title, Incident.score)
            .join(Incident, Incident.id == Notification.incident_id)
            .where(
                Notification.channel == channel, Notification.kind == "incident", Notification.status == "waiting",
                Notification.happened_at < now - _LATE, Notification.created_at < now - _LATE,
            )
            .order_by(Notification.happened_at).with_for_update(of=Notification)
        )  # fmt: skip
        async with self.db.session() as session:
            waiting: dict[uuid.UUID, list[Row[tuple[Notification, str, int]]]] = defaultdict(list)
            for row in await session.execute(late):
                if row[0].recipient_id:
                    waiting[row[0].recipient_id].append(row)
            for recipient_id, rows in waiting.items():
                recipient = await session.get(Recipient, recipient_id)
                if recipient is None or len(rows) <= _MOST_LATE:
                    continue
                for message, _, _ in rows:
                    message.status, message.error = "canceled", "Reunida em um resumo, porque atrasou."
                items = [
                    {"at": message.happened_at.isoformat(), "title": name, "score": score}
                    for message, name, score in rows
                ]
                await outbox.put(
                    session, wants_of(recipient), "system", f"late:{rows[-1][0].id}", title="Alertas atrasados",
                    happened_at=rows[-1][0].happened_at, level="suspect", details={"about": "late", "items": items},
                )  # fmt: skip


async def _lately(session: AsyncSession, now: datetime) -> dict[uuid.UUID | None, int]:
    """Quantos alertas cada um recebeu, ou está para receber, na última hora."""
    query = (
        select(Notification.recipient_id, func.count())
        .where(
            Notification.kind == "incident", Notification.created_at > now - _HOUR,
            Notification.status != "canceled",
        )
        .group_by(Notification.recipient_id)
    )  # fmt: skip
    found: dict[uuid.UUID | None, int] = defaultdict(int)
    found.update({recipient_id: count for recipient_id, count in await session.execute(query)})
    return found


async def _flood(session: AsyncSession, wants: Wants, count: int, now: datetime) -> bool:
    recent = select(Notification.id).where(
        Notification.recipient_id == wants.id, Notification.key.startswith("flood:"),
        Notification.created_at > now - _HOUR,
    )  # fmt: skip
    if await session.scalar(recent.limit(1)) is not None:
        return False
    added = await outbox.put(
        session, wants, "system", f"flood:{math.floor(now.timestamp())}", title="Muitos alertas em pouco tempo",
        happened_at=now, level="attention", details={"about": "flood", "count": count},
    )  # fmt: skip
    return added is not None


async def hold(session: AsyncSession, recipient_id: uuid.UUID, until: datetime) -> None:
    """Silencia alguém até ``until``. O que é de fogo e gás continua chegando."""
    await session.execute(update(Recipient).where(Recipient.id == recipient_id).values(paused_until=until))
