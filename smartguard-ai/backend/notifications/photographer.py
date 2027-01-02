"""Escolhe a foto de um acontecimento: a melhor que existe neste momento."""

import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path

from redis.asyncio import Redis
from sqlalchemy import select

from backend.cameras import state
from backend.cameras.media import snapshot
from backend.cameras.sources import best_source, camera_sources
from backend.core.clock import utcnow
from backend.core.crypto import SecretUnreadableError
from backend.database.models import BehaviorEvent, Camera, Clip, ObjectTrack
from backend.database.session import Database
from backend.notifications.media import MediaDesk

# A cena de um acontecimento chega ao disco em um ou dois segundos. O alerta não espera mais do que isto por ela.
PHOTO_WITHIN = timedelta(seconds=10)
# Até quando a câmera de agora ainda mostra, mais ou menos, o que aconteceu.
_STILL_THERE = timedelta(minutes=1)


class NotYet(Exception):
    """Falta a foto, que deve chegar em instantes."""


class Photographer:
    def __init__(self, db: Database, redis: Redis, desk: MediaDesk, rtsp_url: str) -> None:
        self.db = db
        self.redis = redis
        self.desk = desk
        self.rtsp_url = rtsp_url

    async def best(
        self, event: BehaviorEvent, clip: Clip | None, track: ObjectTrack | None, *, since: datetime, name: str
    ) -> Path | None:
        """A cena do instante ou, se ela não existir, o que mais se aproxima dela.

        ``since`` é quando se começou a esperar por ela. Quem pede com o mesmo ``name`` recebe a mesma foto.
        """
        if picture := await self.desk.scene(event, clip):
            return picture
        now = utcnow()
        coming = clip is not None and clip.status in ("waiting", "processing")
        if coming and now < max(event.occurred_at, since) + PHOTO_WITHIN:
            raise NotYet

        async def still_there() -> Path | None:
            recent = event.camera_id and now - event.occurred_at < _STILL_THERE
            return await self.live(event.camera_id, name) if recent else None

        return await self.desk.around(event, clip, track, still_there)

    async def live(self, camera_id: uuid.UUID, name: str, camera: Camera | None = None) -> Path | None:
        """Uma foto de agora, pela central de vídeo."""
        if camera is None:
            async with self.db.session() as session:
                camera = await session.get(Camera, camera_id)
        if camera is None or not camera.enabled:
            return None
        try:
            source = best_source(camera_sources(camera), "main").name
        except (KeyError, SecretUnreadableError):
            return None  # o serviço de câmeras já mostra o motivo
        return await self.desk.live(name, lambda: snapshot(self.rtsp_url, source, seconds=6))

    async def sample(self, name: str, allowed: Sequence[uuid.UUID] = ()) -> tuple[Path, str] | None:
        """Uma foto de agora de alguma câmera no ar, e o nome da câmera. Serve para os testes de envio."""
        statuses = await state.board.read_all(self.redis)
        online = [uuid.UUID(key) for key, value in statuses.items() if value["status"] == "online"]
        query = select(Camera).where(Camera.enabled, Camera.id.in_(online)).order_by(Camera.name).limit(1)
        if allowed:
            query = query.where(Camera.id.in_(allowed))
        async with self.db.session() as session:
            camera = await session.scalar(query)
        picture = await self.live(camera.id, name, camera) if camera else None
        return (picture, camera.name) if camera and picture else None
