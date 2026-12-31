"""Gravações: dias disponíveis, linha do tempo, reprodução e trechos protegidos."""

import json
from datetime import date, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import AwareDatetime, Field
from sqlalchemy import select

from backend.api.deps import AppSettings, Bus, ClientIp, DbSession, Principal, require
from backend.api.errors import ApiError, not_found
from backend.api.media import send_file
from backend.api.routers.cameras import get_camera
from backend.api.schemas import Input, Output
from backend.auth import audit
from backend.auth.permissions import Permission
from backend.core.clock import utcnow
from backend.database.models import Clip, RecordingLock, StoragePurge, User
from backend.recorder import index, timeline
from backend.recorder.files import Segment, cover, parse
from backend.recorder.state import STORAGE_KEY, UNKNOWN, board
from backend.recorder.storage import LOST, PURGE_REQUESTED
from backend.system.settings import load_general

router = APIRouter(prefix="/api/v1/recordings", tags=["gravações"])
Viewer = Annotated[Principal, Depends(require(Permission.RECORDINGS_VIEW))]
Protector = Annotated[Principal, Depends(require(Permission.RECORDINGS_PROTECT))]
Remover = Annotated[Principal, Depends(require(Permission.RECORDINGS_DELETE))]
Watcher = Annotated[Principal, Depends(require(Permission.SYSTEM_VIEW))]

Start = Annotated[AwareDatetime, Query(alias="from")]
End = Annotated[AwareDatetime, Query(alias="to")]
_MAX_TIMELINE = timedelta(days=8)
_MAX_PLAYLIST = timedelta(hours=26)
_VIEW_LOG_SECONDS = 3600


class LockIn(Input):
    camera_id: UUID
    started_at: AwareDatetime
    ended_at: AwareDatetime
    note: str | None = Field(default=None, max_length=200)


class LockOut(Output):
    id: UUID
    camera_id: UUID
    started_at: datetime
    ended_at: datetime
    note: str | None
    created_at: datetime
    created_by_name: str | None = None


class SpanOut(Output):
    started_at: datetime
    ended_at: datetime


class ClipMark(Output):
    id: UUID
    kind: str
    status: str
    title: str | None
    occurred_at: datetime
    started_at: datetime
    ended_at: datetime


class TimelineOut(Output):
    spans: list[SpanOut]
    locks: list[LockOut]
    clips: list[ClipMark]


def check_period(start: datetime, end: datetime, longest: timedelta) -> None:
    if end <= start:
        raise ApiError(422, "invalid", "O fim precisa vir depois do início.", fields={"to": "Confira o horário."})
    if end - start > longest:
        hours = round(longest.total_seconds() / 3600)
        raise ApiError(422, "invalid", f"Escolha um período de até {hours} horas.", fields={"to": "Período longo."})


@router.get("/status")
async def status(_: Watcher, bus: Bus) -> dict[str, Any]:
    """Situação da gravação de cada câmera."""
    return {"cameras": await board.read_all(bus.redis), "unknown": UNKNOWN}


async def _removing_lost(session: DbSession) -> bool:
    return bool(await session.scalar(select(StoragePurge.id).where(StoragePurge.path == LOST).limit(1)))


@router.get("/storage")
async def storage(_: Watcher, bus: Bus, session: DbSession) -> dict[str, Any] | None:
    """Ocupação do disco das gravações. ``null`` quando o gravador não está informando."""
    raw = await bus.redis.get(STORAGE_KEY)
    state = json.loads(raw) if raw else None
    if state and state.get("lost"):
        state["lost"]["removing"] = await _removing_lost(session)
    return state


@router.delete("/lost", status_code=202)
async def remove_lost(principal: Remover, session: DbSession, bus: Bus, ip: ClientIp) -> None:
    """Apaga do disco o que não pertence a nenhuma câmera nem vídeo do cadastro. Quem apaga é o gravador."""
    if await _removing_lost(session):
        return
    session.add(StoragePurge(path=LOST))
    audit.record(session, "recording.lost_deleted", user=principal.user, ip=ip)
    await session.commit()
    await bus.publish(PURGE_REQUESTED, {})


@router.get("/days")
async def days(camera_id: UUID, _: Viewer, session: DbSession) -> list[date]:
    """Dias com alguma gravação, no fuso do local."""
    await get_camera(session, camera_id)
    return await timeline.recorded_days(session, camera_id, (await load_general(session)).timezone)


@router.get("/timeline")
async def read_timeline(camera_id: UUID, start: Start, end: End, _: Viewer, session: DbSession) -> TimelineOut:
    check_period(start, end, _MAX_TIMELINE)
    await get_camera(session, camera_id)
    spans = await timeline.recorded_spans(session, camera_id, start, end)
    clips = await session.scalars(
        select(Clip)
        .where(Clip.camera_id == camera_id, Clip.started_at < end, Clip.ended_at > start)
        .order_by(Clip.occurred_at)
        .limit(2000)
    )
    return TimelineOut(
        spans=[SpanOut(started_at=s.started_at, ended_at=s.ended_at) for s in spans],
        locks=await _locks(session, camera_id, start, end),
        clips=[ClipMark.model_validate(clip) for clip in clips],
    )


@router.get("/playlist.m3u8", response_class=Response)
async def playlist(
    camera_id: UUID, start: Start, end: End, principal: Viewer, session: DbSession, bus: Bus, ip: ClientIp
) -> Response:
    check_period(start, end, _MAX_PLAYLIST)
    camera = await get_camera(session, camera_id)
    segments = cover(await index.between(session, camera_id, start, end))
    if not segments:
        raise not_found("Gravação neste período")
    # Assistir a uma gravação é acesso a dado pessoal: fica registrado, uma vez por hora para não inundar.
    key = f"sg:viewed:{principal.user.id}:{camera_id}"
    if await bus.redis.set(key, "1", ex=_VIEW_LOG_SECONDS, nx=True):
        audit.record(
            session, "recording.viewed", user=principal.user, entity="camera", entity_id=camera_id, ip=ip,
            details={"name": camera.name, "from": segments[0].started_at.isoformat()},
        )  # fmt: skip
    text = timeline.hls(segments, f"/api/v1/recordings/segments/{camera_id}/")
    return Response(text, media_type="application/vnd.apple.mpegurl")


@router.get("/segments/{camera_id}/{day}/{hour}/{name}", response_class=Response)
async def segment(camera_id: UUID, day: str, hour: str, name: str, _: Viewer, settings: AppSettings) -> Response:
    found = parse(camera_id, day, name)
    # O caminho é remontado a partir dos dados lidos: nada do que veio no endereço chega ao disco.
    if found is None or (item := Segment(camera_id, *found)).path.parts[-2] != hour:
        raise not_found("Trecho")
    return send_file(settings, item.path, "video/mp2t")


# ---------------------------------------------------------------- trechos protegidos


async def _locks(
    session: DbSession, camera_id: UUID | None, start: datetime | None = None, end: datetime | None = None
) -> list[LockOut]:
    query = (
        select(RecordingLock, User.full_name)
        .outerjoin(User, User.id == RecordingLock.created_by)
        .order_by(RecordingLock.started_at.desc())
        .limit(1000)
    )
    if camera_id:
        query = query.where(RecordingLock.camera_id == camera_id)
    if start and end:
        query = query.where(RecordingLock.started_at < end, RecordingLock.ended_at > start)
    rows = await session.execute(query)
    return [LockOut.model_validate(lock).model_copy(update={"created_by_name": name}) for lock, name in rows]


@router.get("/locks")
async def list_locks(_: Viewer, session: DbSession, camera_id: UUID | None = None) -> list[LockOut]:
    return await _locks(session, camera_id)


@router.post("/locks", status_code=201)
async def protect(body: LockIn, principal: Protector, session: DbSession, ip: ClientIp) -> LockOut:
    """Impede que a limpeza automática apague este trecho."""
    check_period(body.started_at, body.ended_at, timedelta(hours=24))
    camera = await get_camera(session, body.camera_id)
    if body.started_at > utcnow():
        raise ApiError(422, "invalid", "Este horário ainda não chegou.", fields={"started_at": "Confira a data."})
    if not await index.between(session, camera.id, body.started_at, body.ended_at):
        raise ApiError(422, "empty", "Não há gravação neste período para proteger.")
    lock = RecordingLock(
        camera_id=camera.id, started_at=body.started_at, ended_at=body.ended_at,
        note=(body.note or "").strip() or None, created_by=principal.user.id,
    )  # fmt: skip
    session.add(lock)
    await session.flush()
    audit.record(
        session, "recording.locked", user=principal.user, entity="camera", entity_id=camera.id, ip=ip,
        details={"name": camera.name, "from": body.started_at.isoformat(), "to": body.ended_at.isoformat()},
    )  # fmt: skip
    return LockOut.model_validate(lock).model_copy(update={"created_by_name": principal.user.full_name})


@router.delete("/locks/{lock_id}", status_code=204)
async def unprotect(lock_id: UUID, principal: Protector, session: DbSession, ip: ClientIp) -> None:
    lock = await session.get(RecordingLock, lock_id)
    if lock is None:
        raise not_found("Trecho protegido")
    camera = await get_camera(session, lock.camera_id)
    audit.record(
        session, "recording.unlocked", user=principal.user, entity="camera", entity_id=camera.id, ip=ip,
        details={"name": camera.name, "from": lock.started_at.isoformat(), "to": lock.ended_at.isoformat()},
    )  # fmt: skip
    await session.delete(lock)
