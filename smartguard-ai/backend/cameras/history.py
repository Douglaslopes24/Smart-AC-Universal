"""Quanto tempo cada câmera ficou sem imagem."""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.clock import utcnow
from backend.database.models import Camera, CameraStatusEvent


@dataclass(frozen=True, slots=True)
class Downtime:
    camera_id: uuid.UUID
    # Segundos em que a câmera já existia, e quantos deles ela passou fora do ar.
    watched: int
    offline: int
    drops: int


def measure(
    events: list[tuple[datetime, str]], start: datetime, end: datetime, *, following: bool
) -> tuple[int, int]:
    """(segundos fora do ar, quedas) entre ``start`` e ``end``. ``events`` vai do mais antigo para o mais novo.

    ``following``: a câmera continua sendo acompanhada. Sem isso, não se sabe o que houve depois da última notícia.
    """
    offline, drops = 0.0, 0
    for (at, status), after in pairwise([*events, None]):
        if status != "offline" or at >= end:
            continue
        back = after[0] if after else end if following else at
        if back <= start:
            continue
        drops += at >= start
        offline += (min(back, end) - max(at, start)).total_seconds()
    return round(offline), drops


async def downtime(session: AsyncSession, start: datetime, end: datetime) -> list[Downtime]:
    end = min(end, utcnow())
    event = CameraStatusEvent
    # A última notícia antes do período diz como a câmera estava quando ele começou.
    before = select(func.max(event.id)).where(event.at < start).group_by(event.camera_id)
    rows = await session.execute(
        select(event.camera_id, event.at, event.status)
        .where((event.id.in_(before)) | ((event.at >= start) & (event.at < end))).order_by(event.id)
    )  # fmt: skip
    told: dict[uuid.UUID, list[tuple[datetime, str]]] = defaultdict(list)
    for camera_id, at, status in rows:
        told[camera_id].append((at, status))
    found = []
    for camera in await session.scalars(select(Camera)):
        began = max(start, camera.created_at)
        offline, drops = measure(told[camera.id], began, end, following=camera.enabled)
        found.append(Downtime(camera.id, max(0, round((end - began).total_seconds())), offline, drops))
    return found
