"""Quem recebe alertas, o que cada um escolheu e tudo o que foi enviado."""

import re
import uuid
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import Field, StringConstraints, field_validator, model_validator
from sqlalchemy import select, tuple_, update
from sqlalchemy.exc import IntegrityError

from backend.api.deps import Bus, ClientIp, DbSession, Principal, require
from backend.api.errors import ApiError, not_found
from backend.api.routers.behavior import read_cursor
from backend.api.schemas import Input, Output, Page
from backend.auth import audit
from backend.auth.permissions import Permission
from backend.behavior.registry import OCCURRENCES
from backend.core.clock import utcnow
from backend.database.models import Camera, Notification, Recipient
from backend.notifications import outbox, policy, state
from backend.notifications.catalog import TOPICS, Channel, Topic
from backend.risk_engine.levels import Level
from backend.zones.schedule import Schedules

router = APIRouter(prefix="/api/v1/notifications", tags=["alertas"])
Manager = Annotated[Principal, Depends(require(Permission.ALERTS_MANAGE))]
PersonName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Status = Literal["waiting", "sending", "sent", "failed", "canceled"]
# Mudar isto vale daqui para a frente: o que já acabou não é enviado por causa da mudança.
_RULES = ("address", "enabled", "min_level", "off", "camera_ids", "schedules", "always_critical")
_EXAMPLE = "+55 11 99999-0000"


def phone(value: str) -> str:
    """Um número de telefone só com algarismos, começando pelo código do país."""
    text = value.strip()
    digits = re.sub(r"[\s().+-]", "", text)
    if not digits.isascii() or not digits.isdecimal():
        raise ValueError(f"Use só números. Exemplo: {_EXAMPLE}")
    abroad = text.startswith(("+", "00"))  # quem escreve assim já pôs o país
    digits = digits.removeprefix("00")
    if digits.startswith("0") or (len(digits) < 12 and not abroad):
        raise ValueError(f"Comece pelo código do país, que no Brasil é 55. Exemplo: {_EXAMPLE}")
    if not 8 <= len(digits) <= 15:
        raise ValueError(f"Número incompleto ou inválido. Exemplo: {_EXAMPLE}")
    return digits


class RecipientIn(Input):
    name: PersonName
    channel: Channel
    # Número da conversa no Telegram, ou o telefone com o código do país.
    address: str = Field(min_length=1, max_length=40)
    enabled: bool = True
    min_level: Level = "suspect"
    # Tipos de acontecimento que não interessam.
    off: tuple[str, ...] = ()
    # Vazio quer dizer todas, mesmo as que forem cadastradas depois.
    camera_ids: tuple[UUID, ...] = Field(default=(), max_length=1000)
    schedules: Schedules = ()
    always_critical: bool = True
    system: tuple[Topic, ...] = tuple(TOPICS)
    photo: bool = True
    video: bool = True
    can_answer: bool = False

    @field_validator("off")
    @classmethod
    def _known(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if unknown := set(value) - OCCURRENCES.keys():
            raise ValueError(f"Tipo de acontecimento desconhecido: {min(unknown)}.")
        return tuple(sorted(set(value)))

    @field_validator("camera_ids", "system")
    @classmethod
    def _once(cls, value: tuple[Any, ...]) -> tuple[Any, ...]:
        return tuple(dict.fromkeys(value))

    @model_validator(mode="after")
    def _reachable(self) -> "RecipientIn":
        if self.channel == "whatsapp":
            self.can_answer = False  # a resposta só chegaria a um servidor com endereço público na internet
        return self


class RecipientOut(Output):
    id: UUID
    name: str
    channel: Channel
    address: str
    enabled: bool
    min_level: Level
    off: list[str]
    camera_ids: list[UUID]
    schedules: Schedules
    always_critical: bool
    system: list[str]
    photo: bool
    video: bool
    can_answer: bool
    paused_until: datetime | None
    problem: str | None
    # A última mensagem que saiu para esta pessoa.
    last_sent_at: datetime | None = None


def _address(body: RecipientIn) -> str:
    try:
        if body.channel == "whatsapp":
            return phone(body.address)
        if re.fullmatch(r"-?[1-9]\d{0,19}", text := body.address.strip()):
            return text
        raise ValueError("O número da conversa só tem algarismos. O de um grupo começa com um traço.")
    except ValueError as exc:
        raise ApiError(422, "invalid", str(exc), fields={"address": str(exc)}) from None


async def _values(session: DbSession, body: RecipientIn) -> dict[str, Any]:
    values = {**body.model_dump(mode="json"), "address": _address(body), "camera_ids": [*body.camera_ids]}
    if body.camera_ids:
        known = {*await session.scalars(select(Camera.id).where(Camera.id.in_(body.camera_ids)))}
        if len(known) < len(body.camera_ids):
            message = "Uma das câmeras escolhidas não existe mais. Abra de novo para atualizar a lista."
            raise ApiError(422, "invalid", message, fields={"camera_ids": message})
    return values


async def _last_sent(session: DbSession, *recipients: UUID) -> dict[UUID, datetime]:
    """A busca é por pessoa: o registro tem muitas mensagens de cada uma."""
    found = {}
    for recipient_id in recipients:
        query = (
            select(Notification.sent_at)
            .where(Notification.recipient_id == recipient_id, Notification.sent_at.is_not(None))
            .order_by(Notification.created_at.desc())
        )
        if at := await session.scalar(query.limit(1)):
            found[recipient_id] = at
    return found


async def _out(session: DbSession, *recipients: Recipient) -> list[RecipientOut]:
    sent = await _last_sent(session, *(recipient.id for recipient in recipients))
    shown = [RecipientOut.model_validate(recipient) for recipient in recipients]
    return [item.model_copy(update={"last_sent_at": sent.get(item.id)}) for item in shown]


async def _get(session: DbSession, recipient_id: UUID) -> Recipient:
    recipient = await session.get(Recipient, recipient_id)
    if recipient is None:
        raise not_found("Destinatário")
    return recipient


async def _flush(session: DbSession, recipient: Recipient) -> None:
    channel, address = recipient.channel, recipient.address
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        query = select(Recipient.name).where(Recipient.channel == channel, Recipient.address == address)
        message = f"Já está no cadastro como “{await session.scalar(query)}”."
        raise ApiError(409, "duplicate", message, fields={"address": message}) from None


@router.get("/recipients")
async def list_recipients(_: Manager, session: DbSession) -> list[RecipientOut]:
    return await _out(session, *await session.scalars(select(Recipient).order_by(Recipient.name, Recipient.id)))


@router.post("/recipients", status_code=201)
async def add_recipient(
    body: RecipientIn, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp
) -> RecipientOut:
    recipient = Recipient(**await _values(session, body), since=utcnow())
    session.add(recipient)
    await _flush(session, recipient)
    audit.record(
        session, "recipient.created", user=principal.user, entity="recipient", entity_id=recipient.id, ip=ip,
        details={"name": recipient.name, "channel": recipient.channel},
    )  # fmt: skip
    (found,) = await _out(session, recipient)
    await session.commit()
    await bus.publish("notification.recipient", {"id": found.id})
    return found


@router.put("/recipients/{recipient_id}")
async def change_recipient(
    recipient_id: UUID, body: RecipientIn, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp
) -> RecipientOut:
    recipient = await _get(session, recipient_id)
    values = await _values(session, body)
    changed = [key for key, value in values.items() if getattr(recipient, key) != value]
    for key in changed:
        setattr(recipient, key, values[key])
    if {*_RULES, "channel"} & {*changed}:
        recipient.since = utcnow()
    if {"address", "channel", "enabled"} & {*changed}:
        recipient.problem = None
    await _flush(session, recipient)
    audit.record(
        session, "recipient.updated", user=principal.user, entity="recipient", entity_id=recipient.id, ip=ip,
        details={"name": recipient.name, "changed": changed},
    )  # fmt: skip
    (found,) = await _out(session, recipient)
    await session.commit()
    await bus.publish("notification.recipient", {"id": recipient_id})
    return found


@router.delete("/recipients/{recipient_id}", status_code=204)
async def remove_recipient(
    recipient_id: UUID, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp
) -> None:
    """O registro do que foi enviado continua, com o nome."""
    recipient = await _get(session, recipient_id)
    await session.execute(
        update(Notification)
        .where(Notification.recipient_id == recipient_id, Notification.status == "waiting")
        .values(status="canceled", error="O destinatário foi excluído.")
    )
    audit.record(
        session, "recipient.deleted", user=principal.user, entity="recipient", entity_id=recipient_id, ip=ip,
        details={"name": recipient.name, "channel": recipient.channel},
    )  # fmt: skip
    await session.delete(recipient)
    await session.commit()
    await bus.publish("notification.recipient", {"id": recipient_id})


class PauseIn(Input):
    # Zero volta a receber.
    minutes: int = Field(ge=0, le=7 * 24 * 60)


@router.put("/recipients/{recipient_id}/pause")
async def pause_recipient(
    recipient_id: UUID, body: PauseIn, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp
) -> RecipientOut:
    """Silencia por um tempo. Fogo, fumaça e gás continuam avisando."""
    recipient = await _get(session, recipient_id)
    recipient.paused_until = utcnow() + timedelta(minutes=body.minutes) if body.minutes else None
    audit.record(
        session, "recipient.paused", user=principal.user, entity="recipient", entity_id=recipient_id, ip=ip,
        details={
            "name": recipient.name, "until": recipient.paused_until.isoformat() if recipient.paused_until else None,
        },
    )  # fmt: skip
    (found,) = await _out(session, recipient)
    await session.commit()
    await bus.publish("notification.recipient", {"id": recipient_id})
    return found


# ---------------------------------------------------------------- mensagens


class NotificationOut(Output):
    id: UUID
    recipient_id: UUID | None
    recipient_name: str
    channel: Channel
    kind: Literal["incident", "video", "system", "test"]
    level: Level
    title: str
    # O texto como foi enviado. Nulo enquanto espera: ele é escrito na hora do envio.
    body: str | None
    happened_at: datetime
    incident_id: UUID | None
    status: Status
    attempts: int
    next_at: datetime
    error: str | None
    created_at: datetime
    sent_at: datetime | None
    media: str | None
    is_simulation: bool


@router.get("")
async def list_notifications(
    _: Manager,
    session: DbSession,
    recipient_id: UUID | None = None,
    incident_id: UUID | None = None,
    channel: Channel | None = None,
    status: Annotated[list[Status] | None, Query(max_length=5)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    cursor: Annotated[str | None, Query(max_length=80)] = None,
) -> Page[NotificationOut]:
    query = select(Notification).order_by(Notification.created_at.desc(), Notification.id.desc())
    for column, value in (
        (Notification.recipient_id, recipient_id), (Notification.incident_id, incident_id),
        (Notification.channel, channel),
    ):  # fmt: skip
        if value is not None:
            query = query.where(column == value)
    if status:
        query = query.where(Notification.status.in_(status))
    if cursor:
        query = query.where(tuple_(Notification.created_at, Notification.id) < read_cursor(cursor))
    rows = [*await session.scalars(query.limit(limit + 1))]
    last = rows[limit - 1] if len(rows) > limit else None
    return Page(
        items=[NotificationOut.model_validate(row) for row in rows[:limit]],
        next=f"{last.created_at.isoformat()}_{last.id}" if last else None,
    )


@router.post("/recipients/{recipient_id}/test", status_code=202)
async def test_recipient(
    recipient_id: UUID, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp
) -> NotificationOut:
    """Envia uma mensagem de teste. O resultado aparece no registro, em segundos."""
    recipient = await _get(session, recipient_id)
    number = await outbox.put(
        session, policy.wants_of(recipient), "test", f"test:{uuid.uuid4()}", title="Mensagem de teste",
        happened_at=utcnow(), level="suspect",
    )  # fmt: skip
    audit.record(
        session, "recipient.tested", user=principal.user, entity="recipient", entity_id=recipient_id, ip=ip,
        details={"name": recipient.name},
    )  # fmt: skip
    found = NotificationOut.model_validate(await session.get(Notification, number))
    await session.commit()
    await bus.publish(state.QUEUED, {"id": found.id})
    return found


@router.post("/{notification_id}/retry", status_code=202)
async def retry(notification_id: UUID, _: Manager, session: DbSession, bus: Bus) -> NotificationOut:
    """Volta para a fila o que não saiu."""
    row = await session.get(Notification, notification_id, with_for_update=True)
    if row is None:
        raise not_found("Mensagem")
    if row.status != "failed":
        raise ApiError(409, "not_failed", "Esta mensagem não falhou.")
    if row.recipient_id is None:
        raise ApiError(409, "no_recipient", "Quem receberia esta mensagem foi excluído.")
    # Conta como uma mensagem nova: as que esperam há mais de um dia saem da fila.
    now = utcnow()
    row.status, row.error, row.attempts = cast(Status, "waiting"), None, 0
    row.created_at = row.next_at = now
    found = NotificationOut.model_validate(row)
    await session.commit()
    await bus.publish(state.QUEUED, {"id": notification_id})
    await bus.publish(state.CHANGED, {"id": notification_id, "incident_id": found.incident_id})
    return found
