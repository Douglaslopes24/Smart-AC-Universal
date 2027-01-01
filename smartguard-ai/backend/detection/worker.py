"""Serviço ``vision``: procura pessoas, veículos e animais nas câmeras e acompanha cada um enquanto está à vista.

Roda separado da gravação e do painel. Se ele parar ou ficar sem processador, as câmeras continuam gravando.
"""

import asyncio
import json
import logging
import os
import time
from collections.abc import Iterable
from datetime import datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import numpy as np
from redis.exceptions import RedisError
from sqlalchemy import select

from backend.cameras import state as cameras_state
from backend.core.bus import dumps
from backend.core.clock import utcnow
from backend.core.config import Settings
from backend.core.crypto import SecretUnreadableError
from backend.database.models import Camera, Zone
from backend.detection.catalog import kinds_of
from backend.detection.frigate import NOT_INSTALLED, Frigate, FrigateWatch
from backend.detection.models import Model, available
from backend.detection.policy import DetectionSettings, WatchPlan, plan_for
from backend.detection.pool import AnalysisPool
from backend.detection.runtime import open_runtime
from backend.detection.state import ENGINE_KEY, GROUND_KEY, STREAM, STREAM_LENGTH, STREAM_SECONDS, board
from backend.detection.visits import Scene
from backend.detection.watch import Watch
from backend.detection.yolo import Detection, Shape, YoloDetector
from backend.system import settings as system_settings
from backend.tracking.ground import Ground
from backend.tracking.store import TrackStore
from backend.workers.base import Worker
from backend.zones.ignored import Area, Ignored
from backend.zones.schedule import stored

logger = logging.getLogger(__name__)

_FOLLOW_SECONDS = 2
_RELOAD_SECONDS = 60
_WRITE_SECONDS = 5
_RETRY_MODEL_SECONDS = 60
_GROUND_SECONDS = 300
_OFF: dict[str, Any] = {"since": None, "detail": None, "fps": None, "analysed": None, "ms": None, "counts": {}}


def _ignored_area(zone: Zone) -> Area:
    points = tuple((float(x), float(y)) for x, y in zone.points)
    return Area(points, kinds_of(zone.objects), stored(zone.schedules))


def workers_for(cores: int) -> int:
    """Uma linha de análise por núcleo, deixando um livre para gravação, banco e painel."""
    return max(1, min(cores - 1, 8))


class VisionWorker(Worker):
    name = "vision"

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.options = DetectionSettings()
        self.models: dict[str, Model] = {}
        self.detector: YoloDetector | None = None
        self.problem: str | None = None
        self.warning: str | None = None
        self.pool = AnalysisPool(workers_for(len(os.sched_getaffinity(0))))
        self.store = TrackStore(self.db, settings.data_dir)
        self.frigate = Frigate(settings) if settings.frigate_installed else None
        self.plans: dict[UUID, tuple[str, WatchPlan]] = {}
        self.ignored: dict[UUID, tuple[Area, ...]] = {}
        self.known: set[UUID] = set()
        self.watches: dict[UUID, Watch | FrigateWatch] = {}
        self.grounds: dict[UUID, Ground] | None = None
        self.wake = asyncio.Event()
        self._scenes: asyncio.Queue[Scene] = asyncio.Queue()
        self._reload = True
        self._loaded_at = 0.0
        self._zone = ZoneInfo("UTC")
        self._model_tried_at = float("-inf")
        self._opened: tuple[str, str] | None = None
        self._reported: dict[UUID, tuple[str, str | None]] = {}
        self._told: dict[str, Any] = {}
        self._written_at = 0.0
        self._counts: dict[UUID, dict[str, int]] = {}
        self._numbers: dict[UUID, int] = {}
        self._retiring: set[asyncio.Task[None]] = set()

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        self.models = await asyncio.to_thread(
            available, self.settings.models_dir, self.settings.data_dir / "models"
        )
        async with asyncio.TaskGroup() as group:
            group.create_task(self._listen())
            group.create_task(self._publish())
            group.create_task(self.every(_FOLLOW_SECONDS, self.follow, wake=self.wake, slowest=10))
            group.create_task(self.every(_GROUND_SECONDS, self.save_grounds))
            group.create_task(self.every(60, self.forget_old_scenes))
            group.create_task(self._keep_history())
            if self.frigate is not None:
                group.create_task(self.frigate.run())

    async def _keep_history(self) -> None:
        await self._until_done(self.store.recover)
        async with asyncio.TaskGroup() as group:
            group.create_task(self.every(2, self.store.save, slowest=10))
            group.create_task(self.every(20, self.store.summarize, jitter=3))
            group.create_task(self.every(3600, self.expire, jitter=60))

    async def _until_done(self, job: Any) -> None:
        """Precisa acontecer uma vez antes do resto. Espera o banco, se ele ainda estiver subindo."""
        while True:
            try:
                await job()
                return
            except Exception as exc:
                logger.warning("Banco ainda indisponível: %s", exc)
                await asyncio.sleep(2)

    async def cleanup(self) -> None:
        watches, self.watches = [*self.watches.values()], {}
        await asyncio.gather(*(watch.stop() for watch in watches), *self._retiring, return_exceptions=True)
        # As últimas passagens são entregues pelas outras linhas de execução neste instante.
        await asyncio.sleep(0)
        while not self._scenes.empty():
            self._keep(self._scenes.get_nowait())
        for job in (self.store.save, self.save_grounds):
            try:
                await job()
            except Exception as exc:
                logger.warning("As últimas passagens podem não ter sido salvas: %s", exc)
        if self.frigate is not None:
            await self.frigate.close()
        await asyncio.to_thread(self.pool.close)

    async def _listen(self) -> None:
        async for raw in self.bus.listen():
            match json.loads(raw).get("type"):
                case "camera.changed" | "camera.measured" | "settings.updated" | "zone.changed":
                    self._reload = True
                    self.wake.set()
                case "camera.status":
                    self.wake.set()

    # ------------------------------------------------------------ modelo

    async def _open_model(self) -> None:
        """Carrega o modelo escolhido. Uma falha vira aviso no painel, e a tentativa se repete."""
        wanted = (self.options.model, self.options.device)
        if self._opened == wanted and self.detector is not None:
            return
        if self._opened == wanted and time.monotonic() - self._model_tried_at < _RETRY_MODEL_SECONDS:
            return
        self._opened, self._model_tried_at = wanted, time.monotonic()
        model = self.models.get(self.options.model) or next(iter(self.models.values()), None)
        if model is None:
            self.problem = "Nenhum modelo de IA está instalado."
            logger.error(self.problem)
            return
        try:
            self.detector, self.warning = await asyncio.to_thread(self._load_model, model)
        except Exception as exc:
            # O modelo que estava em uso, se houver, continua valendo.
            self.problem = f"O modelo {model.card.title} não pôde ser carregado."
            logger.error("%s %s", self.problem, exc)
            return
        self.problem = None
        if self.options.model not in ("auto", model.card.name):
            self.warning = f"O modelo escolhido não está instalado. Usando {model.card.title}."
        runtime = self.detector.runtime
        logger.info("Modelo %s pronto em %s (%s)", model.card.name, runtime.device, runtime.library)

    def _load_model(self, model: Model) -> tuple[YoloDetector, str | None]:
        model.verify()
        runtime, warning = open_runtime(model.path, self.pool.workers, self.options.device)
        return YoloDetector(model, runtime), warning

    def _detect(self, image: np.ndarray, shape: Shape, wanted: Iterable[str]) -> list[Detection]:
        detector = self.detector
        if detector is None:
            raise RuntimeError("Modelo ainda não carregado")
        return detector.detect(image, shape, wanted)

    # ------------------------------------------------------------ câmeras

    async def load(self) -> None:
        async with self.db.session() as session:
            self.options = await system_settings.load(session, "detection", DetectionSettings)
            timezone = (await system_settings.load_general(session)).timezone
            ignored: dict[UUID, tuple[Area, ...]] = {}
            for zone in await session.scalars(select(Zone).where(Zone.kind == "ignore", Zone.enabled)):
                ignored[zone.camera_id] = (*ignored.get(zone.camera_id, ()), _ignored_area(zone))
            cameras = list(await session.scalars(select(Camera)))
            plans = {}
            for camera in cameras:
                try:
                    plan = plan_for(camera, self.settings.go2rtc_rtsp_url)
                except (KeyError, SecretUnreadableError):
                    continue  # o serviço de câmeras já mostra o motivo
                if plan is not None:
                    plans[camera.id] = (camera.name, plan)
        self.plans, self.known = plans, {camera.id for camera in cameras}
        self.ignored = ignored
        if timezone != self._zone.key:
            self._zone = ZoneInfo(timezone)
            for watch in self.watches.values():
                watch.ignored = Ignored(watch.ignored.areas, self._clock)
        self._reload, self._loaded_at = False, time.monotonic()

    async def follow(self) -> None:
        """Mantém uma análise por câmera, de acordo com o cadastro e com o que está no ar."""
        if self._reload or time.monotonic() - self._loaded_at > _RELOAD_SECONDS:
            try:
                await self.load()
            except Exception as exc:
                if not self.plans:
                    raise
                logger.debug("Cadastro não relido: %s", exc)
        if self.grounds is None:
            saved = await self.redis.hgetall(GROUND_KEY)
            self.grounds = {UUID(camera_id): Ground(json.loads(value)) for camera_id, value in saved.items()}
        plans = self.plans if self.options.enabled else {}
        if any(plan.engine == "native" for _, plan in plans.values()):
            await self._open_model()
        ready = {"native": self.detector is not None, "frigate": self.frigate is not None}
        wanted = {camera_id: item for camera_id, item in plans.items() if ready[item[1].engine]}
        if self.frigate is not None:
            await self.frigate.configure(plan for _, plan in plans.values() if plan.engine == "frigate")
        for camera_id, watch in list(self.watches.items()):
            if camera_id not in wanted or wanted[camera_id][1] != watch.plan:
                self._retire(self.watches.pop(camera_id))
        for camera_id, (name, plan) in wanted.items():
            if camera_id not in self.watches:
                self.watches[camera_id] = self._open_watch(plan, name, self.grounds.setdefault(camera_id, Ground()))
            watch = self.watches[camera_id]
            watch.name = name
            if watch.ignored.areas != (areas := self.ignored.get(camera_id, ())):
                watch.ignored = Ignored(areas, self._clock)
        await self._allow()
        await self._report()

    def _clock(self, seconds: float) -> datetime:
        return datetime.fromtimestamp(seconds, tz=self._zone)

    def _open_watch(self, plan: WatchPlan, name: str, ground: Ground) -> Watch | FrigateWatch:
        first = self._numbers.get(plan.camera_id, 1)
        if plan.engine == "frigate":
            assert self.frigate is not None
            return FrigateWatch(plan, name, self.frigate, self._deliver, first_number=first, ground=ground)
        assert self.detector is not None
        return Watch(
            plan, name, self.detector.shape(plan.aspect, plan.longest), self.pool, self._detect, self._deliver,
            first_number=first, ground=ground, decoder=self.settings.decoder,
        )  # fmt: skip

    def _retire(self, watch: Watch | FrigateWatch) -> None:
        # A numeração segue de onde parou: trocar um ajuste não pode dar a alguém o número de outra pessoa.
        self._numbers[watch.plan.camera_id] = watch.next_number
        job = asyncio.create_task(watch.stop())
        self._retiring.add(job)
        job.add_done_callback(self._retiring.discard)

    async def save_grounds(self) -> None:
        """Guarda o que cada câmera aprendeu sobre o chão, para não recomeçar do zero a cada reinício."""
        grounds = self.grounds or {}
        for camera_id in [*grounds]:
            if self.known and camera_id not in self.known:
                del grounds[camera_id]
                await self.redis.hdel(GROUND_KEY, str(camera_id))
        values = {str(camera_id): dumps(ground.dump()) for camera_id, ground in grounds.items()}
        if values:
            await self.redis.hset(GROUND_KEY, mapping=values)

    async def _allow(self) -> None:
        try:
            statuses = await cameras_state.board.read_all(self.redis)
        except (RedisError, OSError):
            return
        for camera_id, watch in self.watches.items():
            status = statuses.get(str(camera_id), cameras_state.UNKNOWN)["status"]
            if status in ("online", "unknown"):
                watch.allowed.set()
            else:
                watch.allowed.clear()

    async def _report(self) -> None:
        states: dict[UUID, dict[str, Any]] = {}
        for camera_id in self.known:
            watch = self.watches.get(camera_id)
            if watch is not None:
                watch.refresh()
                states[camera_id] = watch.public()
            elif camera_id in self.plans and self.options.enabled:
                # Só fica sem análise quem espera o modelo ou pediu um motor que não está aqui.
                native = self.plans[camera_id][1].engine == "native"
                problem = self.problem if native else NOT_INSTALLED
                states[camera_id] = {**_OFF, "state": "error" if problem else "starting", "detail": problem}
            else:
                states[camera_id] = {**_OFF, "state": "off"}
        changed = {i: s for i, s in states.items() if self._reported.get(i) != (s["state"], s["detail"])}
        same_cameras = set(states) == set(self._reported)
        if changed or not same_cameras or time.monotonic() - self._written_at > _WRITE_SECONDS:
            await board.write(self.redis, states)
            await board.keep_only(self.redis, set(states))
            await self.redis.set(ENGINE_KEY, dumps(self._engine()), ex=60)
            self._written_at = time.monotonic()
        for camera_id, value in changed.items():
            await self.bus.publish("track.status", {"id": camera_id, **value})
        self._reported = {i: (s["state"], s["detail"]) for i, s in states.items()}
        # Ligar, desligar, trocar de modelo ou falhar aparece na hora. A carga muda sempre e fica para a consulta.
        engine = self._engine()
        told = {key: value for key, value in engine.items() if key not in ("load", "at")}
        if told != self._told:
            await self.redis.set(ENGINE_KEY, dumps(engine), ex=60)
            await self.bus.publish("track.engine", engine)
            self._told = told

    def _engine(self) -> dict[str, Any]:
        detector = self.detector
        return {
            "enabled": self.options.enabled, "problem": self.problem, "warning": self.warning,
            "model": detector.model.card.name if detector else None,
            "device": detector.runtime.device if detector else None,
            "library": detector.runtime.library if detector else None,
            "workers": self.pool.workers, "load": round(self.pool.load(), 3), "at": utcnow(),
            "models": [
                {"name": model.card.name, "title": model.card.title, "license": model.card.license}
                for model in self.models.values()
            ],
            # Nulo quando o Frigate não faz parte desta instalação.
            "frigate": self.frigate.public() if self.frigate else None,
        }  # fmt: skip

    # ------------------------------------------------------------ resultados

    def _deliver(self, scene: Scene) -> None:
        """Chamado pelas linhas de análise."""
        self._loop.call_soon_threadsafe(self._scenes.put_nowait, scene)

    def _keep(self, scene: Scene) -> None:
        for row in scene.rows:
            self.store.put(row)

    async def _publish(self) -> None:
        while True:
            scene = await self._scenes.get()
            self._keep(scene)
            message = {
                "camera": scene.camera_id, "at": round(scene.at * 1000), "tracks": scene.tracks,
                "ended": scene.ended, "aspect": round(scene.aspect, 3), "plane": scene.plane.dump(),
            }  # fmt: skip
            # O identificador da câmera vai à parte: quem só quer uma câmera não precisa abrir as outras.
            fields = {"c": str(scene.camera_id), "d": dumps(message)}
            if scene.looks:
                fields["l"] = dumps(scene.looks)
            try:
                await self.redis.xadd(STREAM, fields, maxlen=STREAM_LENGTH, approximate=True)
            except (RedisError, OSError) as exc:
                logger.debug("Resultado não publicado: %s", exc)
            await self._announce(scene)

    async def _announce(self, scene: Scene) -> None:
        """Avisa o painel só quando a quantidade de objetos em cena muda."""
        counts: dict[str, int] = {}
        for track in scene.tracks:
            counts[track["kind"]] = counts.get(track["kind"], 0) + 1
        if counts != self._counts.get(scene.camera_id, {}):
            self._counts[scene.camera_id] = counts
            await self.bus.publish("track.count", {"id": scene.camera_id, "counts": counts})

    async def forget_old_scenes(self) -> None:
        oldest = round((time.time() - STREAM_SECONDS) * 1000)
        await self.redis.xtrim(STREAM, minid=oldest, approximate=False)

    async def expire(self) -> None:
        removed = await self.store.expire(self.options.history_days)
        if removed:
            logger.info("%d passagens venceram e foram apagadas", removed)
