"""Serviço ``cameras``: mantém a central de vídeo igual ao cadastro e vigia a conexão de cada câmera."""

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import delete, select, update

from backend.cameras import media
from backend.cameras.go2rtc import CameraUnreachableError, Go2rtc, StreamState, VideoHubError
from backend.cameras.sources import Kind, Source, camera_sources
from backend.cameras.state import board
from backend.core.clock import utcnow
from backend.core.config import Settings
from backend.core.crypto import SecretUnreadableError
from backend.database.models import Camera, CameraStatusEvent
from backend.workers.base import Worker

logger = logging.getLogger(__name__)

TICK_SECONDS = 5
# Sem bytes novos por este tempo, a conexão está aberta mas a câmera parou de enviar.
STALL_SECONDS = 15
IDLE_PROBE_SECONDS = 30
RETRY_SECONDS = (5, 10, 15, 30)
# Câmeras bloqueiam o acesso após algumas senhas erradas. Insistir pioraria a situação.
WRONG_PASSWORD_SECONDS = 300
MEASURE_AGAIN = timedelta(hours=24)
HISTORY_RETENTION = timedelta(days=180)
_OWN_STREAM = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}_(?:main|sub)_[0-9a-f]{10}")
# "status": caiu ou voltou. "reason": continua fora do ar, por outro motivo.
type Change = Literal["status", "reason"] | None
_STALLED = CameraUnreachableError("stalled", "A câmera está conectada, mas parou de enviar imagem.")


@dataclass(slots=True)
class Watched:
    """Uma câmera ativa e o que se sabe dela agora."""

    id: UUID
    name: str
    sources: dict[Kind, Source] = field(default_factory=dict)
    needs_measure: bool = False
    status: str = "connecting"
    since: datetime = field(default_factory=utcnow)
    code: str | None = None
    reason: str | None = None
    kbps: int | None = None
    failures: int = 0
    next_probe: float = 0
    last_growth: float = 0
    bytes_seen: dict[str, tuple[int | None, int]] = field(default_factory=dict)
    probing: bool = False

    def public(self) -> dict[str, Any]:
        return {
            "status": self.status, "since": self.since, "code": self.code, "reason": self.reason, "kbps": self.kbps,
        }  # fmt: skip

    def observe(self, streams: dict[str, StreamState], now: float, elapsed: float) -> bool | None:
        """``True``: chegando vídeo. ``False``: conectada e parada. ``None``: ninguém usando, é preciso testar."""
        connected, received = False, 0
        for source in self.sources.values():
            current = streams.get(source.name)
            if current is None or not current.connected:
                self.bytes_seen.pop(source.name, None)
                continue
            connected = True
            producer, before = self.bytes_seen.get(source.name, (None, 0))
            growth = current.bytes_received - (before if producer == current.producer_id else 0)
            self.bytes_seen[source.name] = (current.producer_id, current.bytes_received)
            if growth > 0:
                self.last_growth = now
                received += growth
        self.kbps = round(received * 8 / 1000 / elapsed) if received and elapsed > 0 else None
        if not connected:
            self.last_growth = 0
            return None
        if not self.last_growth:
            self.last_growth = now  # acabou de conectar: ganha um prazo antes de ser considerada parada
        return now - self.last_growth < STALL_SECONDS

    def success(self, now: float) -> Change:
        self.failures, self.next_probe = 0, now + IDLE_PROBE_SECONDS
        return self._change("online", None, None)

    def failure(self, error: CameraUnreachableError, now: float) -> Change:
        """Uma falha isolada em câmera que estava no ar pede confirmação antes de virar queda."""
        self.failures += 1
        if error.code == "credentials":
            self.next_probe = now + WRONG_PASSWORD_SECONDS
        elif self.status == "online" and self.failures < 2:
            self.next_probe = now + TICK_SECONDS
            return None
        else:
            self.next_probe = now + RETRY_SECONDS[min(self.failures, len(RETRY_SECONDS)) - 1]
        return self._change("offline", error.code, error.message)

    def _change(self, status: str, code: str | None, reason: str | None) -> Change:
        change: Change = "status" if status != self.status else "reason" if code != self.code else None
        if change == "status":
            self.status, self.since = status, utcnow()
        self.code, self.reason = code, reason
        return change


class CameraSupervisor(Worker):
    name = "cameras"

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.hub = Go2rtc(settings.go2rtc_api_url)
        self.watched: dict[UUID, Watched] = {}
        self.reload = asyncio.Event()
        self._loaded_at = 0.0
        self._ticked_at = 0.0
        self._probe_slots = asyncio.Semaphore(8)
        self._measure_slots = asyncio.Semaphore(2)
        self._jobs: set[asyncio.Task[None]] = set()
        self._hub_down = False

    async def run(self) -> None:
        await self._recall()
        async with asyncio.TaskGroup() as group:
            group.create_task(self._listen())
            group.create_task(self.every(6 * 3600, self.cleanup_history, jitter=60))
            while True:
                try:
                    await self.tick()
                except VideoHubError as exc:
                    if not self._hub_down:
                        logger.error("%s", exc)
                    self._hub_down = True
                except Exception:
                    logger.exception("Falha ao verificar as câmeras")
                try:
                    async with asyncio.timeout(TICK_SECONDS):
                        await self.reload.wait()
                except TimeoutError:
                    pass

    async def cleanup(self) -> None:
        for job in self._jobs:
            job.cancel()
        await asyncio.gather(*self._jobs, return_exceptions=True)
        await self.hub.close()

    async def _listen(self) -> None:
        async for message in self.bus.listen():
            if json.loads(message).get("type") == "camera.changed":
                self.reload.set()

    async def _recall(self) -> None:
        """Depois de um reinício, mantém o "online desde" anterior em vez de registrar uma queda que não houve."""
        self._previous = await board.read_all(self.redis)

    # ------------------------------------------------------------ cadastro

    async def load(self) -> None:
        async with self.db.session() as session:
            cameras = list(await session.scalars(select(Camera).where(Camera.enabled)))
            removed = set(self.watched) - {camera.id for camera in cameras}
            for camera in cameras:
                self._watch(camera)
        for camera_id in removed:
            del self.watched[camera_id]
        await board.keep_only(self.redis, set(self.watched))
        self._loaded_at = time.monotonic()

    def _watch(self, camera: Camera) -> None:
        item = self.watched.get(camera.id)
        if item is None:
            item = self.watched[camera.id] = Watched(camera.id, camera.name)
            before = self._previous.pop(str(camera.id), None)
            if before and before["status"] in ("online", "offline"):
                item.status, item.code, item.reason = before["status"], before["code"], before["reason"]
                item.since = datetime.fromisoformat(before["since"])
        item.name = camera.name
        try:
            sources = camera_sources(camera)
        except SecretUnreadableError:
            item.sources = {}
            item.failure(
                CameraUnreachableError("secret", "A senha salva não pôde ser aberta. Digite a senha de novo."),
                time.monotonic(),
            )
            return
        if sources != item.sources:
            if item.sources:  # endereço ou senha mudou: o que se sabia não vale mais
                item.status, item.since, item.failures = "connecting", utcnow(), 0
            item.sources, item.next_probe = sources, 0
            item.bytes_seen.clear()
        stale = camera.measured_at is None or camera.measured_at < utcnow() - MEASURE_AGAIN
        item.needs_measure = stale or set(camera.streams) != set(sources)

    async def _reconcile(self, streams: dict[str, StreamState]) -> None:
        wanted = {source.name: source for item in self.watched.values() for source in item.sources.values()}
        for name, source in wanted.items():
            if name not in streams:
                await self.hub.put(name, source.url)
                streams[name] = StreamState(connected=False)
        now = time.time()
        for name in list(streams):
            if name in wanted:
                continue
            leftover = name.startswith(media.PROBE_PREFIX) and now - int(name.split("-")[1]) > 120
            if leftover or _OWN_STREAM.fullmatch(name):
                await self.hub.delete(name)

    # ------------------------------------------------------------ vigilância

    async def tick(self) -> None:
        if self.reload.is_set() or time.monotonic() - self._loaded_at > 60:
            self.reload.clear()
            await self.load()
        streams = await self.hub.streams()
        if self._hub_down:
            self._hub_down = False
            logger.info("A central de vídeo voltou a responder")
        await self._reconcile(streams)
        now = time.monotonic()
        elapsed, self._ticked_at = now - self._ticked_at if self._ticked_at else 0, now
        for item in list(self.watched.values()):
            if not item.sources:
                await board.write(self.redis, {item.id: item.public()})
                continue
            flowing = item.observe(streams, now, elapsed)
            if flowing:
                await self._report(item, item.success(now))
            elif flowing is False:
                await self._report(item, item.failure(_STALLED, now))
            else:
                # Antes do teste, e não junto: a resposta dele não pode ser coberta por esta situação mais antiga.
                await board.write(self.redis, {item.id: item.public()})
                if now >= item.next_probe and not item.probing:
                    self._spawn(self._probe(item))
            if item.status == "online" and item.needs_measure:
                item.needs_measure = False
                self._spawn(self._measure(item))

    def _spawn(self, work: Any) -> None:
        job = asyncio.create_task(work)
        self._jobs.add(job)
        job.add_done_callback(self._jobs.discard)

    async def _probe(self, item: Watched) -> None:
        item.probing = True
        sources = item.sources
        try:
            async with self._probe_slots:
                await self.hub.probe(sources["main"].name)
            change = item.success(time.monotonic()) if sources is item.sources else None
        except CameraUnreachableError as exc:
            change = item.failure(exc, time.monotonic()) if sources is item.sources else None
        except VideoHubError:
            return
        finally:
            item.probing = False
        if item.id in self.watched:
            await self._report(item, change)

    async def _report(self, item: Watched, change: Change) -> None:
        await board.write(self.redis, {item.id: item.public()})
        if change is None:
            return
        if item.status == "offline":
            logger.warning("Câmera %s fora do ar: %s", item.name, item.reason)
        else:
            logger.info("Câmera %s no ar", item.name)
        if change == "status":
            async with self.db.session() as session:
                session.add(CameraStatusEvent(camera_id=item.id, status=item.status, reason=item.reason))
        await self.bus.publish("camera.status", {"id": item.id, **item.public()})

    async def _measure(self, item: Watched) -> None:
        """Guarda resolução, quadros e taxa reais. Uma falha aqui não derruba a câmera."""
        sources, found = item.sources, {}
        async with self._measure_slots:
            for kind, source in sources.items():
                try:
                    found[kind] = (await media.measure(self.settings.go2rtc_rtsp_url, source.name)).as_dict()
                except CameraUnreachableError as exc:
                    logger.info("Características de %s (%s) não medidas: %s", item.name, kind, exc.message)
        if not found or sources is not item.sources:
            return
        async with self.db.session() as session:
            await session.execute(
                update(Camera).where(Camera.id == item.id).values(streams=found, measured_at=utcnow())
            )
        await self.bus.publish("camera.measured", {"id": item.id, "streams": found})

    async def cleanup_history(self) -> None:
        async with self.db.session() as session:
            await session.execute(
                delete(CameraStatusEvent).where(CameraStatusEvent.at < utcnow() - HISTORY_RETENTION)
            )
