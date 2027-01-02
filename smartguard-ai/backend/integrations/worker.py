"""Serviço ``integrations``: a ligação com outros sistemas da casa.

Lê no Home Assistant os sensores físicos que a pessoa escolheu e conta ao serviço ``engine`` o que cada um marca.
No outro sentido, publica por MQTT o que este sistema vê, para as automações da casa. Uma coisa não depende da
outra. Se este serviço parar, as câmeras, a gravação e a análise de imagens continuam como estão.
"""

import asyncio
import json
import logging
import time
from datetime import datetime
from typing import Any
from uuid import UUID

from redis.exceptions import RedisError
from sqlalchemy import select

from backend.core.bus import dumps
from backend.core.clock import utcnow
from backend.core.config import Settings
from backend.core.crypto import SecretUnreadableError, decrypt
from backend.database.models import Integration, Sensor
from backend.environmental import state as environment
from backend.integrations.homeassistant import (
    KEY,
    PURPOSE,
    Entity,
    HomeAssistant,
    HomeAssistantError,
    Link,
    TokenRefusedError,
)
from backend.integrations.publisher import REFRESH_SECONDS, Publisher
from backend.integrations.state import FOUND_KEY, FRESH_SECONDS, STATUS_KEY
from backend.workers.base import Worker

logger = logging.getLogger(__name__)

# De quanto em quanto tempo o que cada sensor marca é repetido para quem decide.
_REPEAT_SECONDS = 30
_RETRY_SECONDS = (2, 5, 10, 20, 30)
# O Home Assistant avisa a pessoa a cada token recusado. Não vale insistir.
_REFUSED_SECONDS = 1800
_RELOAD_SECONDS = 60


class IntegrationsWorker(Worker):
    name = "integrations"

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.link: Link | None = None
        # Motivo de não haver conexão mesmo com a integração ligada.
        self.problem: str | None = None
        self.sensors: dict[str, Sensor] = {}
        # O que o Home Assistant mostra agora. Nulo sem conexão.
        self.entities: dict[str, Entity] | None = None
        self.wake = asyncio.Event()
        self._job: asyncio.Task[None] | None = None
        self._joined: Link | None = None
        self._rejoin = False
        # Uma repetição não pode passar na frente de uma mudança que acabou de chegar.
        self._order = asyncio.Lock()
        self._status: dict[str, Any] = {"state": "off", "detail": None, "version": None, "since": utcnow()}
        self._told: dict[UUID, tuple[Any, ...]] = {}
        self._failures = 0
        self.publisher = Publisher(settings, self.db, self.redis, self.bus)

    async def run(self) -> None:
        publisher = self.publisher
        async with asyncio.TaskGroup() as group:
            group.create_task(self._listen())
            group.create_task(self.every(_RELOAD_SECONDS, self.follow, wake=self.wake, slowest=10))
            group.create_task(self.every(_REPEAT_SECONDS, self.repeat))
            group.create_task(self.every(_REPEAT_SECONDS, publisher.follow, wake=publisher.changed))
            group.create_task(self.every(REFRESH_SECONDS, publisher.refresh, wake=publisher.news, slowest=30))

    async def cleanup(self) -> None:
        await self._leave()
        await self.publisher.leave()

    async def _listen(self) -> None:
        async for raw in self.bus.listen():
            message = json.loads(raw)
            self.publisher.hear(message.get("type"), message.get("data") or {})
            match message.get("type"):
                case "integration.changed" if message["data"].get("key") == KEY:
                    # Salvar de novo, mesmo sem mudar nada, é pedir outra tentativa.
                    self._rejoin = True
                    self.wake.set()
                case "sensor.changed":
                    self.wake.set()

    # ------------------------------------------------------------ cadastro

    async def load(self) -> None:
        async with self.db.session() as session:
            saved = await session.get(Integration, KEY)
            rows = await session.scalars(select(Sensor).where(Sensor.source == KEY, Sensor.enabled))
            self.sensors = {row.external_id: row for row in rows}
            self.link = self.problem = None
            if saved is None or not saved.enabled or not saved.secret_encrypted:
                return
            try:
                token = decrypt(saved.secret_encrypted, PURPOSE)
            except SecretUnreadableError:
                self.problem = "O token salvo não pôde ser lido. Cole o token de novo."
                return
            self.link = Link(saved.config["address"], token, saved.config.get("verify_tls", True))

    async def follow(self) -> None:
        """Mantém a conexão de acordo com o que está salvo."""
        await self.load()
        stopped = self.link is not None and (self._job is None or self._job.done())
        if self._rejoin or stopped or self.link != self._joined:
            self._rejoin = False
            await self._leave()
            self._joined = self.link
            if self.link is not None:
                self._job = asyncio.create_task(self._stay(self.link), name="Home Assistant")
        if self.link is None:
            await self._tell("error" if self.problem else "off", self.problem)
        await self.repeat()

    async def _leave(self) -> None:
        job, self._job = self._job, None
        if job is not None:
            job.cancel()
            (error,) = await asyncio.gather(job, return_exceptions=True)
            if isinstance(error, Exception):
                logger.error("A conexão com o Home Assistant parou por um erro", exc_info=error)
        self.entities = None

    # ------------------------------------------------------------ conexão

    async def _stay(self, link: Link) -> None:
        """Fica conectado até ser cancelado."""
        self._failures = 0
        await self._tell("connecting")
        while True:
            wait = _RETRY_SECONDS[min(self._failures, len(_RETRY_SECONDS) - 1)]
            try:
                await self._talk(link)
            except TokenRefusedError as exc:
                error, wait = str(exc), _REFUSED_SECONDS
            except HomeAssistantError as exc:
                error = str(exc)
            except (RedisError, OSError) as exc:
                # Foi o servidor, e não a casa: volta assim que as mensagens internas voltarem.
                logger.warning("Mensagens internas fora do ar: %s", exc)
                self.entities = None
                await asyncio.sleep(2)
                continue
            self._failures += 1
            self.entities = None
            if self._failures in (1, 10) or self._failures % 100 == 0:
                logger.warning("Sem conexão com o Home Assistant: %s", error)
            try:
                # Enquanto tenta de novo, o painel continua mostrando por que caiu.
                await self._tell("error", error)
                await self.repeat()
            except (RedisError, OSError) as exc:
                logger.debug("Situação não publicada: %s", exc)
            await asyncio.sleep(wait)

    async def _talk(self, link: Link) -> None:
        """Uma conexão, do começo ao fim. Sempre termina com um erro."""
        async with HomeAssistant(link) as home:
            async for news in home.follow():
                if not isinstance(news, list):
                    await self._learn(news)
                    continue
                self.entities, self._failures = {entity.external_id: entity for entity in news}, 0
                logger.info("Conectado ao Home Assistant %s", home.version or "")
                await self._tell("online", version=home.version)
                await self.repeat()

    async def _learn(self, news: Entity | str) -> None:
        """Um item mudou, ou deixou de existir."""
        assert self.entities is not None
        if isinstance(news, str):
            if self.entities.pop(news, None) is None:
                return
            name = news
        else:
            self.entities[news.external_id] = news
            name = news.external_id
        if name in self.sensors:
            await self._publish([self.sensors[name]])

    async def _tell(self, state: str, detail: str | None = None, *, version: str | None = None) -> None:
        now = {"state": state, "detail": detail, "version": version}
        if any(self._status[key] != value for key, value in now.items()):
            self._status = {**now, "since": utcnow()}
            await self._write_status()
            await self.bus.publish("integration.status", {"key": KEY, **self._status})

    async def _write_status(self) -> None:
        await self.redis.set(STATUS_KEY, dumps(self._status), ex=FRESH_SECONDS)

    # ------------------------------------------------------------ sensores

    async def repeat(self) -> None:
        """Renova tudo o que outros leem. Quem decide precisa saber que o sensor continua como estava."""
        await self._write_status()
        entities = [*(self.entities or {}).values()]
        found = [
            {
                "external_id": entity.external_id, "name": entity.name, "kind": entity.kind,
                "numeric": entity.numeric, "state": entity.state, "value": entity.value, "unit": entity.unit,
            }
            for entity in sorted(entities, key=lambda entity: (entity.kind is None, entity.name.casefold()))
        ]  # fmt: skip
        await self.redis.set(FOUND_KEY, dumps(found), ex=FRESH_SECONDS)
        await self._publish([*self.sensors.values()])
        await environment.sensors.keep_only(self.redis, {sensor.id for sensor in self.sensors.values()})

    async def _publish(self, sensors: list[Sensor]) -> None:
        async with self._order:
            await self._publish_now(sensors)

    async def _publish_now(self, sensors: list[Sensor]) -> None:
        now = time.time()
        board: dict[UUID, dict[str, Any]] = {}
        async with self.redis.pipeline(transaction=False) as pipe:
            for sensor in sensors:
                entity = (self.entities or {}).get(sensor.external_id)
                answering = entity is not None and entity.answering
                message = {
                    "at": round(now * 1000), "state": entity.state if entity and answering else "",
                    "value": entity.value if entity and answering else None,
                }  # fmt: skip
                pipe.xadd(
                    environment.STREAM, {"s": str(sensor.id), "d": dumps(message)}, maxlen=environment.STREAM_LENGTH
                )
                board[sensor.id] = self._shown(sensor, entity)
            await pipe.execute()
        await environment.sensors.write(self.redis, board)
        for sensor_id, shown in board.items():
            sign = (shown["state"], shown["value"])
            if self._told.get(sensor_id) != sign:
                self._told[sensor_id] = sign
                await self.bus.publish("sensor.state", {"id": sensor_id, **shown})

    def _shown(self, sensor: Sensor, entity: Entity | None) -> dict[str, Any]:
        """Como o painel mostra o sensor."""
        if self.entities is None:
            return dict(environment.UNKNOWN)
        if entity is None:
            return {**environment.UNKNOWN, "state": "missing"}
        state: str = entity.state or "silent"
        if entity.numeric:
            over = entity.value is not None and sensor.limit is not None and entity.value > sensor.limit
            state = "silent" if entity.value is None else "on" if over else "off"
        changed = datetime.fromisoformat(entity.changed_at) if entity.changed_at else None
        return {"state": state, "value": entity.value, "changed_at": changed}
