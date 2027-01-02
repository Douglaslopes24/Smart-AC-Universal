"""Gravadores (DVR e NVR) e busca de equipamentos na rede."""

import base64
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import Field, SecretStr, field_validator
from sqlalchemy import func, select

from backend.api.deps import AppSettings, Bus, ClientIp, DbSession, Principal, require
from backend.api.errors import ApiError, not_found
from backend.api.schemas import Input, Name, Output
from backend.auth import audit
from backend.auth.permissions import Permission
from backend.cameras import media, service, urls
from backend.cameras.brands import BRANDS
from backend.cameras.go2rtc import CameraUnreachableError, Go2rtc, VideoHubError
from backend.cameras.sources import device_url
from backend.cameras.state import board
from backend.core.crypto import SecretUnreadableError
from backend.core.hosts import check_host
from backend.database.models import Camera, Device
from backend.recorder.storage import ProtectedError, release

router = APIRouter(prefix="/api/v1/devices", tags=["gravadores"])
Manager = Annotated[Principal, Depends(require(Permission.CAMERAS_MANAGE))]
Port = Annotated[int, Field(ge=1, le=65535)]


class Connection(Input):
    brand: str
    host: str = Field(min_length=1, max_length=255)
    rtsp_port: Port = 554
    username: str = Field(default="", max_length=120)

    @field_validator("brand")
    @classmethod
    def _brand(cls, value: str) -> str:
        if value not in BRANDS:
            raise ValueError("Escolha uma marca da lista.")
        return value

    @field_validator("host")
    @classmethod
    def _host(cls, value: str) -> str:
        return check_host(value)


class ChannelTest(Connection):
    channel: int = Field(ge=1, le=256)
    password: SecretStr | None = None
    # Gravador já cadastrado: usa a senha salva quando nenhuma for enviada.
    device_id: UUID | None = None


class ChannelIn(Input):
    channel: int = Field(ge=1, le=256)
    name: Name


class DeviceIn(Connection):
    name: Name
    password: SecretStr = SecretStr("")
    channels: int = Field(ge=1, le=256)
    cameras: list[ChannelIn] = Field(min_length=1, max_length=256)
    environment_id: UUID | None = None


class DeviceUpdate(Input):
    name: Name | None = None
    host: str | None = Field(default=None, min_length=1, max_length=255)
    rtsp_port: Port | None = None
    username: str | None = Field(default=None, max_length=120)
    password: SecretStr | None = None

    @field_validator("host")
    @classmethod
    def _host(cls, value: str | None) -> str | None:
        return check_host(value) if value else None


class DeviceOut(Output):
    id: UUID
    name: str
    brand: str
    host: str
    rtsp_port: int
    username: str
    channels: int
    has_password: bool = False
    cameras: int = 0


class ScanIn(Input):
    range: str | None = Field(default=None, max_length=32)


class InspectIn(Input):
    host: str = Field(min_length=1, max_length=255)
    port: Port | None = None
    path: str = Field(default="", max_length=200, pattern=r"^(/[A-Za-z0-9._~/-]*)?$")
    username: str = Field(default="", max_length=120)
    password: SecretStr = SecretStr("")

    @field_validator("host")
    @classmethod
    def _host(cls, value: str) -> str:
        return check_host(value)


def _out(device: Device, cameras: int = 0) -> DeviceOut:
    return DeviceOut(
        **{k: getattr(device, k) for k in DeviceOut.model_fields if k not in ("has_password", "cameras")},
        has_password=device.password_encrypted is not None,
        cameras=cameras,
    )


async def _get(session: DbSession, device_id: UUID) -> Device:
    device = await session.get(Device, device_id)
    if device is None:
        raise not_found("Gravador")
    return device


@router.get("/brands")
async def brands(_: Manager) -> list[dict[str, str]]:
    return [{"key": b.key, "label": b.label, "hint": b.hint} for b in BRANDS.values()]


async def _discovery(settings: AppSettings, path: str, body: dict[str, Any], seconds: float) -> dict[str, Any]:
    try:
        answer = await service.ask_discovery(settings, path, body, seconds)
    except service.DiscoveryUnavailableError as exc:
        raise ApiError(503, "discovery", str(exc)) from exc
    if "code" in answer:
        field = {"range": "range", "credentials": "password"}.get(answer["code"], "host")
        raise ApiError(422, answer["code"], answer["message"], fields={field: answer["message"]})
    return answer


@router.post("/scan")
async def scan_network(
    body: ScanIn, principal: Manager, session: DbSession, settings: AppSettings, ip: ClientIp
) -> dict[str, Any]:
    """Procura câmeras e gravadores na rede local."""
    audit.record(session, "network.scanned", user=principal.user, ip=ip, details={"range": body.range or "local"})
    used = {d.host for d in await session.scalars(select(Device))}
    for camera in await session.scalars(select(Camera).where(Camera.main_url_encrypted.is_not(None))):
        if shown := service.visible_url(camera, "main"):
            used.add(urls.host_of(shown))
    await session.commit()
    result = await _discovery(settings, "/scan", body.model_dump(), 45)
    for device in result["devices"]:
        device["known"] = device["host"] in used
    return result


@router.post("/inspect")
async def inspect(body: InspectIn, _: Manager, settings: AppSettings) -> dict[str, Any]:
    """Pergunta a um equipamento ONVIF quais vídeos ele oferece."""
    data = {**body.model_dump(exclude={"password"}), "password": body.password.get_secret_value()}
    return await _discovery(settings, "/inspect", data, 60)


@router.post("/test-channel")
async def test_channel(body: ChannelTest, _: Manager, session: DbSession, settings: AppSettings) -> dict[str, Any]:
    """Testa um canal de um gravador e devolve uma foto. O painel chama um canal por vez."""
    draft = Device(brand=body.brand, host=body.host, rtsp_port=body.rtsp_port, username=body.username)
    if body.password is not None:
        draft.password_encrypted = service.seal(body.password.get_secret_value())
    elif body.device_id:
        draft.password_encrypted = (await _get(session, body.device_id)).password_encrypted
    await session.commit()
    hub = Go2rtc(settings.go2rtc_api_url)
    try:
        url = device_url(draft, body.channel, "sub")
        info, image = await media.try_source(hub, settings.go2rtc_rtsp_url, url)
    except CameraUnreachableError as exc:
        return {"ok": False, "code": exc.code, "message": exc.message}
    except SecretUnreadableError as exc:
        raise ApiError(422, "invalid", str(exc), fields={"password": "Digite a senha de novo."}) from exc
    except VideoHubError as exc:
        raise ApiError(503, "video_hub", str(exc)) from exc
    finally:
        await hub.close()
    return {
        "ok": True, "info": info.as_dict(), "image": "data:image/jpeg;base64," + base64.b64encode(image).decode(),
    }  # fmt: skip


@router.get("")
async def list_devices(_: Manager, session: DbSession) -> list[DeviceOut]:
    counts = dict((await session.execute(
        select(Camera.device_id, func.count()).where(Camera.device_id.is_not(None)).group_by(Camera.device_id)
    )).all())  # fmt: skip
    return [_out(d, counts.get(d.id, 0)) for d in await session.scalars(select(Device).order_by(Device.name))]


@router.post("", status_code=201)
async def create_device(
    body: DeviceIn, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp
) -> DeviceOut:
    numbers = [c.channel for c in body.cameras]
    if len(set(numbers)) != len(numbers) or max(numbers) > body.channels:
        raise ApiError(
            422, "invalid", "Canais repetidos ou fora da faixa.", fields={"cameras": "Revise os canais."}
        )
    try:
        await service.check_environment(session, body.environment_id)
    except service.FieldError as exc:
        raise ApiError(422, "invalid", str(exc), fields={exc.field: str(exc)}) from exc
    device = Device(
        name=body.name, brand=body.brand, host=body.host, rtsp_port=body.rtsp_port, username=body.username.strip(),
        password_encrypted=service.seal(body.password.get_secret_value()), channels=body.channels,
    )  # fmt: skip
    session.add(device)
    await session.flush()
    position = await service.next_position(session, Camera)
    for offset, item in enumerate(sorted(body.cameras, key=lambda c: c.channel)):
        session.add(
            Camera(
                name=item.name,
                environment_id=body.environment_id,
                device_id=device.id,
                channel=item.channel,
                position=position + offset,
                enabled=True,
                streams={},
                username="",
                manufacturer=BRANDS[body.brand].label,
                is_simulation=body.host == service.SIMULATOR_HOST,
            )
        )
    audit.record(
        session, "device.created", user=principal.user, entity="device", entity_id=device.id, ip=ip,
        details={"name": device.name, "cameras": len(body.cameras)},
    )  # fmt: skip
    await session.commit()
    await bus.publish("camera.changed")
    return _out(device, len(body.cameras))


@router.patch("/{device_id}")
async def update_device(
    device_id: UUID, body: DeviceUpdate, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp
) -> DeviceOut:
    """Trocar o IP ou a senha aqui atualiza todas as câmeras do gravador de uma vez."""
    device = await _get(session, device_id)
    for field in ("name", "host", "rtsp_port", "username"):
        value = getattr(body, field)
        if value is not None:
            setattr(device, field, value)
    if body.password is not None:
        device.password_encrypted = service.seal(body.password.get_secret_value())
    audit.record(
        session, "device.updated", user=principal.user, entity="device", entity_id=device.id, ip=ip,
        details={"name": device.name, "changed": sorted(body.model_fields_set)},
    )  # fmt: skip
    await session.commit()
    await bus.publish("camera.changed")
    count = await session.scalar(select(func.count()).select_from(Camera).where(Camera.device_id == device_id))
    return _out(device, count or 0)


@router.delete("/{device_id}", status_code=204)
async def delete_device(device_id: UUID, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp) -> None:
    """Apaga o gravador, as câmeras dele e o que elas gravaram."""
    device = await _get(session, device_id)
    cameras = list(await session.scalars(select(Camera).where(Camera.device_id == device_id)))
    try:
        await release(session, [camera.id for camera in cameras])
    except ProtectedError as exc:
        raise ApiError(409, "locked", str(exc)) from exc
    for camera in cameras:
        await session.delete(camera)
    await session.flush()
    audit.record(
        session, "device.deleted", user=principal.user, entity="device", entity_id=device.id, ip=ip,
        details={"name": device.name, "cameras": len(cameras)},
    )  # fmt: skip
    await session.delete(device)
    await session.commit()
    await board.forget(bus.redis, *[c.id for c in cameras])
    await bus.publish("camera.changed")
