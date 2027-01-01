"""Serviço ``recorder``: grava as câmeras, cuida do espaço em disco e prepara os clipes.

Não depende da análise de imagens nem do painel. Com o banco ou o Redis fora do ar, continua gravando.
"""

import asyncio
import json
import logging
import math
import time
from pathlib import Path
from typing import Any
from uuid import UUID

from redis.exceptions import RedisError
from sqlalchemy import select

from backend.cameras import state as cameras_state
from backend.cameras.go2rtc import CameraUnreachableError
from backend.cameras.media import snapshot
from backend.cameras.sources import best_source, camera_sources
from backend.core.config import Settings
from backend.core.crypto import SecretUnreadableError
from backend.database.models import Camera
from backend.recorder.capture import Capture, OpenFolder, Plan, rtsp_input
from backend.recorder.clips import REQUESTED, ClipMaker
from backend.recorder.glance import Glance
from backend.recorder.index import Index
from backend.recorder.policy import Policy, RecordingSettings, effective, load_defaults
from backend.recorder.state import board
from backend.recorder.storage import PURGE_REQUESTED, StorageKeeper
from backend.workers.base import Worker

logger = logging.getLogger(__name__)

_FOLLOW_SECONDS = 2
_RELOAD_SECONDS = 60
_CLIP_JOBS = 2
_COPIED = {"h264", "hevc", None}
_OFF = {"since": None, "detail": None, "last_at": None, "kbps": None}


class RecorderWorker(Worker):
    name = "recorder"

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.folder = OpenFolder(settings.data_dir)
        self.index = Index(self.db, settings.data_dir)
        self.keeper = StorageKeeper(self.db, self.redis, self.bus, settings.data_dir)
        self.clips = ClipMaker(self.db, self.bus, settings.data_dir)
        self.glance = Glance(self.db, self.bus, settings.data_dir, self._open_files, self._photo_now)
        self.defaults = RecordingSettings()
        self.plans: dict[UUID, tuple[str, Plan]] = {}
        # Nome de cada câmera na central de vídeo.
        self.sources: dict[UUID, str] = {}
        self.policies: dict[UUID, Policy] = {}
        self.captures: dict[UUID, Capture] = {}
        self.wake = asyncio.Event()
        self.tidy = asyncio.Event()
        self._reload = True
        self._loaded_at = 0.0
        self._reported: dict[UUID, tuple[str, str | None]] = {}
        self._written_at = 0.0
        self._counted_at = -math.inf
        self._retiring: set[asyncio.Task[None]] = set()

    async def run(self) -> None:
        for segment in await asyncio.to_thread(self.folder.rescue_abandoned):
            self.index.add(segment)
        if self.index.pending:
            logger.info("%d trechos interrompidos foram recuperados", len(self.index.pending))
        async with asyncio.TaskGroup() as group:
            group.create_task(self._listen())
            group.create_task(self.every(_FOLLOW_SECONDS, self.follow, wake=self.wake, slowest=10))
            group.create_task(self.every(2, self.index.save, slowest=10))
            group.create_task(self.every(10, self.check_disk, slowest=30))
            group.create_task(self.every(60, self.clean, jitter=5, wake=self.tidy))
            group.create_task(self.every(15, self.count))
            group.create_task(self.every(24 * 3600, self.reconcile))
            for _ in range(_CLIP_JOBS):
                group.create_task(self.every(3, self.clips.work, wake=self.clips.wake, slowest=15))
                group.create_task(self.glance.run())

    async def cleanup(self) -> None:
        captures = [*self.captures.values()]
        self.captures.clear()
        await asyncio.gather(*(capture.stop() for capture in captures), *self._retiring, return_exceptions=True)
        try:
            await self.index.save()
        except Exception as exc:
            # Os arquivos já estão no lugar: o índice é refeito a partir deles na próxima partida.
            logger.warning("Índice não atualizado na saída: %s", exc)
        self.folder.close()

    async def _listen(self) -> None:
        async for raw in self.bus.listen():
            message = json.loads(raw)
            match message.get("type"):
                case "camera.changed" | "camera.measured" | "settings.updated":
                    self._reload = True
                    self.wake.set()
                case "camera.status":
                    self.wake.set()
                case _ if message.get("type") == REQUESTED:
                    self.clips.wake.set()
                    self.glance.want(message["data"]["id"])
                case _ if message.get("type") == PURGE_REQUESTED:
                    self.tidy.set()

    # ------------------------------------------------------------ câmeras

    async def load(self) -> None:
        async with self.db.session() as session:
            self.defaults = await load_defaults(session)
            cameras = list(await session.scalars(select(Camera)))
            plans, policies, sources = {}, {}, {}
            for camera in cameras:
                policy = policies[camera.id] = effective(camera, self.defaults)
                if not camera.enabled or policy.mode == "off":
                    continue
                try:
                    source = best_source(camera_sources(camera), policy.stream)
                except (KeyError, SecretUnreadableError):
                    continue  # o serviço de câmeras já mostra o motivo
                measured = camera.streams.get(policy.stream) or camera.streams.get("main") or {}
                address = f"{self.settings.go2rtc_rtsp_url}/{source.name}"
                sources[camera.id] = source.name
                plans[camera.id] = (
                    camera.name,
                    Plan(
                        camera.id, rtsp_input(address, audio=policy.audio), audio=policy.audio,
                        convert=measured.get("codec") not in _COPIED,
                    ),
                )  # fmt: skip
        self.plans, self.policies, self.sources = plans, policies, sources
        self._reload, self._loaded_at = False, time.monotonic()

    async def follow(self) -> None:
        """Mantém uma captura por câmera, de acordo com o cadastro e com o que está no ar."""
        if self._reload or time.monotonic() - self._loaded_at > _RELOAD_SECONDS:
            try:
                await self.load()
            except Exception as exc:
                if not self.plans:
                    raise
                # Banco fora do ar: segue com o que já sabia.
                logger.debug("Cadastro não relido: %s", exc)
        wanted = {} if self.keeper.stopped else self.plans
        for camera_id, capture in list(self.captures.items()):
            if camera_id not in wanted or wanted[camera_id][1] != capture.plan:
                self._retire(self.captures.pop(camera_id))
        for camera_id, (name, plan) in wanted.items():
            capture = self.captures.get(camera_id)
            if capture is None:
                capture = self.captures[camera_id] = Capture(plan, name, self.folder, self.index.add)
            capture.name = name
        await self._allow()
        await self._report()

    def _open_files(self, camera_id: UUID) -> list[Path]:
        """O que está sendo gravado agora, do mais novo para o mais antigo."""
        capture = self.captures.get(camera_id)
        return sorted(capture.folder.glob("*.ts"), reverse=True) if capture else []

    async def _photo_now(self, camera_id: UUID) -> bytes | None:
        name = self.sources.get(camera_id)
        if name is None:
            return None
        try:
            return await snapshot(self.settings.go2rtc_rtsp_url, name, width=1920)
        except CameraUnreachableError:
            return None

    def _retire(self, capture: Capture) -> None:
        job = asyncio.create_task(capture.stop())
        self._retiring.add(job)
        job.add_done_callback(self._retiring.discard)

    async def _allow(self) -> None:
        """Só abre a captura quando a câmera responde. Sem notícia dela, tenta: gravar vem primeiro."""
        try:
            statuses = await cameras_state.board.read_all(self.redis)
        except (RedisError, OSError):
            return
        for camera_id, capture in self.captures.items():
            status = statuses.get(str(camera_id), cameras_state.UNKNOWN)["status"]
            if status in ("online", "unknown"):
                capture.allowed.set()
            else:
                capture.allowed.clear()

    async def _report(self) -> None:
        for capture in self.captures.values():
            capture.refresh()
        states: dict[UUID, dict[str, Any]] = {}
        for camera_id, policy in self.policies.items():
            capture = self.captures.get(camera_id)
            if capture is not None:
                states[camera_id] = {**capture.public(), "mode": policy.mode}
            elif self.keeper.stopped and camera_id in self.plans:
                states[camera_id] = {**_OFF, "state": "full", "detail": "O disco está cheio.", "mode": policy.mode}
            else:
                states[camera_id] = {**_OFF, "state": "off", "mode": policy.mode}
        changed = {i: s for i, s in states.items() if self._reported.get(i) != (s["state"], s["mode"])}
        same_cameras = set(states) == set(self._reported)
        if not same_cameras:
            self._counted_at = -math.inf  # o espaço por câmera mudou
        if changed or not same_cameras or time.monotonic() - self._written_at > 10:
            await board.write(self.redis, states)
            await board.keep_only(self.redis, set(states))
            self._written_at = time.monotonic()
        for camera_id, value in changed.items():
            await self.bus.publish("recording.status", {"id": camera_id, **value})
        self._reported = {i: (s["state"], s["mode"]) for i, s in states.items()}

    # ------------------------------------------------------------ disco

    async def check_disk(self) -> None:
        before = self.keeper.stopped
        await self.keeper.guard(self.defaults)
        if self.keeper.stopped != before:
            self.wake.set()

    async def clean(self) -> None:
        purged = await self.keeper.purge()
        await self.keeper.expire(self.policies)
        await self.keeper.expire_clips(self.defaults)
        if purged:
            await self.count(again=True)

    async def count(self, *, again: bool = False) -> None:
        # A soma lê o índice inteiro: a cada 5 minutos basta. No começo repete até ter o ritmo da gravação.
        if not again and self.keeper.now.per_day and time.monotonic() - self._counted_at < 300:
            return
        active = {i for i, policy in self.policies.items() if policy.mode == "continuous" and i in self.captures}
        await self.keeper.count(self.defaults, active)
        self._counted_at = time.monotonic()

    async def reconcile(self) -> None:
        async with self.db.session() as session:
            ids = list(await session.scalars(select(Camera.id)))
        await self.index.reconcile(ids)
