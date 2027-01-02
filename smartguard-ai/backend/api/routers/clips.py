"""Clipes em MP4: pedir, acompanhar, assistir, baixar, proteger e apagar."""

import unicodedata
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Response
from pydantic import AwareDatetime, Field, model_validator
from sqlalchemy import select

from backend.api.deps import AppSettings, Bus, ClientIp, DbSession, Principal, require
from backend.api.errors import ApiError, not_found
from backend.api.media import send_file
from backend.api.routers.cameras import get_camera
from backend.api.routers.recordings import check_period
from backend.api.schemas import Input, Output, Page
from backend.auth import audit
from backend.auth.permissions import Permission
from backend.core.clock import utcnow
from backend.database.models import Clip, StoragePurge
from backend.recorder import clips, index
from backend.recorder.files import clip_folder
from backend.recorder.policy import EXPORT_RETENTION, MAX_EXPORT, effective, load_defaults
from backend.system.settings import load_general

router = APIRouter(prefix="/api/v1/clips", tags=["clipes"])
Viewer = Annotated[Principal, Depends(require(Permission.RECORDINGS_VIEW))]
Exporter = Annotated[Principal, Depends(require(Permission.RECORDINGS_EXPORT))]
Protector = Annotated[Principal, Depends(require(Permission.RECORDINGS_PROTECT))]
Remover = Annotated[Principal, Depends(require(Permission.RECORDINGS_DELETE))]

Title = Annotated[str | None, Field(max_length=160)]


class ClipIn(Input):
    """Com ``at``, separa o momento com a margem configurada. Com início e fim, exporta o período."""

    camera_id: UUID
    at: AwareDatetime | None = None
    started_at: AwareDatetime | None = None
    ended_at: AwareDatetime | None = None
    title: Title = None

    @model_validator(mode="after")
    def _one_way(self) -> "ClipIn":
        period = self.started_at is not None and self.ended_at is not None
        if (self.at is None) != period:
            raise ValueError("Informe um instante ou um período")
        return self


class ClipUpdate(Input):
    title: Title = None
    protected: bool | None = None


class ClipOut(Output):
    id: UUID
    camera_id: UUID | None
    camera_name: str
    is_simulation: bool
    kind: str
    status: str
    title: str | None
    occurred_at: datetime
    started_at: datetime
    ended_at: datetime
    duration_ms: int | None
    missing_ms: int
    size: int | None
    codec: str | None
    width: int | None
    height: int | None
    protected: bool
    expires_at: datetime | None
    error: str | None
    details: dict[str, Any]
    created_at: datetime


def _out(clip: Clip, retention: timedelta) -> ClipOut:
    out = ClipOut.model_validate(clip)
    out.expires_at = None if clip.protected else clip.expires_at or clip.created_at + retention
    return out


async def _get(session: DbSession, clip_id: UUID) -> Clip:
    clip = await session.get(Clip, clip_id)
    if clip is None:
        raise not_found("Clipe")
    return clip


async def _retention(session: DbSession) -> timedelta:
    return timedelta(days=(await load_defaults(session)).clip_retention_days)


@router.get("")
async def list_clips(
    _: Viewer,
    session: DbSession,
    camera_id: UUID | None = None,
    kind: Literal["event", "moment", "export"] | None = None,
    protected: bool | None = None,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    cursor: UUID | None = None,
) -> Page[ClipOut]:
    query = select(Clip).order_by(Clip.id.desc()).limit(limit + 1)
    if camera_id:
        query = query.where(Clip.camera_id == camera_id)
    if kind:
        query = query.where(Clip.kind == kind)
    if protected is not None:
        query = query.where(Clip.protected == protected)
    if since:
        query = query.where(Clip.occurred_at >= since)
    if until:
        query = query.where(Clip.occurred_at < until)
    if cursor:
        query = query.where(Clip.id < cursor)
    rows, retention = list(await session.scalars(query)), await _retention(session)
    items = [_out(row, retention) for row in rows[:limit]]
    return Page(items=items, next=str(items[-1].id) if len(rows) > limit else None)


@router.post("", status_code=201)
async def create_clip(body: ClipIn, principal: Exporter, session: DbSession, bus: Bus, ip: ClientIp) -> ClipOut:
    camera, now = await get_camera(session, body.camera_id), utcnow()
    defaults = await load_defaults(session)
    policy = effective(camera, defaults)
    if body.at is not None:
        if not camera.enabled or policy.mode == "off":
            raise ApiError(409, "not_recording", "A gravação desta câmera está desligada.")
        if body.at > now + timedelta(seconds=5):
            raise ApiError(422, "invalid", "Este horário ainda não chegou.", fields={"at": "Confira o horário."})
        kind, moment, start, end = "moment", body.at, body.at - policy.pre, body.at + policy.post
    else:
        assert body.started_at is not None and body.ended_at is not None  # garantido na validação
        kind, moment, start, end = "export", body.started_at, body.started_at, min(body.ended_at, now)
        check_period(start, end, MAX_EXPORT)
        if not await index.between(session, camera.id, start, end):
            raise ApiError(422, "empty", "Não há gravação neste período.")
    clip = clips.request(
        session, camera, kind=kind, occurred_at=moment, started_at=start, ended_at=end,
        title=(body.title or "").strip() or None, created_by=principal.user.id,
        expires_at=now + EXPORT_RETENTION if kind == "export" else None,
    )  # fmt: skip
    await session.flush()
    await session.refresh(clip)
    audit.record(
        session, "clip.created", user=principal.user, entity="clip", entity_id=clip.id, ip=ip,
        details={"name": camera.name, "from": start.isoformat(), "to": end.isoformat()},
    )  # fmt: skip
    await session.commit()
    await bus.publish(clips.REQUESTED, {"id": clip.id})
    return _out(clip, timedelta(days=defaults.clip_retention_days))


@router.get("/{clip_id}")
async def read_clip(clip_id: UUID, _: Viewer, session: DbSession) -> ClipOut:
    return _out(await _get(session, clip_id), await _retention(session))


@router.patch("/{clip_id}")
async def update_clip(
    clip_id: UUID, body: ClipUpdate, principal: Protector, session: DbSession, bus: Bus, ip: ClientIp
) -> ClipOut:
    clip = await _get(session, clip_id)
    if "title" in body.model_fields_set:
        clip.title = (body.title or "").strip() or None
    if body.protected is not None and body.protected != clip.protected:
        clip.protected = body.protected
        # Ao liberar, o prazo recomeça: um clipe antigo não some no minuto seguinte.
        clip.expires_at = None if body.protected else utcnow() + EXPORT_RETENTION
        audit.record(
            session, "clip.protected" if body.protected else "clip.released", user=principal.user, entity="clip",
            entity_id=clip.id, ip=ip, details={"name": clip.camera_name, "from": clip.started_at.isoformat()},
        )  # fmt: skip
    await session.commit()
    await session.refresh(clip)
    await bus.publish(
        "recording.clip", {"id": clip.id, "camera_id": clip.camera_id, "kind": clip.kind, "status": clip.status}
    )
    return _out(clip, await _retention(session))


@router.delete("/{clip_id}", status_code=204)
async def delete_clip(clip_id: UUID, principal: Remover, session: DbSession, bus: Bus, ip: ClientIp) -> None:
    clip = await _get(session, clip_id)
    if clip.protected:
        raise ApiError(409, "protected", "Este clipe está protegido. Libere antes de excluir.")
    audit.record(
        session, "clip.deleted", user=principal.user, entity="clip", entity_id=clip.id, ip=ip,
        details={"name": clip.camera_name, "from": clip.started_at.isoformat()},
    )  # fmt: skip
    session.add(StoragePurge(path=str(clip_folder(clip.id, clip.created_at))))
    data = {"id": clip.id, "camera_id": clip.camera_id, "kind": clip.kind, "status": "deleted"}
    await session.delete(clip)
    await session.commit()
    await bus.publish("recording.clip", data)


def _file_name(clip: Clip, zone: str) -> str:
    """Nome simples, com a câmera e o horário do local, que qualquer computador aceita."""
    plain = unicodedata.normalize("NFKD", clip.camera_name).encode("ascii", "ignore").decode()
    words = "-".join("".join(c if c.isalnum() else " " for c in plain).lower().split())
    return f"{words or 'camera'}_{clip.started_at.astimezone(ZoneInfo(zone)):%Y-%m-%d_%H-%M-%S}.mp4"


@router.get("/{clip_id}/{file}", response_class=Response)
async def clip_file(
    clip_id: UUID,
    file: Literal["video.mp4", "photo.jpg", "thumb.jpg"],
    principal: Viewer,
    session: DbSession,
    settings: AppSettings,
    ip: ClientIp,
    download: bool = False,
) -> Response:
    clip, name = await _get(session, clip_id), None
    # A foto sai logo depois do acontecimento, bem antes do vídeo.
    if clip.status != "ready" and file == "video.mp4":
        raise ApiError(409, "not_ready", "Este clipe ainda não está pronto.")
    if download:
        if not principal.can(Permission.RECORDINGS_EXPORT):
            raise ApiError(403, "forbidden", "Seu perfil não tem permissão para isso.")
        name = _file_name(clip, (await load_general(session)).timezone)
        if file != "video.mp4":
            name = name.removesuffix("mp4") + "jpg"
        audit.record(
            session, "clip.downloaded", user=principal.user, entity="clip", entity_id=clip.id, ip=ip,
            details={"name": clip.camera_name, "from": clip.started_at.isoformat(), "file": file},
        )  # fmt: skip
    path = clip_folder(clip.id, clip.created_at) / file
    kind = "video/mp4" if file == "video.mp4" else "image/jpeg"
    return send_file(settings, path, kind, download=name, seconds=86_400 if clip.status == "ready" else 30)
