"""Escreve cada mensagem na hora de enviar, com as coisas como estão naquele momento."""

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, cast

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.cameras import state as cameras_state
from backend.cameras.media import snapshot
from backend.cameras.sources import best_source, camera_sources
from backend.core.clock import utcnow
from backend.core.crypto import SecretUnreadableError
from backend.database.models import BehaviorEvent, Camera, Clip, Incident, Notification, ObjectTrack, Recipient
from backend.database.session import Database
from backend.notifications import message
from backend.notifications.decision import shown
from backend.notifications.delivery import Button, Keyboard, Outgoing
from backend.notifications.media import MediaDesk
from backend.notifications.message import Place, Text
from backend.notifications.policy import AlertSettings, Reason, wants_of
from backend.risk_engine import history
from backend.risk_engine.retention import DISMISSED
from backend.system import settings as system_settings

logger = logging.getLogger(__name__)

# A cena de um acontecimento chega ao disco em um ou dois segundos. O alerta não espera mais do que isto por ela.
PHOTO_WITHIN = timedelta(seconds=10)
# Até quando a câmera de agora ainda mostra, mais ou menos, o que aconteceu.
_STILL_THERE = timedelta(minutes=1)
# Os níveis em que a mensagem chega sem tocar.
_SILENT = ("info", "attention")
PAUSE_MINUTES = 60


class Withdrawn(Exception):
    """Não precisa mais ser enviada. O texto diz por quê."""


class NotYet(Exception):
    """Falta a foto, que deve chegar em instantes."""


@dataclass(frozen=True, slots=True)
class Ready:
    address: str
    out: Outgoing
    # O que gravar na linha da mensagem depois do envio.
    values: dict[str, Any]


def keyboard(incident: Incident, *, can_answer: bool, link: str) -> Keyboard:
    """Os botões de um alerta. Depois de conferido, resta só o atalho para o painel."""
    shortcut = (Button("Abrir no painel", url=link),) if link else ()
    if not can_answer or incident.review != "pending":
        return (shortcut,) if shortcut else ()
    number = incident.id.hex
    return (
        (Button("Aconteceu de verdade", data=f"r:{number}:c"),),
        (Button("Era algo normal", data=f"r:{number}:h"), Button("Foi engano", data=f"r:{number}:m")),
        (Button("Silenciar por 1 hora", data=f"s:{PAUSE_MINUTES}"), *shortcut),
    )


class Composer:
    def __init__(self, db: Database, redis: Redis, desk: MediaDesk, rtsp_url: str) -> None:
        self.db = db
        self.redis = redis
        self.desk = desk
        self.rtsp_url = rtsp_url

    async def prepare(self, row: Notification) -> Ready:
        """Pode levar alguns segundos, com uma foto ou um vídeo para preparar."""
        match row.kind:
            case "incident":
                return await self._incident(row)
            case "video":
                return await self._video(row)
            case _:
                return await self._notice(row)

    async def _place(self, session: AsyncSession) -> Place:
        return Place.of(await system_settings.load_general(session))

    async def _recipient(self, session: AsyncSession, row: Notification) -> Recipient:
        recipient = await session.get(Recipient, row.recipient_id) if row.recipient_id else None
        if recipient is None:
            raise Withdrawn("O destinatário foi excluído.")
        if not recipient.enabled and row.kind != "test":
            raise Withdrawn("O destinatário foi desligado.")
        return recipient

    # ------------------------------------------------------------ incidentes

    async def _incident(self, row: Notification) -> Ready:
        now = utcnow()
        async with self.db.session() as session:
            recipient = await self._recipient(session, row)
            wants = wants_of(recipient)
            incident = await session.get(Incident, row.incident_id) if row.incident_id else None
            if incident is None:
                raise Withdrawn("O incidente já foi apagado.")
            if incident.review in DISMISSED:
                raise Withdrawn("Alguém conferiu e descartou antes do envio.")
            if wants.paused_until and now < wants.paused_until and incident.theme != "fire":
                raise Withdrawn("Esta conversa está silenciada.")
            events = [event for event in await history.events_of(session, incident.id) if wants.may_see(event)]
            lead = self._lead(row, shown(wants, incident, events), events)
            if lead is None:
                raise Withdrawn("Os acontecimentos já foram apagados.")
            clip = await session.get(Clip, lead.clip_id) if lead.clip_id else None
            track = await session.get(ObjectTrack, lead.track_id) if lead.track_id else None
            settings = await system_settings.load(session, "alerts", AlertSettings)
            place = await self._place(session)
        reason = cast(Reason, row.details.get("reason", "first"))
        photo = await self._photo(row, reason, lead, clip, track) if recipient.photo else None
        text = message.about_incident(incident, lead, events, reason=reason, now=now, place=place)
        link = message.link_to(settings.panel_url, incident.id)
        out = Outgoing(
            message.reviewed(text, incident, now=now, place=place), photo=photo, link=link,
            keyboard=keyboard(incident, can_answer=recipient.can_answer, link=link),
            silent=incident.level in _SILENT,
        )  # fmt: skip
        values = {
            "level": incident.level, "title": incident.title, "event_id": lead.id, "review": incident.review,
            "happened_at": lead.occurred_at, "body": message.plain(out.text),
        }  # fmt: skip
        return Ready(recipient.address, out, values)

    async def _photo(
        self, row: Notification, reason: Reason, lead: BehaviorEvent, clip: Clip | None, track: ObjectTrack | None
    ) -> Path | None:
        now = utcnow()

        async def live() -> Path | None:
            # Todos os que recebem este aviso recebem a mesma foto.
            return await self._live(lead.camera_id, row.key.replace(":", "-")) if lead.camera_id else None

        async def still_there() -> Path | None:
            return await live() if now - lead.occurred_at < _STILL_THERE else None

        if reason == "again" and lead.active and (picture := await live()):
            # Interessa como está agora, e não como estava quando começou.
            return picture
        if picture := await self.desk.scene(lead, clip):
            return picture
        coming = clip is not None and clip.status in ("waiting", "processing")
        if coming and now < max(lead.occurred_at, row.created_at) + PHOTO_WITHIN:
            raise NotYet
        return await self.desk.around(lead, clip, track, still_there)

    @staticmethod
    def _lead(
        row: Notification, usual: BehaviorEvent | None, events: Sequence[BehaviorEvent]
    ) -> BehaviorEvent | None:
        """Um aviso repetido mostra o que continua acontecendo. Os outros, o que é mais grave agora."""
        if row.details.get("reason") == "again":
            return next((event for event in events if event.id == row.event_id), usual)
        return usual

    async def refreshed(self, row: Notification) -> tuple[Text, Keyboard, str] | None:
        """Texto, botões e conclusão de um alerta já enviado, como estão agora. Nulo se não há mais o que mudar."""
        now = utcnow()
        async with self.db.session() as session:
            recipient = await session.get(Recipient, row.recipient_id) if row.recipient_id else None
            incident = await session.get(Incident, row.incident_id) if row.incident_id else None
            if recipient is None or incident is None:
                return None
            events = await history.events_of(session, incident.id)
            events = [event for event in events if wants_of(recipient).may_see(event)]
            lead = next((event for event in events if event.id == row.event_id), None)
            if lead is None:
                return None
            settings = await system_settings.load(session, "alerts", AlertSettings)
            place = await self._place(session)
        reason = cast(Reason, row.details.get("reason", "first"))
        text = message.about_incident(incident, lead, events, reason=reason, now=now, place=place)
        text = message.reviewed(text, incident, now=now, place=place)
        link = message.link_to(settings.panel_url, incident.id)
        return text, keyboard(incident, can_answer=recipient.can_answer, link=link), incident.review

    # ------------------------------------------------------------ vídeo

    async def _video(self, row: Notification) -> Ready:
        now = utcnow()
        async with self.db.session() as session:
            recipient = await self._recipient(session, row)
            alert = await session.get(Notification, row.parent_id) if row.parent_id else None
            incident = await session.get(Incident, row.incident_id) if row.incident_id else None
            event = await session.get(BehaviorEvent, row.event_id) if row.event_id else None
            clip = await session.get(Clip, row.clip_id) if row.clip_id else None
            place = await self._place(session)
        if event is None or clip is None or clip.status != "ready":
            raise Withdrawn("O vídeo já foi apagado.")
        if incident is not None and incident.review in DISMISSED:
            raise Withdrawn("Alguém conferiu e descartou antes do envio.")
        if recipient.paused_until and now < recipient.paused_until and (not incident or incident.theme != "fire"):
            raise Withdrawn("Esta conversa está silenciada.")
        video = await self.desk.video(event, clip)
        if video is None:
            raise Withdrawn("O vídeo não pôde ser preparado.")
        text = message.about_video(event, seconds=video.seconds, now=now, place=place)
        out = Outgoing(text, video=video, reply_to=alert.external_id if alert else None, silent=True)
        return Ready(recipient.address, out, {"body": message.plain(text)})

    # ------------------------------------------------------------ avisos do sistema

    async def _notice(self, row: Notification) -> Ready:
        now, details, photo = utcnow(), dict(row.details), None
        async with self.db.session() as session:
            recipient = await self._recipient(session, row)
            place = await self._place(session)
            settings = await system_settings.load(session, "alerts", AlertSettings)
        if row.kind == "test":
            details = {"about": "test"}
            if camera := await self._any_camera(recipient.camera_ids):
                photo = await self._live(camera.id, str(row.id), camera)
                details |= {"camera": camera.name} if photo else {}
        text = message.about_system(details, now=now, place=place)
        link = message.link_to(settings.panel_url, None)
        buttons = ((Button("Abrir o painel", url=link),),) if link else ()
        out = Outgoing(text, photo=photo, link=link, keyboard=buttons, silent=row.level in _SILENT)
        return Ready(recipient.address, out, {"title": text.title, "body": message.plain(text)})

    async def _any_camera(self, allowed: Sequence[uuid.UUID]) -> Camera | None:
        """Uma câmera com imagem agora, para a foto do teste."""
        statuses = await cameras_state.board.read_all(self.redis)
        online = [uuid.UUID(key) for key, value in statuses.items() if value["status"] == "online"]
        query = select(Camera).where(Camera.enabled, Camera.id.in_(online)).order_by(Camera.name).limit(1)
        if allowed:
            query = query.where(Camera.id.in_(allowed))
        async with self.db.session() as session:
            return await session.scalar(query)

    async def _live(self, camera_id: uuid.UUID, name: str, camera: Camera | None = None) -> Path | None:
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
