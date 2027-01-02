"""Padrões do local: horários de maior movimento, tempo de permanência, idas e vindas e um resumo por câmera."""

from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query

from backend.api.deps import DbSession, Principal, require
from backend.api.routers.recordings import End, Start, check_period
from backend.api.routers.tracks import TrackOut
from backend.api.schemas import Output
from backend.auth.permissions import Permission
from backend.behavior import history as behavior
from backend.cameras import history as cameras
from backend.core.clock import utcnow
from backend.detection.catalog import Group, kinds_of
from backend.detection.policy import DetectionSettings
from backend.risk_engine import history as risk
from backend.system.settings import load, load_general
from backend.tracking import history

router = APIRouter(prefix="/api/v1/analysis", tags=["análise"])
Analyst = Annotated[Principal, Depends(require(Permission.ANALYTICS_VIEW))]

_MAX_STAYS = timedelta(days=100)
_MAX_REPEATS = timedelta(days=400)


class SlotOut(Output):
    weekday: int
    hour: int
    kind: str
    passages: int


class RhythmOut(Output):
    # Primeiro e último dia da conta. O dia de hoje fica de fora, porque ainda não terminou.
    first: date
    last: date
    # Dias observados de segunda a domingo. A média de uma hora é a soma dela dividida por este número.
    days: list[int]
    slots: list[SlotOut]


class StaysOut(Output):
    # Por quantos dias as passagens ficam guardadas. Um período maior só enxerga esses.
    kept_days: int
    # Limites em segundos entre uma contagem e a seguinte.
    steps: list[int]
    counts: list[int]
    median: float
    longest: list[TrackOut]


class RepeatOut(Output):
    camera_id: UUID | None
    camera_name: str | None
    zone_id: UUID | None
    zone_name: str | None
    rule: str
    events: int
    most: int | None
    interval: float | None


class TimeOut(Output):
    start: datetime
    count: int


class RepeatsOut(Output):
    times: list[TimeOut]
    places: list[RepeatOut]


class CameraSummaryOut(Output):
    camera_id: UUID
    levels: dict[str, int]
    incidents: int
    watched: int
    offline: int
    drops: int


@router.get("/rhythm")
async def rhythm(
    _: Analyst,
    session: DbSession,
    weeks: Annotated[int, Query(ge=1, le=52)] = 4,
    camera_id: UUID | None = None,
) -> RhythmOut:
    """Movimento por dia da semana e hora, nas últimas semanas completas."""
    name = (await load_general(session)).timezone
    today = utcnow().astimezone(ZoneInfo(name)).replace(hour=0, minute=0, second=0, microsecond=0)
    since = today - timedelta(weeks=weeks)
    days, slots = await history.rhythm(session, since=since, until=today, zone=name, camera_id=camera_id)
    return RhythmOut(
        first=since.date(), last=today.date() - timedelta(days=1), days=days,
        slots=[SlotOut.model_validate(slot) for slot in slots],
    )  # fmt: skip


@router.get("/stays")
async def stays(
    start: Start, end: End, _: Analyst, session: DbSession, group: Group = "person", camera_id: UUID | None = None
) -> StaysOut:
    """Por quanto tempo cada um ficou à vista. Só existe enquanto as passagens estão guardadas."""
    check_period(start, end, _MAX_STAYS)
    found = await history.stays(session, since=start, until=end, kinds=kinds_of([group]), camera_id=camera_id)
    kept = (await load(session, "detection", DetectionSettings)).history_days
    return StaysOut(
        kept_days=kept, steps=list(history.STAYS), counts=found.counts, median=found.median,
        longest=[TrackOut.model_validate(track) for track in found.longest],
    )  # fmt: skip


@router.get("/repeats")
async def repeats(
    start: Start,
    end: End,
    _: Analyst,
    session: DbSession,
    by: Literal["hour", "day"] = "day",
    camera_id: UUID | None = None,
) -> RepeatsOut:
    """Passagens repetidas, vai e vem, aproximações e circulação por várias áreas."""
    check_period(start, end, _MAX_REPEATS)
    zone = (await load_general(session)).timezone
    times, places = await behavior.repeats(session, since=start, until=end, by=by, zone=zone, camera_id=camera_id)
    return RepeatsOut(
        times=[TimeOut(start=at, count=count) for at, count in times],
        places=[RepeatOut.model_validate(place) for place in places],
    )


@router.get("/cameras")
async def by_camera(start: Start, end: End, _: Analyst, session: DbSession) -> list[CameraSummaryOut]:
    """Acontecimentos, incidentes e tempo sem imagem de cada câmera."""
    check_period(start, end, _MAX_REPEATS)
    levels = await behavior.levels_by_camera(session, start, end)
    incidents = await risk.by_camera(session, start, end)
    return [
        CameraSummaryOut(
            camera_id=item.camera_id, levels=levels.get(item.camera_id, {}),
            incidents=incidents.get(item.camera_id, 0), watched=item.watched, offline=item.offline,
            drops=item.drops,
        )
        for item in await cameras.downtime(session, start, end)
    ]  # fmt: skip
