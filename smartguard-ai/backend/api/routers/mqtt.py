"""A ligação por MQTT: o que este sistema conta ao Home Assistant e a outros programas da casa."""

import json
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import Field, SecretStr, field_validator

from backend.api.deps import AppSettings, Bus, ClientIp, DbSession, Principal, require
from backend.api.errors import ApiError
from backend.api.schemas import Input, Output
from backend.auth import audit
from backend.auth.permissions import Permission
from backend.core.crypto import SecretUnreadableError, decrypt, encrypt
from backend.core.hosts import check_host
from backend.database.models import Integration
from backend.integrations import broker, home_setup, homeassistant
from backend.integrations.broker import KEY, PURPOSE, MqttConfig
from backend.integrations.home_setup import NotAdminError
from backend.integrations.homeassistant import HomeAssistantError, Link, TokenRefusedError
from backend.integrations.state import MQTT_STATUS_KEY, TEST

router = APIRouter(prefix="/api/v1/integrations/mqtt", tags=["Home Assistant por MQTT"])
Manager = Annotated[Principal, Depends(require(Permission.SETTINGS_MANAGE))]
_UNKNOWN = {"state": "unknown", "detail": None, "since": None, "entities": None, "cameras": None}


class MqttIn(MqttConfig):
    enabled: bool = True
    # Sem senha, vale a que está salva. Só é usada com um servidor que não é o deste sistema.
    password: SecretStr | None = Field(default=None, max_length=512)


class MqttStatus(Output):
    state: Literal["off", "connecting", "online", "error", "unknown"]
    detail: str | None
    since: datetime | None
    # Quantos itens são publicados, e de quantas câmeras.
    entities: int | None
    cameras: int | None


class MqttOut(Output):
    enabled: bool
    config: MqttConfig
    has_password: bool
    status: MqttStatus
    # Como o Home Assistant entra no servidor MQTT deste sistema. A senha está no arquivo .env do servidor.
    own_port: int
    own_user: str


async def _read(session: DbSession, bus: Bus, settings: AppSettings) -> MqttOut:
    saved = await session.get(Integration, KEY)
    raw = await bus.redis.get(MQTT_STATUS_KEY)
    found = json.loads(raw) if raw else _UNKNOWN
    if saved is None or not saved.enabled:
        found = {**_UNKNOWN, "state": "off"}
    return MqttOut(
        enabled=bool(saved and saved.enabled), config=broker.read(saved.config if saved else {}),
        has_password=bool(saved and saved.secret_encrypted), status=MqttStatus(**found),
        own_port=settings.mqtt_public_port, own_user=settings.mqtt_ha_user,
    )  # fmt: skip


@router.get("")
async def read_mqtt(_: Manager, session: DbSession, bus: Bus, settings: AppSettings) -> MqttOut:
    """A senha nunca volta: só se sabe que existe uma."""
    return await _read(session, bus, settings)


@router.put("")
async def save_mqtt(
    body: MqttIn, principal: Manager, session: DbSession, bus: Bus, settings: AppSettings, ip: ClientIp
) -> MqttOut:
    """A ligação é feita em seguida pelo serviço ``integrations``, que publica o resultado."""
    saved = await session.get(Integration, KEY)
    password = body.password.get_secret_value() if body.password else ""
    config = MqttConfig.model_validate(body.model_dump(exclude={"enabled", "password"}))
    old = broker.read(saved.config) if saved else None
    kept = saved.secret_encrypted if saved and old and old.broker == config.broker == "other" else None
    if kept and old and not password and (old.host, old.port) != (config.host, config.port):
        # Trocar só o endereço entregaria a senha a quem estivesse do outro lado.
        message = "Ao trocar o endereço, digite a senha de novo."
        raise ApiError(422, "invalid", message, fields={"password": message})
    if saved is None:
        saved = Integration(key=KEY)
        session.add(saved)
    saved.enabled, saved.updated_by, saved.config = body.enabled, principal.user.id, config.model_dump(mode="json")
    saved.secret_encrypted = encrypt(password, PURPOSE) if password and config.broker == "other" else kept
    audit.record(
        session, "integration.updated", user=principal.user, entity="integration", entity_id=KEY, ip=ip,
        details={"enabled": body.enabled, "broker": config.broker, "address": config.host, "prefix": config.prefix},
    )  # fmt: skip
    await session.commit()
    await bus.publish("integration.changed", {"key": KEY})
    return await _read(session, bus, settings)


@router.post("/test", status_code=202)
async def send_test(
    principal: Manager, session: DbSession, bus: Bus, settings: AppSettings, ip: ClientIp
) -> None:  # fmt: skip
    """Publica um alerta de teste, com a foto de uma câmera, para conferir uma automação."""
    if (await _read(session, bus, settings)).status.state != "online":
        raise ApiError(409, "offline", "A ligação por MQTT não está funcionando agora.")
    audit.record(session, "integration.tested", user=principal.user, entity="integration", entity_id=KEY, ip=ip)
    await session.commit()
    await bus.publish(TEST, {"key": KEY})


# ---------------------------------------------------------------- dentro do Home Assistant


class HouseOut(Output):
    # "missing" sem endereço nem token salvos. "error" quando ele não respondeu, com o motivo.
    state: Literal["missing", "error", "ready"]
    detail: str | None = None
    version: str | None = None
    admin: bool = False
    mqtt: bool = False
    items: int = 0
    page: str | None = None


class HouseIn(Input):
    # Este servidor, como o Home Assistant o encontra na rede.
    address: str = Field(min_length=1, max_length=255)
    # De uma conta administradora. Usado agora e não guardado.
    token: SecretStr | None = Field(default=None, max_length=4096)

    @field_validator("address")
    @classmethod
    def _address(cls, value: str) -> str:
        return check_host(value, "este servidor visto pelo Home Assistant")


async def _house_link(session: DbSession) -> Link | None:
    saved = await session.get(Integration, homeassistant.KEY)
    if saved is None or not saved.secret_encrypted:
        return None
    try:
        token = decrypt(saved.secret_encrypted, homeassistant.PURPOSE)
    except SecretUnreadableError:
        return None
    return Link(saved.config["address"], token, saved.config.get("verify_tls", True))


async def _house(link: Link | None) -> HouseOut:
    if link is None:
        return HouseOut(state="missing")
    try:
        found = await home_setup.look(link, broker.node())
    except HomeAssistantError as exc:
        return HouseOut(state="error", detail=str(exc))
    return HouseOut(
        state="ready", version=found.version, admin=found.admin, mqtt=found.mqtt, items=found.items, page=found.page
    )


@router.get("/house")
async def look_at_house(_: Manager, session: DbSession) -> HouseOut:
    """Pergunta ao Home Assistant se ele já tem o MQTT e quantos itens deste sistema criou."""
    link = await _house_link(session)
    await session.close()  # a resposta dele pode demorar
    return await _house(link)


@router.post("/house")
async def set_up_house(
    body: HouseIn, principal: Manager, session: DbSession, settings: AppSettings, ip: ClientIp
) -> HouseOut:
    """Liga o MQTT dentro do Home Assistant, com o servidor MQTT deste sistema."""
    link = await _house_link(session)
    if link is None:
        raise ApiError(409, "missing", "Informe primeiro o endereço e o token do Home Assistant.")
    saved = await session.get(Integration, KEY)
    if saved is None or not saved.enabled or broker.read(saved.config).broker != "own":
        raise ApiError(409, "off", "Ligue primeiro a publicação pelo servidor MQTT deste sistema.")
    if settings.mqtt_ha_password is None:
        raise ApiError(409, "password", "Falta a senha MQTT_HA_PASSWORD no arquivo .env do servidor.")
    once = body.token.get_secret_value().strip() if body.token else ""
    await session.commit()
    try:
        await home_setup.configure(
            Link(link.address, once or link.token, link.verify_tls), host=body.address,
            port=settings.mqtt_public_port, user=settings.mqtt_ha_user,
            password=settings.mqtt_ha_password.get_secret_value(),
        )  # fmt: skip
    except (NotAdminError, TokenRefusedError) as exc:
        raise ApiError(422, "token", str(exc), fields={"token": str(exc)}) from exc
    except HomeAssistantError as exc:
        raise ApiError(409, "house", str(exc)) from exc
    audit.record(
        session, "integration.installed", user=principal.user, entity="integration", entity_id=KEY, ip=ip,
        details={"address": body.address},
    )  # fmt: skip
    await session.commit()
    return await _house(link)
