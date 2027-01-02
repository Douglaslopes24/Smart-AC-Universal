"""Cadastro, teste e situação das câmeras."""

import asyncio
import base64
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import Field, SecretStr
from sqlalchemy import select

from backend.api.deps import AppSettings, Bus, ClientIp, DbSession, Principal, require
from backend.api.errors import ApiError, not_found, validate
from backend.api.schemas import Input, Name, Output, Page
from backend.auth import audit
from backend.auth.permissions import Permission
from backend.cameras import media, options, service
from backend.cameras.go2rtc import CameraUnreachableError, Go2rtc, VideoHubError
from backend.cameras.sources import best_source, camera_sources
from backend.cameras.state import UNKNOWN, board
from backend.core.crypto import SecretUnreadableError
from backend.database.models import Camera, CameraStatusEvent
from backend.recorder.storage import ProtectedError, release

router = APIRouter(prefix="/api/v1/cameras", tags=["câmeras"])
Viewer = Annotated[Principal, Depends(require(Permission.LIVE_VIEW))]
Manager = Annotated[Principal, Depends(require(Permission.CAMERAS_MANAGE))]

Url = Annotated[str, Field(max_length=1000)]


class CameraIn(Input):
    name: Name
    environment_id: UUID | None = None
    main_url: Url
    sub_url: Url | None = None
    username: str = Field(default="", max_length=120)
    password: SecretStr = SecretStr("")
    is_simulation: bool = False
    manufacturer: str | None = Field(default=None, max_length=80)
    model: str | None = Field(default=None, max_length=80)


class CameraUpdate(Input):
    """Só os campos enviados mudam. A senha nunca é devolvida, então ausente significa "manter"."""

    name: Name | None = None
    environment_id: UUID | None = None
    enabled: bool | None = None
    main_url: Url | None = None
    sub_url: Url | None = None
    username: str | None = Field(default=None, max_length=120)
    password: SecretStr | None = None


class CameraTest(Input):
    camera_id: UUID | None = None
    main_url: Url | None = None
    sub_url: Url | None = None
    username: str | None = Field(default=None, max_length=120)
    password: SecretStr | None = None


class CameraOrder(Input):
    ids: list[UUID] = Field(max_length=1000)


class CameraStatus(Output):
    status: Literal["online", "offline", "connecting", "unknown", "disabled"]
    since: datetime | None = None
    code: str | None = None
    reason: str | None = None
    kbps: int | None = None


class CameraOut(Output):
    id: UUID
    name: str
    environment_id: UUID | None
    device_id: UUID | None
    channel: int | None
    position: int
    enabled: bool
    is_simulation: bool
    manufacturer: str | None
    model: str | None
    streams: dict[str, Any]
    has_sub: bool = False
    status: CameraStatus


class CameraSource(Output):
    """Dados de conexão, só para quem administra câmeras. Senhas aparecem apenas como "existe" ou não."""

    main_url: str | None
    sub_url: str | None
    username: str
    has_password: bool


class StatusEventOut(Output):
    id: int
    at: datetime
    status: str
    reason: str | None


class StreamTest(Output):
    ok: bool
    code: str | None = None
    message: str | None = None
    info: dict[str, Any] | None = None
    image: str | None = None


def _out(camera: Camera, statuses: dict[str, dict[str, Any]]) -> CameraOut:
    status = statuses.get(str(camera.id), UNKNOWN) if camera.enabled else {"status": "disabled"}
    return CameraOut(
        **{k: getattr(camera, k) for k in CameraOut.model_fields if k not in ("status", "has_sub")},
        has_sub=camera.device_id is not None or camera.sub_url_encrypted is not None,
        status=CameraStatus(**status),
    )


def _invalid(exc: service.FieldError) -> ApiError:
    return ApiError(422, "invalid", str(exc), fields={exc.field: str(exc)})


async def get_camera(session: DbSession, camera_id: UUID) -> Camera:
    camera = await session.get(Camera, camera_id)
    if camera is None:
        raise not_found("Câmera")
    return camera


@router.get("")
async def list_cameras(_: Viewer, session: DbSession, bus: Bus) -> list[CameraOut]:
    rows = await session.scalars(select(Camera).order_by(Camera.position, Camera.name))
    statuses = await board.read_all(bus.redis)
    return [_out(row, statuses) for row in rows]


@router.post("", status_code=201)
async def create_camera(
    body: CameraIn, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp
) -> CameraOut:
    camera = Camera(
        name=body.name, environment_id=body.environment_id, enabled=True,
        is_simulation=body.is_simulation or service.says_simulator(body.manufacturer),
        manufacturer=body.manufacturer, model=body.model, username="", streams={},
        position=await service.next_position(session, Camera),
    )  # fmt: skip
    try:
        await service.check_environment(session, body.environment_id)
        service.apply_source(
            camera, main_url=body.main_url, sub_url=body.sub_url, username=body.username,
            password=body.password.get_secret_value(),
        )  # fmt: skip
    except service.FieldError as exc:
        raise _invalid(exc) from exc
    session.add(camera)
    await session.flush()
    audit.record(
        session, "camera.created", user=principal.user, entity="camera", entity_id=camera.id, ip=ip,
        details={"name": camera.name},
    )  # fmt: skip
    await session.commit()
    await bus.publish("camera.changed", {"ids": [camera.id]})
    return _out(camera, {str(camera.id): {**UNKNOWN, "status": "connecting"}})


@router.put("/order", status_code=204)
async def reorder(body: CameraOrder, _: Manager, session: DbSession, bus: Bus) -> None:
    rows = {row.id: row for row in await session.scalars(select(Camera))}
    for position, camera_id in enumerate(body.ids):
        if camera_id in rows:
            rows[camera_id].position = position
    await session.commit()
    await bus.publish("camera.changed")


@router.post("/test")
async def test_camera(
    body: CameraTest, _: Manager, session: DbSession, settings: AppSettings
) -> dict[str, StreamTest]:
    """Abre os endereços sem salvar nada e devolve resolução, quadros por segundo e uma foto de cada um."""
    camera = await get_camera(session, body.camera_id) if body.camera_id else None
    values = body.model_dump(exclude={"camera_id", "password"})
    values["password"] = body.password.get_secret_value() if body.password is not None else None
    try:
        targets = service.test_urls(camera, values)
    except service.FieldError as exc:
        raise _invalid(exc) from exc
    except SecretUnreadableError as exc:
        raise ApiError(422, "invalid", str(exc), fields={"password": "Digite a senha de novo."}) from exc
    await session.commit()  # não segura a conexão com o banco durante o teste
    hub = Go2rtc(settings.go2rtc_api_url)

    async def one(url: str) -> StreamTest:
        try:
            info, image = await media.try_source(hub, settings.go2rtc_rtsp_url, url)
        except CameraUnreachableError as exc:
            return StreamTest(ok=False, code=exc.code, message=exc.message)
        data = "data:image/jpeg;base64," + base64.b64encode(image).decode()
        return StreamTest(ok=True, info=info.as_dict(), image=data)

    try:
        result = {"main": await one(targets["main"])}
        # Com a senha errada no principal, testar o secundário só aproximaria o bloqueio da câmera.
        if "sub" in targets and result["main"].code != "credentials":
            result["sub"] = await one(targets["sub"])
        return result
    except VideoHubError as exc:
        raise ApiError(503, "video_hub", str(exc)) from exc
    finally:
        await hub.close()


@router.get("/{camera_id}")
async def read_camera(camera_id: UUID, _: Viewer, session: DbSession, bus: Bus) -> CameraOut:
    return _out(await get_camera(session, camera_id), await board.read_all(bus.redis))


@router.get("/{camera_id}/source")
async def read_source(camera_id: UUID, _: Manager, session: DbSession) -> CameraSource:
    camera = await get_camera(session, camera_id)
    return CameraSource(
        main_url=service.visible_url(camera, "main"), sub_url=service.visible_url(camera, "sub"),
        username=camera.username, has_password=camera.password_encrypted is not None,
    )  # fmt: skip


@router.patch("/{camera_id}")
async def update_camera(
    camera_id: UUID, body: CameraUpdate, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp
) -> CameraOut:
    camera = await get_camera(session, camera_id)
    sent = body.model_fields_set
    try:
        if "environment_id" in sent:
            await service.check_environment(session, body.environment_id)
            camera.environment_id = body.environment_id
        if sent & {"main_url", "sub_url", "username", "password"}:
            if camera.device_id is not None:
                raise service.FieldError("main_url", "O endereço desta câmera vem do gravador. Edite o gravador.")
            service.apply_source(
                camera, main_url=body.main_url, sub_url=body.sub_url, username=body.username,
                password=body.password.get_secret_value() if body.password is not None else None,
            )  # fmt: skip
    except service.FieldError as exc:
        raise _invalid(exc) from exc
    if body.name is not None:
        camera.name = body.name
    if body.enabled is not None:
        camera.enabled = body.enabled
    audit.record(
        session, "camera.updated", user=principal.user, entity="camera", entity_id=camera.id, ip=ip,
        details={"name": camera.name, "changed": sorted(sent)},
    )  # fmt: skip
    await session.commit()
    await session.refresh(camera)
    await bus.publish("camera.changed", {"ids": [camera.id]})
    return _out(camera, await board.read_all(bus.redis))


@router.delete("/{camera_id}", status_code=204)
async def delete_camera(camera_id: UUID, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp) -> None:
    """Apaga a câmera e as gravações dela. Clipes já separados continuam disponíveis."""
    camera = await get_camera(session, camera_id)
    try:
        await release(session, [camera.id])
    except ProtectedError as exc:
        raise ApiError(409, "locked", str(exc)) from exc
    audit.record(
        session, "camera.deleted", user=principal.user, entity="camera", entity_id=camera.id, ip=ip,
        details={"name": camera.name},
    )  # fmt: skip
    await session.delete(camera)
    await session.commit()
    await board.forget(bus.redis, camera_id)
    await bus.publish("camera.changed", {"ids": [camera_id]})


@router.get("/{camera_id}/options/{key}")
async def read_options(camera_id: UUID, key: str, _: Manager, session: DbSession) -> dict[str, Any]:
    """Ajustes de um módulo para esta câmera. ``null`` em um campo significa "segue o padrão do sistema"."""
    if (model := options.OPTIONS.get(key)) is None:
        raise not_found("Ajuste")
    return options.read(await get_camera(session, camera_id), key, model).model_dump(mode="json")


@router.put("/{camera_id}/options/{key}")
async def write_options(
    camera_id: UUID, key: str, body: dict[str, Any], principal: Manager, session: DbSession, bus: Bus, ip: ClientIp
) -> dict[str, Any]:
    if (model := options.OPTIONS.get(key)) is None:
        raise not_found("Ajuste")
    value = validate(model, body)
    camera = await get_camera(session, camera_id)
    before = options.read(camera, key, model).model_dump(mode="json")
    data = options.write(camera, key, value)
    audit.record(
        session, f"camera.{key}_updated", user=principal.user, entity="camera", entity_id=camera.id, ip=ip,
        details={"name": camera.name, "changed": sorted(k for k in data if data[k] != before[k])},
    )  # fmt: skip
    await session.commit()
    await bus.publish("camera.changed", {"ids": [camera.id]})
    return data


@router.get("/{camera_id}/events")
async def status_events(
    camera_id: UUID,
    _: Viewer,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: int | None = None,
) -> Page[StatusEventOut]:
    await get_camera(session, camera_id)
    query = (
        select(CameraStatusEvent)
        .where(CameraStatusEvent.camera_id == camera_id)
        .order_by(CameraStatusEvent.id.desc())
        .limit(limit + 1)
    )
    if cursor:
        query = query.where(CameraStatusEvent.id < cursor)
    rows = list(await session.scalars(query))
    items = [StatusEventOut.model_validate(row) for row in rows[:limit]]
    return Page(items=items, next=str(items[-1].id) if len(rows) > limit else None)


class SnapshotCache:
    """Uma foto por câmera a cada poucos segundos, mesmo com muitas telas abertas."""

    SECONDS = 10

    def __init__(self) -> None:
        self.images: dict[tuple[UUID, str], tuple[float, bytes]] = {}
        self.locks: dict[tuple[UUID, str], asyncio.Lock] = {}
        self.slots = asyncio.Semaphore(4)

    async def get(self, rtsp_base: str, camera: Camera, kind: Literal["main", "sub"]) -> bytes:
        source = best_source(camera_sources(camera), kind)
        key, clock = (camera.id, source.name), asyncio.get_running_loop().time
        async with self.locks.setdefault(key, asyncio.Lock()):
            taken, image = self.images.get(key, (0.0, b""))
            if not image or clock() - taken > self.SECONDS:
                async with self.slots:
                    image = await media.snapshot(rtsp_base, source.name, width=1920)
                for old in [k for k in self.images if k[0] == camera.id and k != key]:
                    self.images.pop(old), self.locks.pop(old, None)
                self.images[key] = (clock(), image)
            return image


@router.get("/{camera_id}/snapshot.jpg", response_class=Response)
async def snapshot(
    camera_id: UUID,
    _: Viewer,
    request: Request,
    session: DbSession,
    settings: AppSettings,
    stream: Literal["main", "sub"] = "sub",
) -> Response:
    camera = await get_camera(session, camera_id)
    if not camera.enabled:
        raise ApiError(409, "disabled", "Esta câmera está desativada.")
    await session.commit()
    cache: SnapshotCache = request.app.state.snapshots
    try:
        image = await cache.get(settings.go2rtc_rtsp_url, camera, stream)
    except CameraUnreachableError as exc:
        raise ApiError(503, "camera_offline", "A câmera não enviou imagem agora.") from exc
    return Response(image, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=10"})
