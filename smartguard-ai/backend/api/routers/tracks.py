"""Passagens de pessoas, veículos e animais, e a situação da análise de imagens."""

import json
from datetime import date, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Response
from pydantic import AwareDatetime

from backend.api.deps import AppSettings, Bus, DbSession, Principal, require
from backend.api.errors import ApiError, not_found
from backend.api.media import send_file
from backend.api.routers.behavior import CrossedOut, EventOut, event_out
from backend.api.routers.cameras import get_camera
from backend.api.routers.recordings import End, Start, check_period
from backend.api.schemas import Output, Page
from backend.auth.permissions import Permission
from backend.behavior import history as behavior
from backend.core.clock import utcnow
from backend.database.models import ObjectTrack
from backend.detection import policy  # noqa: F401  registra os ajustes de IA no painel
from backend.detection.catalog import Group, kinds_of
from backend.detection.state import ENGINE_KEY, UNKNOWN, board
from backend.system.settings import load_general
from backend.tracking import history
from backend.tracking.files import photo_path

router = APIRouter(prefix="/api/v1", tags=["análise de imagens"])
Viewer = Annotated[Principal, Depends(require(Permission.LIVE_VIEW))]
Analyst = Annotated[Principal, Depends(require(Permission.ANALYTICS_VIEW))]
Replayer = Annotated[Principal, Depends(require(Permission.RECORDINGS_VIEW))]

_MAX_MARKS = timedelta(days=8)
_MAX_HOURS = timedelta(days=31)
_MAX_DAYS = timedelta(days=800)


class TrackOut(Output):
    id: UUID
    camera_id: UUID
    engine: str
    number: int
    kind: str
    score: float
    started_at: datetime
    ended_at: datetime
    active: bool
    still_ms: int
    moved: float
    distance: float
    top_speed: float
    heading: int | None
    photo: bool


class TrackDetail(TrackOut):
    path: list[Any]
    # Zonas por onde passou, na ordem, e o que o motor de comportamento percebeu.
    zones: list[CrossedOut] = []
    events: list[EventOut] = []


class MarkOut(Output):
    group: str
    started_at: datetime
    ended_at: datetime
    count: int


class BucketOut(Output):
    start: datetime
    kind: str
    passages: int
    peak: int
    seconds: int


class CameraTotalOut(Output):
    camera_id: UUID
    kind: str
    passages: int
    peak: int
    seconds: int


@router.get("/detection/status")
async def status(_: Viewer, bus: Bus) -> dict[str, Any]:
    """Modelo, equipamento, carga e situação de cada câmera. ``engine`` vem vazio se o serviço está parado."""
    engine = await bus.redis.get(ENGINE_KEY)
    return {
        "engine": json.loads(engine) if engine else None,
        "cameras": await board.read_all(bus.redis),
        "unknown": UNKNOWN,
    }


def _cursor(value: str) -> tuple[datetime, UUID]:
    try:
        at, _, track_id = value.partition("_")
        return datetime.fromisoformat(at), UUID(track_id)
    except ValueError as exc:
        raise ApiError(422, "invalid", "Página inválida. Abra a lista de novo.") from exc


@router.get("/tracks")
async def list_tracks(
    _: Analyst,
    session: DbSession,
    camera_id: UUID | None = None,
    group: Annotated[list[Group] | None, Query()] = None,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
    parked: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    cursor: Annotated[str | None, Query(max_length=80)] = None,
) -> Page[TrackOut]:
    """``parked`` inclui veículos, animais e objetos que não saíram do lugar."""
    rows = await history.page(
        session, camera_id=camera_id, kinds=kinds_of(group) if group else None, since=since, until=until,
        parked=parked, after=_cursor(cursor) if cursor else None, limit=limit + 1,
    )  # fmt: skip
    items = [TrackOut.model_validate(row) for row in rows[:limit]]
    more = len(rows) > limit
    return Page(items=items, next=f"{items[-1].started_at.isoformat()}_{items[-1].id}" if more else None)


@router.get("/tracks/marks")
async def marks(camera_id: UUID, start: Start, end: End, _: Replayer, session: DbSession) -> list[MarkOut]:
    """Períodos com alguém ou algo em cena, para a linha do tempo das gravações."""
    check_period(start, end, _MAX_MARKS)
    await get_camera(session, camera_id)
    return [MarkOut.model_validate(mark) for mark in await history.marks(session, camera_id, start, end)]


@router.get("/tracks/today")
async def today(_: Viewer, session: DbSession) -> dict[str, Any]:
    """Passagens desde a meia-noite do local, por câmera e no total."""
    zone = ZoneInfo((await load_general(session)).timezone)
    midnight = utcnow().astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    cameras = await history.counts_since(session, midnight)
    total: dict[str, int] = {}
    for counts in cameras.values():
        for kind, count in counts.items():
            total[kind] = total.get(kind, 0) + count
    return {"since": midnight, "total": total, "cameras": cameras}


@router.get("/tracks/activity")
async def activity(
    start: Start,
    end: End,
    _: Analyst,
    session: DbSession,
    by: Literal["hour", "day"] = "hour",
    camera_id: UUID | None = None,
) -> list[BucketOut]:
    """Movimento por hora ou por dia. Continua disponível depois que as passagens vencem."""
    check_period(start, end, _MAX_HOURS if by == "hour" else _MAX_DAYS)
    zone = (await load_general(session)).timezone
    found = await history.buckets(session, since=start, until=end, by=by, zone=zone, camera_id=camera_id)
    return [BucketOut.model_validate(bucket) for bucket in found]


@router.get("/tracks/days")
async def days(_: Analyst, session: DbSession, camera_id: UUID | None = None) -> list[date]:
    """Dias com movimento, para o calendário."""
    return await history.days(session, (await load_general(session)).timezone, camera_id)


@router.get("/tracks/cameras")
async def cameras(start: Start, end: End, _: Analyst, session: DbSession) -> list[CameraTotalOut]:
    """Movimento de cada câmera no período, para comparar uma com a outra."""
    check_period(start, end, _MAX_DAYS)
    return [CameraTotalOut.model_validate(total) for total in await history.camera_totals(session, start, end)]


async def _get(session: DbSession, track_id: UUID) -> ObjectTrack:
    track = await session.get(ObjectTrack, track_id)
    if track is None:
        raise not_found("Passagem")
    return track


@router.get("/tracks/{track_id}")
async def read_track(track_id: UUID, principal: Analyst, session: DbSession) -> TrackDetail:
    track = TrackDetail.model_validate(await _get(session, track_id))
    track.zones = [CrossedOut.model_validate(item) for item in await behavior.zones_of(session, track_id)]
    if principal.can(Permission.INCIDENTS_VIEW):
        track.events = [event_out(event) for event in await behavior.of_track(session, track_id)]
    return track


@router.get("/tracks/{track_id}/photo.jpg", response_class=Response)
async def photo(track_id: UUID, _: Analyst, session: DbSession, settings: AppSettings) -> Response:
    track = await _get(session, track_id)
    # A foto melhora enquanto o objeto está em cena: só depois ela pode ficar guardada no navegador.
    seconds = 30 if track.active else 86_400
    return send_file(
        settings, photo_path(track.id, track.camera_id, track.started_at), "image/jpeg", seconds=seconds
    )
