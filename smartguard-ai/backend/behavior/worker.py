"""Serviço ``engine``: decide o que é um acontecimento, a partir do que os outros serviços perceberam.

Não vê imagem nenhuma. Recebe do serviço ``vision`` a lista de quem está em cada câmera e os indícios de fogo, de
fumaça e de água, e do serviço ``integrations`` o que os sensores físicos marcam. Aplica as regras e guarda o que
aconteceu. Se parar, continua de onde estava: as notícias das últimas duas horas ficam guardadas no Redis.
"""

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable, Iterable
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import TypeAdapter, ValidationError
from redis.exceptions import RedisError
from sqlalchemy import select

from backend.behavior import events, journey
from backend.behavior.journey import Journeys, Place, Seen
from backend.behavior.ledger import Change
from backend.behavior.policy import BehaviorSettings, camera_plan
from backend.behavior.scene import SILENCE, CameraScene, Memory, Visit
from backend.behavior.store import EventStore, event_row, hour_profiles, visit_row
from backend.core.config import Settings
from backend.database.models import Camera, Sensor, Zone
from backend.detection.policy import DetectionSettings
from backend.detection.state import STREAM
from backend.environmental import state as environment
from backend.environmental.policy import EnvironmentSettings, place_plan, sensor_plan
from backend.environmental.surroundings import Notice, Surroundings
from backend.recorder import clips
from backend.risk_engine import view
from backend.risk_engine.incidents import IncidentNews
from backend.risk_engine.policy import RiskSettings, risk_plan
from backend.system import settings as system_settings
from backend.workers.base import Worker
from backend.zones.schedule import covered

logger = logging.getLogger(__name__)

# Posição da leitura e o que se sabe de cada câmera. Tem validade porque inclui as cores de roupas vistas há pouco.
STATE_KEY = "sg:engine:state"
_STATE_SECONDS = 2 * 3600
# Muda quando o formato guardado deixa de servir. A leitura continua do mesmo ponto, com a memória vazia.
_STATE_VERSION = "1"
_BATCH = 200
_SNAPSHOT_SECONDS = 5
_RELOAD_SECONDS = 60
_PROFILE_SECONDS = 1800
_CLOSE_SECONDS = 10
# Avisos que mudam o que observar.
_CHANGES = {"zone.changed", "camera.changed", "settings.updated", "sensor.changed", "environment.changed"}
_memory: TypeAdapter[Memory] = TypeAdapter(Memory)
_journeys: TypeAdapter[journey.Memory] = TypeAdapter(journey.Memory)
_JOURNEYS = "journeys"


def _people(scene: CameraScene) -> list[Seen]:
    people = (subject for subject in scene.memory.subjects.values() if subject.group == "person")
    return [Seen(subject.id, subject.since, subject.spot.at, subject.still) for subject in people]


class EngineWorker(Worker):
    name = "engine"

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.options = BehaviorSettings()
        self.visit_days = DetectionSettings().history_days
        self.scenes: dict[str, CameraScene] = {}
        self.around = Surroundings()
        self.journeys = Journeys(self._place)
        self.store = EventStore(self.db)
        # Até onde já leu de cada fila.
        self.positions = {STREAM: "0", environment.STREAM: "0"}
        # Leu tudo o que havia. Antes disso, o relógio das mensagens está atrasado em relação ao de agora.
        self.up_to_date = False
        self._zone = ZoneInfo("UTC")
        self._reload = asyncio.Event()
        self._news = asyncio.Event()
        # Câmeras cuja memória mudou, ou que deixaram de existir, desde a última cópia guardada.
        self._changed: set[str] = set()
        self._troubled: set[str] = set()
        self._snapshot_at = float("-inf")
        self._profiles_at = float("-inf")
        self._closed_at = float("-inf")

    async def run(self) -> None:
        await self._until_done(self._start)
        async with asyncio.TaskGroup() as group:
            group.create_task(self._listen())
            group.create_task(self._read())
            group.create_task(self.every(1, self.save, wake=self._news, slowest=10))
            group.create_task(self.every(_RELOAD_SECONDS, self.load, wake=self._reload, slowest=10))
            group.create_task(self.every(5, self.notice_silence))
            group.create_task(self.every(60, self.forget))
            group.create_task(self.every(3600, self.expire, jitter=60))

    async def cleanup(self) -> None:
        self._snapshot_at = float("-inf")
        try:
            await self.save()
        except Exception as exc:
            # Nada se perde: a posição guardada é anterior ao que faltou, e a leitura recomeça dela.
            logger.warning("Os últimos acontecimentos serão processados de novo ao voltar: %s", exc)

    async def _until_done(self, job: Callable[[], Awaitable[None]]) -> None:
        while True:
            try:
                await job()
                return
            except Exception as exc:
                logger.warning("Ainda não é possível começar: %s", exc)
                await asyncio.sleep(2)

    async def _start(self) -> None:
        await self.load()
        await self._restore()
        await self.store.recover()
        for camera_id, scene in self.scenes.items():
            self._keep(camera_id, scene.underway())
        self._travel(self.journeys.underway())
        self._notice(self.around.underway())

    async def _listen(self) -> None:
        async for raw in self.bus.listen():
            if json.loads(raw).get("type") in _CHANGES:
                self._reload.set()

    # ------------------------------------------------------------ o que observar

    async def load(self) -> None:
        async with self.db.session() as session:
            self.options = await system_settings.load(session, "behavior", BehaviorSettings)
            self.visit_days = (await system_settings.load(session, "detection", DetectionSettings)).history_days
            hazards = await system_settings.load(session, "environment", EnvironmentSettings)
            risk = await system_settings.load(session, "risk", RiskSettings)
            timezone = (await system_settings.load_general(session)).timezone
            cameras = [*await session.scalars(select(Camera).order_by(Camera.position, Camera.name))]
            sensors = [*await session.scalars(select(Sensor).where(Sensor.enabled).order_by(Sensor.id))]
            zones: dict[UUID, list[Zone]] = {}
            for zone in await session.scalars(select(Zone).order_by(Zone.id)):
                zones.setdefault(zone.camera_id, []).append(zone)
            changed_clock = timezone != self._zone.key
            profiles = None
            if changed_clock or time.monotonic() - self._profiles_at >= _PROFILE_SECONDS:
                profiles = await hour_profiles(session, timezone)
                self._profiles_at = time.monotonic()
        self._zone = ZoneInfo(timezone)
        self.journeys.cameras, self.journeys.seconds = self.options.cameras, self.options.cameras_minutes * 60
        self.store.clip_level = self.options.clip_level
        self.store.book.plan = risk_plan(risk, cameras, self._zone)
        self.store.book.environment_gap = timedelta(minutes=hazards.confirm_minutes)
        plans = {str(camera.id): camera_plan(camera, zones.get(camera.id, []), self.options) for camera in cameras}
        for camera_id in [*self.scenes]:
            if camera_id not in plans:
                self._keep(camera_id, self.scenes.pop(camera_id).silence())
                self._changed.add(camera_id)
        for camera_id, plan in plans.items():
            scene = self.scenes.get(camera_id)
            if scene is None:
                scene = self.scenes[camera_id] = CameraScene(plan, self._clock)
            elif scene.plan != plan or changed_clock:
                scene.replace(plan)
            if profiles is not None and camera_id in profiles:
                scene.profile = profiles[camera_id]
        self.around.window = hazards.confirm_minutes * 60
        places = [place_plan(camera, hazards) for camera in cameras]
        self._notice(self.around.replace(places, [sensor_plan(sensor, cameras) for sensor in sensors]))

    def _clock(self, seconds: float) -> datetime:
        return datetime.fromtimestamp(seconds, tz=self._zone)

    def _place(self, camera_id: str, at: float) -> Place | None:
        """Como uma câmera participa da contagem de quem circula por várias."""
        scene = self.scenes.get(camera_id)
        if scene is None:
            return None
        plan = scene.plan
        counts = plan.enabled and "touring" not in plan.off and covered(plan.schedules, self._clock(at))
        return Place(plan.name, plan.level, plan.notify, counts)

    # ------------------------------------------------------------ leitura

    async def _read(self) -> None:
        delay = 0.5
        while True:
            try:
                answer = await self.redis.xread(self.positions, count=_BATCH, block=2000)
                delay = 0.5
            except (RedisError, OSError) as exc:
                logger.warning("Conexão com o Redis perdida, tentando de novo: %s", exc)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 10)
                continue
            for stream, messages in answer:
                for message_id, fields in messages:
                    if stream == STREAM:
                        self._hear(fields)
                    else:
                        self._notice(self.around.hear(fields))
                    self.positions[stream] = message_id
            self.up_to_date = all(len(messages) < _BATCH for _, messages in answer)
            # Com muito atraso para recuperar, as outras tarefas também precisam da vez.
            await asyncio.sleep(0)

    def _hear(self, fields: dict[str, str]) -> None:
        camera_id = fields.get("c", "")
        scene = self.scenes.get(camera_id)
        if scene is None:
            return
        found: list[Change | Visit] = []
        try:
            looks = json.loads(fields["l"]) if "l" in fields else None
            found.extend(scene.hear(json.loads(fields["d"]), looks))
            self._travel(self.journeys.see(camera_id, scene.memory.heard, _people(scene)))
        except Exception:
            # Uma mensagem estragada não pode parar a análise das outras câmeras.
            if camera_id not in self._troubled:
                self._troubled.add(camera_id)
                logger.exception("As posições da câmera %s não puderam ser analisadas", scene.plan.name)
        else:
            self._troubled.discard(camera_id)
            self._changed.add(camera_id)
        # Depois de saber quem é quem entre as câmeras.
        self._keep(camera_id, found)

    def _keep(self, camera_id: str, items: Iterable[Change | Visit]) -> None:
        for item in items:
            if isinstance(item, Visit):
                # O histórico das zonas pode esperar um segundo. Um acontecimento, não.
                self.store.put_visit(visit_row(UUID(camera_id), item))
            else:
                self._put(camera_id, item)

    def _travel(self, changes: Iterable[Change]) -> None:
        """O que aconteceu entre uma câmera e outra fica na câmera em que começou."""
        for change in changes:
            self._put(change.occurrence.who.camera, change)

    def _notice(self, notices: Iterable[Notice]) -> None:
        """O que mudou no ambiente."""
        for item in notices:
            self._put(item.camera_id, item.change, item.sensor_id)

    def _put(self, camera_id: str | None, change: Change, sensor_id: str | None = None) -> None:
        camera, sensor = UUID(camera_id) if camera_id else None, UUID(sensor_id) if sensor_id else None
        track = change.occurrence.who.track
        person = self.journeys.of(track) if track else None
        self.store.put_event(event_row(camera, change, sensor=sensor, person=person))
        if change.news != "update":
            self._news.set()

    async def notice_silence(self) -> None:
        """Câmera que caiu ou foi desligada: quem estava em cena não está mais à vista."""
        if not self.up_to_date:
            return
        self._notice(self.around.tick(time.time()))
        self._travel(self.journeys.check(time.time()))
        for camera_id, scene in self.scenes.items():
            if scene.memory.subjects and time.time() - scene.memory.heard > SILENCE:
                self._keep(camera_id, scene.silence())
                self._changed.add(camera_id)

    async def forget(self) -> None:
        """As cores das roupas somem no prazo, mesmo que ninguém mais passe pela câmera."""
        for camera_id, scene in self.scenes.items():
            if self.up_to_date and scene.forget(time.time()):
                self._changed.add(camera_id)
        if self.up_to_date:
            self.journeys.forget(time.time())

    # ------------------------------------------------------------ gravação

    async def save(self) -> None:
        """Grava o que aconteceu e, com tudo gravado, o ponto de onde continuar."""
        state: dict[str, str] = {}
        changed: set[str] = set()
        around: set[str] = set()
        if (self._changed or self.around.changed) and time.monotonic() - self._snapshot_at >= _SNAPSHOT_SECONDS:
            # A cópia é tirada antes: tudo o que ela já contou está na fila que será gravada agora.
            changed, self._changed = self._changed, set()
            around, self.around.changed = self.around.changed, set()
            state = self._snapshot(changed, around)
        try:
            async for saved in self.store.save():
                if isinstance(saved, IncidentNews):
                    await self._tell(saved)
                    continue
                await self.bus.publish(events.UPDATED, {"news": saved.news, "event": events.summary(saved.event)})
                if saved.clip is not None:
                    await self.bus.publish(clips.REQUESTED, {"id": saved.clip})
            if state:
                await self._write(state, changed | around)
            # Com leitura atrasada, a continuação de um incidente pode ainda estar na fila.
            if self.up_to_date and time.monotonic() - self._closed_at >= _CLOSE_SECONDS:
                self._closed_at = time.monotonic()
                for closed in await self.store.close_incidents():
                    await self._tell(closed)
        except BaseException:
            self._changed |= changed
            self.around.changed |= around
            raise

    async def _tell(self, item: IncidentNews) -> None:
        incident = view.summary(item.incident, item.lead)
        await self.bus.publish(view.UPDATED, {"news": item.news, "incident": incident})

    def _snapshot(self, changed: set[str], around: set[str]) -> dict[str, str]:
        memories = {
            camera_id: _memory.dump_json(self.scenes[camera_id].memory).decode()
            for camera_id in changed
            if camera_id in self.scenes
        }
        return {
            **memories, **self.around.dump(around), "version": _STATE_VERSION,
            _JOURNEYS: _journeys.dump_json(self.journeys.memory).decode(),
            "position": self.positions[STREAM], "around": self.positions[environment.STREAM],
        }  # fmt: skip

    async def _write(self, state: dict[str, str], changed: set[str]) -> None:
        async with self.redis.pipeline(transaction=True) as pipe:
            if gone := [camera_id for camera_id in changed if camera_id not in state]:
                pipe.hdel(STATE_KEY, *gone)
            pipe.hset(STATE_KEY, mapping=state)
            pipe.expire(STATE_KEY, _STATE_SECONDS)
            await pipe.execute()
        self._snapshot_at = time.monotonic()

    async def _restore(self) -> None:
        state = await self.redis.hgetall(STATE_KEY)
        self.positions = {STREAM: state.pop("position", "0"), environment.STREAM: state.pop("around", "0")}
        known = state.pop("version", None) == _STATE_VERSION
        travels = state.pop(_JOURNEYS, None)
        if travels and known:
            try:
                self.journeys.memory = _journeys.validate_json(travels)
            except ValidationError:
                logger.warning("O caminho de quem andava entre as câmeras é de outra versão e foi descartado")
        for name in filter(self.around.owns, [*state]):
            self.around.restore(name, state.pop(name))
        for camera_id, raw in state.items():
            # A câmera que não existe mais, ou cuja memória não serve, também precisa ser regravada.
            self._changed.add(camera_id)
            scene = self.scenes.get(camera_id)
            if scene is None:
                continue
            try:
                if known:
                    scene.memory = _memory.validate_json(raw)
                    continue
            except ValidationError:
                pass
            logger.warning("A memória da câmera %s é de outra versão e foi descartada", scene.plan.name)

    async def expire(self) -> None:
        removed = await self.store.expire(self.options.history_days, self.visit_days)
        if removed:
            logger.info("%d registros de comportamento antigos apagados", removed)
