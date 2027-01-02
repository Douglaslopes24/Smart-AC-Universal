"""Os aplicativos por onde os alertas saem: o robô do Telegram e o número do WhatsApp Business."""

import json
import re
import secrets
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import Field, SecretStr, StringConstraints
from sqlalchemy import select

from backend.api.deps import Bus, ClientIp, DbSession, Principal, require
from backend.api.errors import ApiError
from backend.api.schemas import Input, Output
from backend.auth import audit
from backend.auth.permissions import Permission
from backend.core.crypto import encrypt
from backend.database.models import Integration, Recipient
from backend.notifications import state
from backend.notifications.catalog import CHANNELS, Channel
from backend.notifications.whatsapp import LANGUAGE, TEMPLATES

router = APIRouter(prefix="/api/v1", tags=["canais de alerta"])
Owner = Annotated[Principal, Depends(require(Permission.SETTINGS_MANAGE))]
Manager = Annotated[Principal, Depends(require(Permission.ALERTS_MANAGE))]
# Os números que o painel da Meta mostra para o telefone e para a conta.
MetaNumber = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\d{5,25}$")]
_BOT_TOKEN = re.compile(r"\d{5,20}:[\w-]{30,}")


class ChannelStatus(Output):
    state: Literal["off", "connecting", "online", "error", "unknown"]
    detail: str | None
    since: datetime | None
    # As mensagens vão para um servidor de testes.
    simulation: bool
    # Quem é o robô ou o número, como o aplicativo respondeu.
    info: dict[str, Any]


class ChannelOut(Output):
    channel: Channel
    label: str
    enabled: bool
    has_token: bool
    status: ChannelStatus


class TelegramIn(Input):
    enabled: bool = True
    # Sem token, vale o que está salvo.
    token: SecretStr | None = Field(default=None, max_length=200)


class WhatsAppIn(Input):
    enabled: bool = True
    phone_id: MetaNumber
    account_id: MetaNumber
    token: SecretStr | None = Field(default=None, max_length=1024)


class WhatsAppOut(ChannelOut):
    phone_id: str
    account_id: str


async def _status(bus: Bus, channel: str, saved: Integration | None) -> ChannelStatus:
    raw = await bus.redis.get(state.status_key(channel))
    found = json.loads(raw) if raw else state.UNKNOWN
    if saved is None or not saved.enabled:
        found = {**state.UNKNOWN, "state": "off", "simulation": found["simulation"]}
    return ChannelStatus(**found)


async def _channel(session: DbSession, bus: Bus, channel: Channel) -> ChannelOut:
    saved = await session.get(Integration, channel)
    return ChannelOut(
        channel=channel, label=CHANNELS[channel], enabled=bool(saved and saved.enabled),
        has_token=bool(saved and saved.secret_encrypted), status=await _status(bus, channel, saved),
    )  # fmt: skip


async def _save(
    channel: Channel, token: SecretStr | None, config: dict[str, Any], principal: Principal, session: DbSession,
    bus: Bus, ip: str | None, *, enabled: bool,
) -> None:  # fmt: skip
    """O token entra cifrado e nunca mais sai pela API. Quem testa a conexão é o serviço ``notifier``."""
    saved = await session.get(Integration, channel)
    secret = token.get_secret_value().strip() if token else ""
    if not secret and not (saved and saved.secret_encrypted):
        raise ApiError(422, "invalid", "Falta o token.", fields={"token": "Cole o token."})
    if saved is None:
        saved = Integration(key=channel)
        session.add(saved)
    saved.enabled, saved.config, saved.updated_by = enabled, config, principal.user.id
    if secret:
        saved.secret_encrypted = encrypt(secret, channel)
    audit.record(
        session, "integration.updated", user=principal.user, entity="integration", entity_id=channel, ip=ip,
        details={"enabled": enabled, **config, "token": bool(secret)},
    )  # fmt: skip
    await session.commit()
    await bus.publish("integration.changed", {"key": channel})


@router.get("/notifications/channels")
async def channels(_: Manager, session: DbSession, bus: Bus) -> list[ChannelOut]:
    return [await _channel(session, bus, channel) for channel in CHANNELS]


@router.delete("/integrations/{channel}", status_code=204)
async def forget(channel: Channel, principal: Owner, session: DbSession, bus: Bus, ip: ClientIp) -> None:
    """Apaga o token. Quem recebe continua no cadastro, e volta a receber se o canal for ligado de novo."""
    saved = await session.get(Integration, channel)
    if saved is None:
        return
    await session.delete(saved)
    audit.record(
        session, "integration.deleted", user=principal.user, entity="integration", entity_id=channel, ip=ip
    )  # fmt: skip
    await session.commit()
    await bus.publish("integration.changed", {"key": channel})


# ---------------------------------------------------------------- Telegram


@router.get("/integrations/telegram")
async def read_telegram(_: Owner, session: DbSession, bus: Bus) -> ChannelOut:
    return await _channel(session, bus, "telegram")


@router.put("/integrations/telegram")
async def save_telegram(
    body: TelegramIn, principal: Owner, session: DbSession, bus: Bus, ip: ClientIp
) -> ChannelOut:
    if body.token and not _BOT_TOKEN.fullmatch(body.token.get_secret_value().strip()):
        message = "O token tem um número, dois-pontos e uma sequência de letras. Copie inteiro no @BotFather."
        raise ApiError(422, "invalid", message, fields={"token": message})
    await _save("telegram", body.token, {}, principal, session, bus, ip, enabled=body.enabled)
    return await _channel(session, bus, "telegram")


class InviteOut(Output):
    """Endereços que abrem o robô já dizendo quem chegou por este painel."""

    person: str
    group: str


@router.post("/integrations/telegram/invite")
async def invite(_: Manager, session: DbSession, bus: Bus) -> InviteOut:
    username = (await _channel(session, bus, "telegram")).status.info.get("username")
    if not username:
        raise ApiError(409, "offline", "O robô do Telegram ainda não está conectado.")
    code = secrets.token_hex(8)
    await bus.redis.set(state.invite_key(code), "1", ex=state.INVITE_SECONDS)
    return InviteOut(
        person=f"https://t.me/{username}?start={code}", group=f"https://t.me/{username}?startgroup={code}"
    )


class ChatOut(Output):
    """Uma conversa que o robô viu nas últimas 24 horas."""

    id: str
    name: str
    group: bool
    username: str | None
    # Quando abriu o robô pelo endereço mostrado no painel, se foi por ele.
    invited_at: datetime | None = None
    at: datetime
    # Já cadastrada.
    recipient_id: UUID | None


@router.get("/integrations/telegram/chats")
async def chats(_: Manager, session: DbSession, bus: Bus) -> list[ChatOut]:
    raw = await bus.redis.hgetall(state.CHATS_KEY)  # type: ignore[misc]
    query = select(Recipient.address, Recipient.id).where(Recipient.channel == "telegram")
    known = {address: number for address, number in await session.execute(query)}
    found = [ChatOut(**json.loads(item), recipient_id=known.get(key)) for key, item in raw.items()]
    return sorted(found, key=lambda chat: chat.at, reverse=True)


# ---------------------------------------------------------------- WhatsApp


async def _whatsapp(session: DbSession, bus: Bus) -> WhatsAppOut:
    saved = await session.get(Integration, "whatsapp")
    config = saved.config if saved else {}
    return WhatsAppOut(
        **(await _channel(session, bus, "whatsapp")).model_dump(),
        phone_id=config.get("phone_id", ""), account_id=config.get("account_id", ""),
    )  # fmt: skip


@router.get("/integrations/whatsapp")
async def read_whatsapp(_: Owner, session: DbSession, bus: Bus) -> WhatsAppOut:
    return await _whatsapp(session, bus)


@router.put("/integrations/whatsapp")
async def save_whatsapp(
    body: WhatsAppIn, principal: Owner, session: DbSession, bus: Bus, ip: ClientIp
) -> WhatsAppOut:
    config = {"phone_id": body.phone_id, "account_id": body.account_id}
    if body.phone_id == body.account_id:
        message = "Este é o número do telefone. O da conta é outro, e aparece logo abaixo dele no painel da Meta."
        raise ApiError(422, "invalid", message, fields={"account_id": message})
    await _save("whatsapp", body.token, config, principal, session, bus, ip, enabled=body.enabled)
    return await _whatsapp(session, bus)


class TemplateOut(Output):
    """Um modelo de mensagem, para ser criado daqui ou copiado à mão no painel da Meta."""

    kind: str
    name: str
    label: str
    language: str
    header: str | None
    body: str
    example: list[str]
    # Como a Meta responde: PENDING, APPROVED, REJECTED, PAUSED... Nulo se ainda não existe na conta.
    status: str | None
    reason: str | None


@router.get("/integrations/whatsapp/templates")
async def templates(_: Owner, session: DbSession, bus: Bus) -> list[TemplateOut]:
    known = (await _channel(session, bus, "whatsapp")).status.info.get("templates") or {}
    return [
        TemplateOut(
            kind=kind, name=template.name, label=template.label, language=LANGUAGE, header=template.header,
            body=template.body, example=[*template.example], status=known.get(kind, {}).get("status"),
            reason=known.get(kind, {}).get("reason"),
        )
        for kind, template in TEMPLATES.items()
    ]  # fmt: skip


@router.post("/integrations/whatsapp/templates", status_code=202)
async def create_templates(principal: Owner, session: DbSession, bus: Bus, ip: ClientIp) -> None:
    """Pede à Meta a aprovação dos modelos que faltam. A resposta aparece na situação do canal."""
    if (await _channel(session, bus, "whatsapp")).status.state != "online":
        raise ApiError(409, "offline", "O WhatsApp ainda não está conectado.")
    audit.record(
        session, "integration.templates", user=principal.user, entity="integration", entity_id="whatsapp", ip=ip
    )  # fmt: skip
    await session.commit()
    await bus.redis.set(state.TEMPLATES_KEY, "1", ex=600)
    await bus.publish(state.TEMPLATES_WANTED, {})
