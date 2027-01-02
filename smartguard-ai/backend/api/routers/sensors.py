"""Sensores físicos e a ligação com o Home Assistant, de onde eles vêm."""

import json
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import Field, SecretStr, StringConstraints, field_validator, model_validator
from sqlalchemy import select

from backend.api.deps import Bus, ClientIp, DbSession, Principal, require
from backend.api.errors import ApiError, not_found
from backend.api.routers.cameras import get_camera
from backend.api.schemas import Input, Output
from backend.auth import audit
from backend.auth.permissions import Permission
from backend.core.crypto import encrypt
from backend.database.models import Camera, Environment, Integration, Sensor
from backend.environmental import policy, state  # noqa: F401  ``policy`` registra os ajustes do ambiente no painel
from backend.environmental.catalog import SENSOR_KINDS, SensorKey
from backend.integrations.homeassistant import KEY, PURPOSE, normalize
from backend.integrations.state import FOUND_KEY, STATUS_KEY, UNKNOWN
from backend.risk_engine.levels import Level

router = APIRouter(prefix="/api/v1", tags=["sensores"])
Viewer = Annotated[Principal, Depends(require(Permission.LIVE_VIEW))]
Manager = Annotated[Principal, Depends(require(Permission.SETTINGS_MANAGE))]
SensorName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


# ---------------------------------------------------------------- Home Assistant


class HomeAssistantIn(Input):
    enabled: bool = True
    address: str = Field(min_length=1, max_length=255)
    # Desligado, aceita um certificado que a própria pessoa criou.
    verify_tls: bool = True
    # Sem token, vale o que está salvo.
    token: SecretStr | None = Field(default=None, max_length=4096)

    @field_validator("address")
    @classmethod
    def _address(cls, value: str) -> str:
        return normalize(value)


class IntegrationStatus(Output):
    state: str
    detail: str | None
    version: str | None
    since: datetime | None


class HomeAssistantOut(Output):
    enabled: bool
    address: str
    verify_tls: bool
    has_token: bool
    status: IntegrationStatus


async def _home(session: DbSession, bus: Bus) -> HomeAssistantOut:
    saved = await session.get(Integration, KEY)
    raw = await bus.redis.get(STATUS_KEY)
    return HomeAssistantOut(
        enabled=saved.enabled if saved else False,
        address=saved.config.get("address", "") if saved else "",
        verify_tls=saved.config.get("verify_tls", True) if saved else True,
        has_token=bool(saved and saved.secret_encrypted),
        status=IntegrationStatus(**(json.loads(raw) if raw else UNKNOWN)),
    )


@router.get("/integrations/home-assistant")
async def read_home_assistant(_: Manager, session: DbSession, bus: Bus) -> HomeAssistantOut:
    """O token nunca volta: só se sabe que existe um."""
    return await _home(session, bus)


@router.put("/integrations/home-assistant")
async def save_home_assistant(
    body: HomeAssistantIn, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp
) -> HomeAssistantOut:
    """A conexão é feita em seguida pelo serviço ``integrations``, que publica o resultado."""
    saved = await session.get(Integration, KEY)
    token = body.token.get_secret_value().strip() if body.token else ""
    if not token and saved and saved.secret_encrypted and saved.config.get("address") != body.address:
        # Trocar só o endereço entregaria o token da casa a quem estivesse do outro lado.
        message = "Ao trocar o endereço, cole o token de novo."
        raise ApiError(422, "invalid", message, fields={"token": message})
    if not token and not (saved and saved.secret_encrypted):
        raise ApiError(422, "invalid", "Falta o token.", fields={"token": "Cole o token de acesso."})
    if saved is None:
        saved = Integration(key=KEY)
        session.add(saved)
    saved.enabled, saved.updated_by = body.enabled, principal.user.id
    saved.config = {"address": body.address, "verify_tls": body.verify_tls}
    if token:
        saved.secret_encrypted = encrypt(token, PURPOSE)
    audit.record(
        session, "integration.updated", user=principal.user, entity="integration", entity_id=KEY, ip=ip,
        details={"enabled": body.enabled, "address": body.address, "token": bool(token)},
    )  # fmt: skip
    await session.commit()
    await bus.publish("integration.changed", {"key": KEY})
    return await _home(session, bus)


@router.delete("/integrations/home-assistant", status_code=204)
async def forget_home_assistant(principal: Manager, session: DbSession, bus: Bus, ip: ClientIp) -> None:
    """Apaga o endereço e o token. Os sensores continuam no cadastro, sem notícia."""
    saved = await session.get(Integration, KEY)
    if saved is None:
        return
    await session.delete(saved)
    audit.record(
        session, "integration.deleted", user=principal.user, entity="integration", entity_id=KEY, ip=ip
    )  # fmt: skip
    await session.commit()
    await bus.publish("integration.changed", {"key": KEY})


class FoundOut(Output):
    external_id: str
    name: str
    kind: SensorKey | None
    numeric: bool
    state: str
    value: float | None
    unit: str | None
    # Já cadastrado como este sensor.
    sensor_id: UUID | None = None


async def _found(bus: Bus) -> list[dict[str, Any]]:
    raw = await bus.redis.get(FOUND_KEY)
    return json.loads(raw) if raw else []


@router.get("/integrations/home-assistant/sensors")
async def found_sensors(_: Manager, session: DbSession, bus: Bus) -> list[FoundOut]:
    """Os itens do Home Assistant que podem ser sensores de segurança."""
    used = {row.external_id: row.id for row in await session.scalars(select(Sensor).where(Sensor.source == KEY))}
    return [FoundOut(**item, sensor_id=used.get(item["external_id"])) for item in await _found(bus)]


# ---------------------------------------------------------------- sensores


class SensorIn(Input):
    name: SensorName
    kind: SensorKey
    external_id: str = Field(max_length=255, pattern=r"^(binary_sensor|sensor)\.[a-z0-9_]+$")
    environment_id: UUID | None = None
    camera_id: UUID | None = None
    enabled: bool = True
    limit: float | None = Field(default=None, ge=-100, le=2000)
    level: Level | None = None
    notify: bool = True

    @model_validator(mode="after")
    def _only_what_applies(self) -> "SensorIn":
        kind = SENSOR_KINDS[self.kind]
        if kind.numeric != self.external_id.startswith("sensor."):
            raise ValueError("Este tipo não combina com o sensor escolhido.")
        if not kind.numeric:
            self.limit = None
        self.level = self.level or kind.level
        return self


class SensorState(Output):
    state: str
    value: float | None
    changed_at: datetime | None


class SensorOut(Output):
    id: UUID
    name: str
    kind: SensorKey
    source: str
    external_id: str
    environment_id: UUID | None
    camera_id: UUID | None
    enabled: bool
    limit: float | None
    unit: str | None
    level: Level
    notify: bool
    live: SensorState


def _out(sensor: Sensor, live: dict[str, dict[str, Any]]) -> SensorOut:
    values = {key: getattr(sensor, key) for key in SensorOut.model_fields if key != "live"}
    return SensorOut(**values, live=SensorState(**live.get(str(sensor.id), state.UNKNOWN)))


async def _get(session: DbSession, sensor_id: UUID) -> Sensor:
    sensor = await session.get(Sensor, sensor_id)
    if sensor is None:
        raise not_found("Sensor")
    return sensor


async def _checked(session: DbSession, bus: Bus, body: SensorIn, current: Sensor | None = None) -> dict[str, Any]:
    """O que gravar, depois de conferir o que depende do resto do cadastro."""
    if SENSOR_KINDS[body.kind].numeric and body.limit is None:
        raise ApiError(422, "invalid", "Falta o limite.", fields={"limit": "Informe a partir de quanto avisar."})
    other = await session.scalar(
        select(Sensor).where(Sensor.source == KEY, Sensor.external_id == body.external_id)
    )  # fmt: skip
    if other is not None and other is not current:
        message = f"Este sensor já está cadastrado como {other.name}."
        raise ApiError(422, "invalid", message, fields={"external_id": message})
    if body.environment_id and await session.get(Environment, body.environment_id) is None:
        raise ApiError(422, "invalid", "Ambiente não encontrado.", fields={"environment_id": "Escolha outro."})
    if body.camera_id:
        camera: Camera = await get_camera(session, body.camera_id)
        # A câmera já diz onde o sensor está.
        body.environment_id = body.environment_id or camera.environment_id
    unit = next((item["unit"] for item in await _found(bus) if item["external_id"] == body.external_id), None)
    return {**body.model_dump(), "unit": unit or (current.unit if current else None)}


@router.get("/sensors")
async def list_sensors(_: Viewer, session: DbSession, bus: Bus) -> list[SensorOut]:
    live = await state.sensors.read_all(bus.redis)
    return [_out(sensor, live) for sensor in await session.scalars(select(Sensor).order_by(Sensor.name))]


@router.post("/sensors", status_code=201)
async def create_sensor(
    body: SensorIn, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp
) -> SensorOut:
    sensor = Sensor(source=KEY, **await _checked(session, bus, body))
    session.add(sensor)
    await session.flush()
    audit.record(
        session, "sensor.created", user=principal.user, entity="sensor", entity_id=sensor.id, ip=ip,
        details={"name": sensor.name, "kind": sensor.kind},
    )  # fmt: skip
    await session.commit()
    await bus.publish("sensor.changed", {"id": sensor.id})
    return _out(sensor, {})


@router.put("/sensors/{sensor_id}")
async def update_sensor(
    sensor_id: UUID, body: SensorIn, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp
) -> SensorOut:
    sensor = await _get(session, sensor_id)
    for key, value in (await _checked(session, bus, body, sensor)).items():
        setattr(sensor, key, value)
    audit.record(
        session, "sensor.updated", user=principal.user, entity="sensor", entity_id=sensor.id, ip=ip,
        details={"name": sensor.name, "kind": sensor.kind, "enabled": sensor.enabled},
    )  # fmt: skip
    await session.commit()
    await bus.publish("sensor.changed", {"id": sensor.id})
    return _out(sensor, await state.sensors.read_all(bus.redis))


@router.delete("/sensors/{sensor_id}", status_code=204)
async def delete_sensor(sensor_id: UUID, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp) -> None:
    """Os acontecimentos dele continuam no histórico."""
    sensor = await _get(session, sensor_id)
    audit.record(
        session, "sensor.deleted", user=principal.user, entity="sensor", entity_id=sensor.id, ip=ip,
        details={"name": sensor.name},
    )  # fmt: skip
    await session.delete(sensor)
    await session.commit()
    await bus.publish("sensor.changed", {"id": sensor_id})
