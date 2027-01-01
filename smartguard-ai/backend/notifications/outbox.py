"""A fila de mensagens, na tabela ``notifications``.

Cada linha é retirada com um prazo. Se o serviço cair no meio de um envio, ela volta para a fila: uma mensagem pode,
em uma queda bem naquele instante, chegar duas vezes, mas nunca se perde.
"""

import random
import uuid
from collections.abc import Collection
from datetime import datetime, timedelta
from typing import Any, Literal

from sqlalchemy import ColumnElement, and_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.bus import EventBus
from backend.core.clock import utcnow
from backend.database.models import Notification, Recipient
from backend.database.session import Database
from backend.notifications.catalog import CHANNELS, Channel
from backend.notifications.policy import Wants
from backend.notifications.state import CHANGED

Kind = Literal["incident", "video", "system", "test"]

# Um vídeo em uma internet lenta leva minutos para subir.
_LEASE = timedelta(minutes=10)
# Depois disto, um alerta não serve para mais nada.
EXPIRES = timedelta(hours=24)
_FIRST_WAIT, _LONGEST_WAIT = 5.0, 1800.0
_MOST_ATTEMPTS = 20
_BATCH = 2000


async def put(
    session: AsyncSession,
    wants: Wants,
    kind: Kind,
    key: str,
    *,
    title: str,
    happened_at: datetime,
    **values: Any,
) -> uuid.UUID | None:
    """Põe uma mensagem na fila. Nada acontece se esta pessoa já tem uma com a mesma chave."""
    statement = insert(Notification).values(
        recipient_id=wants.id, recipient_name=wants.name, channel=wants.channel, kind=kind, key=key,
        title=title[:160], happened_at=happened_at, **{"next_at": utcnow(), **values},
    )  # fmt: skip
    once = statement.on_conflict_do_nothing(index_elements=["recipient_id", "key"])
    return await session.scalar(once.returning(Notification.id))


class Outbox:
    def __init__(self, db: Database, bus: EventBus) -> None:
        self.db = db
        self.bus = bus

    async def recover(self) -> None:
        """Ao ligar: o que estava sendo enviado por um processo que não existe mais volta para a fila."""
        async with self.db.session() as session:
            await session.execute(
                update(Notification)
                .where(Notification.status == "sending")
                .values(status="waiting", lease_until=None)
            )

    async def take(
        self, channel: Channel, *, videos: bool, most: int, busy: Collection[uuid.UUID]
    ) -> list[Notification]:
        """As próximas da vez, com o que é crítico na frente. ``busy`` são os destinatários já sendo atendidos."""
        now = utcnow()
        due = or_(
            and_(Notification.status == "waiting", Notification.next_at <= now),
            and_(Notification.status == "sending", Notification.lease_until < now),
        )
        query = (
            select(Notification)
            .where(Notification.channel == channel, _lane(videos), due, Notification.recipient_id.is_not(None))
            .order_by(Notification.level != "critical", Notification.next_at, Notification.created_at)
            .limit(most * 4).with_for_update(skip_locked=True)
        )  # fmt: skip
        if busy:
            query = query.where(Notification.recipient_id.not_in(busy))
        taken: dict[uuid.UUID, Notification] = {}
        async with self.db.session() as session:
            for row in await session.scalars(query):
                # Uma por pessoa: a ordem do que cada uma recebe não muda.
                if row.recipient_id is None or row.recipient_id in taken or len(taken) >= most:
                    continue
                row.status, row.attempts, row.lease_until = "sending", row.attempts + 1, now + _LEASE
                taken[row.recipient_id] = row
        return [*taken.values()]

    async def next_due(self, channel: Channel) -> datetime | None:
        query = select(func.min(Notification.next_at)).where(
            Notification.channel == channel, Notification.status == "waiting"
        )
        async with self.db.session() as session:
            return await session.scalar(query)

    async def change(self, row: Notification, **values: Any) -> bool:
        """Grava o que houve com uma mensagem retirada por ``take`` e conta ao painel."""
        async with self.db.session() as session:
            result = await session.execute(
                update(Notification)
                .where(Notification.id == row.id, Notification.status == "sending")
                .values(lease_until=None, **values)
            )
        for key, value in values.items():
            setattr(row, key, value)
        await self.tell(row)
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def tell(self, row: Notification) -> None:
        await self.bus.publish(
            CHANGED,
            {
                "id": row.id, "recipient_id": row.recipient_id, "incident_id": row.incident_id, "kind": row.kind,
                "status": row.status, "error": row.error,
            },
        )  # fmt: skip

    async def back(self, row: Notification, *, seconds: float = 0) -> None:
        """Volta para a fila sem contar como tentativa: o problema não é dela."""
        values = {"status": "waiting", "attempts": row.attempts - 1}
        await self.change(row, **values, next_at=utcnow() + timedelta(seconds=seconds))

    async def retry(self, row: Notification, error: str, *, after: float | None = None) -> None:
        """Tenta de novo mais tarde, cada vez com mais espera, até desistir."""
        if row.attempts >= _MOST_ATTEMPTS or utcnow() - row.created_at > EXPIRES:
            await self.fail(row, error)
            return
        wait = after or min(_FIRST_WAIT * 2 ** (row.attempts - 1), _LONGEST_WAIT)
        wait *= random.uniform(1, 1.3)  # noqa: S311
        await self.change(row, status="waiting", error=error, next_at=utcnow() + timedelta(seconds=wait))

    async def fail(self, row: Notification, error: str) -> None:
        await self.change(row, status="failed", error=error[:300])

    async def cancel(self, row: Notification, why: str) -> None:
        await self.change(row, status="canceled", error=why[:300])

    async def give_up(self, working: Collection[str]) -> None:
        """Encerra o que perdeu o sentido: esperou demais, ou é de um canal que foi desligado."""
        waiting = Notification.status == "waiting"
        old = Notification.created_at < utcnow() - EXPIRES
        late = "Passou de um dia sem conseguir enviar."
        changes: list[tuple[ColumnElement[bool], dict[str, Any]]] = [(old, {"status": "failed", "error": late})]
        changes += [
            (Notification.channel == channel, {"status": "canceled", "error": f"O {label} foi desligado."})
            for channel, label in CHANNELS.items()
            if channel not in working
        ]
        async with self.db.session() as session:
            for condition, values in changes:
                await session.execute(update(Notification).where(waiting, condition).values(**values))

    async def expire(self, days: int) -> int:
        """Apaga o registro antigo, em partes."""
        old = Notification.created_at < utcnow() - timedelta(days=days)
        removed = 0
        while True:
            batch = select(Notification.id).where(old, Notification.status.not_in(("waiting", "sending")))
            async with self.db.session() as session:
                result = await session.execute(delete(Notification).where(Notification.id.in_(batch.limit(_BATCH))))
            removed += result.rowcount  # type: ignore[attr-defined]
            if result.rowcount < _BATCH:  # type: ignore[attr-defined]
                return removed


def _lane(videos: bool) -> ColumnElement[bool]:
    return Notification.kind == "video" if videos else Notification.kind != "video"


async def set_problem(db: Database, recipient_id: uuid.UUID | None, problem: str | None) -> bool:
    """Diz no cadastro por que as mensagens não chegam a alguém. Devolve se mudou."""
    async with db.session() as session:
        result = await session.execute(
            update(Recipient)
            .where(Recipient.id == recipient_id, Recipient.problem.is_distinct_from(problem))
            .values(problem=problem)
        )
    return bool(result.rowcount)  # type: ignore[attr-defined]
