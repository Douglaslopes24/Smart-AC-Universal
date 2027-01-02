"""Os acontecimentos, de comportamento e do ambiente: lista, detalhes, fotos e contagens."""

import asyncio
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Response
from pydantic import AwareDatetime

from backend.api.deps import AppSettings, DbSession, Principal, require
from backend.api.errors import ApiError, not_found
from backend.api.media import send_file
from backend.api.routers.cameras import get_camera
from backend.api.routers.recordings import End, Start, check_period
from backend.api.schemas import Output, Page
from backend.auth.permissions import Permission
from backend.behavior import history
from backend.behavior.catalog import Family
from backend.behavior.events import summary
from backend.behavior.policy import CAMERA_RULES  # também registra os ajustes de comportamento no painel
from backend.behavior.registry import OCCURRENCES
from backend.core.clock import utcnow
from backend.database.models import BehaviorEvent, Clip, ObjectTrack
from backend.recorder.files import AFTERWARDS, SAME_MOMENT, clip_folder
from backend.risk_engine.assessment import Theme, theme_of
from backend.risk_engine.levels import LEVELS, Level
from backend.risk_engine.policy import WEIGHTS  # também registra os ajustes da nota no painel
from backend.system.settings import load_general
from backend.tracking.files import photo_path

router = APIRouter(prefix="/api/v1/behavior", tags=["comportamento"])
Viewer = Annotated[Principal, Depends(require(Permission.INCIDENTS_VIEW))]
Analyst = Annotated[Principal, Depends(require(Permission.ANALYTICS_VIEW))]

_MAX_MARKS = timedelta(days=8)
_MAX_ACTIVITY = timedelta(days=366)


class RuleOut(Output):
    key: str
    label: str
    description: str
    experimental: bool
    # "behavior" é o que alguém fez. "environment" é fogo, fumaça, água e sensores.
    family: Family
    # Pode ser desligado em uma câmera. Os outros só existem em zonas desenhadas para eles.
    by_camera: bool
    # Quanto soma à nota de risco, se ninguém mudou, e em que assunto entra.
    points: int
    theme: Theme


class EventOut(Output):
    id: UUID
    # Um acontecimento de sensor pode não ter câmera por perto. Um de câmera não tem sensor.
    camera_id: UUID | None
    camera_name: str | None
    sensor_id: UUID | None
    sensor_name: str | None
    environment_name: str | None
    is_simulation: bool
    zone_id: UUID | None
    zone_name: str | None
    zone_kind: str | None
    rule: str
    stage: str
    level: Level
    experimental: bool
    notify: bool
    kind: str
    track_id: UUID | None
    started_at: datetime
    occurred_at: datetime
    ended_at: datetime
    active: bool
    confirmed_at: datetime | None
    box: list[float] | None
    details: dict[str, Any]
    clip_id: UUID | None
    incident_id: UUID | None
    title: str
    text: str


class MarkOut(Output):
    id: UUID
    occurred_at: datetime
    ended_at: datetime
    level: Level
    title: str
    # Vídeo do momento. Acontecimentos próximos dividem o mesmo.
    clip_id: UUID | None


class ZoneTotalOut(Output):
    zone_id: UUID
    camera_id: UUID
    visits: int
    ab: int
    ba: int
    average: float
    longest: float


class CrossedOut(Output):
    zone_id: UUID
    name: str
    kind: str
    entered_at: datetime
    left_at: datetime
    side: Literal["ab", "ba"] | None


def event_out(event: BehaviorEvent) -> EventOut:
    return EventOut.model_validate(summary(event))


@router.get("/rules")
async def rules(_: Viewer) -> list[RuleOut]:
    """Tudo o que o sistema procura."""
    return [
        RuleOut(
            key=item.key, label=item.label, description=item.description, experimental=item.experimental,
            family=item.family, by_camera=item.key in CAMERA_RULES, points=WEIGHTS[item.key],
            theme=theme_of(item.key),
        )
        for item in OCCURRENCES.values()
    ]  # fmt: skip


def read_cursor(value: str) -> tuple[datetime, UUID]:
    try:
        at, _, event_id = value.partition("_")
        return datetime.fromisoformat(at), UUID(event_id)
    except ValueError as exc:
        raise ApiError(422, "invalid", "Página inválida. Abra a lista de novo.") from exc


@router.get("/events")
async def list_events(
    _: Viewer,
    session: DbSession,
    camera_id: UUID | None = None,
    zone_id: UUID | None = None,
    rule: Annotated[list[str] | None, Query(max_length=40)] = None,
    level: Level = LEVELS[0],
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    cursor: Annotated[str | None, Query(max_length=80)] = None,
) -> Page[EventOut]:
    """``level`` é o menor nível que interessa."""
    rows = await history.page(
        session, camera_id=camera_id, zone_id=zone_id, rules=rule, level=level, since=since, until=until,
        after=read_cursor(cursor) if cursor else None, limit=limit + 1,
    )  # fmt: skip
    items = [event_out(row) for row in rows[:limit]]
    more = len(rows) > limit
    return Page(items=items, next=f"{items[-1].occurred_at.isoformat()}_{items[-1].id}" if more else None)


@router.get("/events/marks")
async def marks(camera_id: UUID, start: Start, end: End, _: Viewer, session: DbSession) -> list[MarkOut]:
    """Acontecimentos de uma câmera, para a linha do tempo das gravações."""
    check_period(start, end, _MAX_MARKS)
    await get_camera(session, camera_id)
    return [MarkOut.model_validate(mark) for mark in await history.marks(session, camera_id, start, end)]


@router.get("/today")
async def today(_: Viewer, session: DbSession) -> dict[str, Any]:
    """Acontecimentos desde a meia-noite do local, por nível, por comportamento e por câmera."""
    zone = ZoneInfo((await load_general(session)).timezone)
    midnight = utcnow().astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    levels: dict[str, int] = dict.fromkeys(LEVELS, 0)
    by_rule: dict[str, int] = {}
    cameras: dict[str, int] = {}
    for camera_id, rule, level, count in await history.counts_since(session, midnight):
        levels[level] += count
        by_rule[rule] = by_rule.get(rule, 0) + count
        if camera_id:
            cameras[str(camera_id)] = cameras.get(str(camera_id), 0) + count
    return {
        "since": midnight, "total": sum(levels.values()), "levels": levels, "rules": by_rule, "cameras": cameras,
    }  # fmt: skip


@router.get("/zones")
async def zone_activity(
    start: Start, end: End, _: Analyst, session: DbSession, camera_id: UUID | None = None
) -> list[ZoneTotalOut]:
    """Quantas vezes cada zona recebeu alguém no período e por quanto tempo."""
    check_period(start, end, _MAX_ACTIVITY)
    return [ZoneTotalOut.model_validate(item) for item in await history.zone_totals(session, start, end, camera_id)]


async def _get(session: DbSession, event_id: UUID) -> BehaviorEvent:
    event = await session.get(BehaviorEvent, event_id)
    if event is None:
        raise not_found("Acontecimento")
    return event


@router.get("/events/{event_id}")
async def read_event(event_id: UUID, _: Viewer, session: DbSession) -> EventOut:
    return event_out(await _get(session, event_id))


class SceneOut(Output):
    # Onde desenhar o contorno na imagem inteira. Nulo quando ela é de outro instante.
    box: list[float] | None


@router.get("/events/{event_id}/scene")
async def scene(event_id: UUID, _: Viewer, session: DbSession, settings: AppSettings) -> SceneOut:
    """Diz se a foto do vídeo serve para apontar o que aconteceu. Ela pode ser de outro acontecimento, ou ter sido
    tirada ao vivo, segundos depois: até lá uma pessoa já andou, mas um fogo não."""
    event = await _get(session, event_id)
    clip = await session.get(Clip, event.clip_id) if event.clip_id else None
    if clip is None or abs(clip.occurred_at - event.occurred_at) > SAME_MOMENT:
        return SceneOut(box=None)
    mark = settings.data_dir / clip_folder(clip.id, clip.created_at) / AFTERWARDS
    moved = event.track_id is not None and await asyncio.to_thread(mark.exists)
    return SceneOut(box=None if moved else event.box)


@router.get("/events/{event_id}/photo.jpg", response_class=Response)
async def photo(
    event_id: UUID,
    _: Viewer,
    session: DbSession,
    settings: AppSettings,
    number: Annotated[int | None, Query(alias="pass", ge=0)] = None,
) -> Response:
    """Foto de quem estava em cena. ``pass`` escolhe uma das passagens anteriores de um acontecimento repetido."""
    event = await _get(session, event_id)
    track_id = event.track_id
    if number is not None:
        passes = event.details.get("passes") or []
        if number >= len(passes):
            raise not_found("Foto")
        track_id = UUID(passes[number][0])
    track = await session.get(ObjectTrack, track_id) if track_id else None
    if track is not None and track.photo:
        # A foto melhora enquanto a pessoa está em cena: só depois ela pode ficar guardada no navegador.
        seconds = 30 if track.active else 86_400
        path = photo_path(track.id, track.camera_id, track.started_at)
        return send_file(settings, path, "image/jpeg", seconds=seconds)
    # As passagens vencem antes dos vídeos, e o que é do ambiente não tem passagem: resta a imagem do momento.
    clip = await session.get(Clip, event.clip_id) if event.clip_id and number is None else None
    if clip is None:
        raise not_found("Foto")
    path = clip_folder(clip.id, clip.created_at) / "thumb.jpg"
    return send_file(settings, path, "image/jpeg", seconds=86_400 if clip.status == "ready" else 30)
