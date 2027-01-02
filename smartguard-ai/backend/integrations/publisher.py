"""Conta ao Home Assistant, por MQTT, o que está acontecendo. Ele cria cada item sozinho.

A cada mudança, tudo é calculado de novo a partir do banco e das situações em tempo real, e só o que ficou diferente
é publicado. Perder um aviso, cair ou reiniciar não deixa nada errado do outro lado.
"""

import asyncio
import json
import logging
import tempfile
import uuid
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import Any

import aiomqtt
from redis.asyncio import Redis

from backend.core.bus import EventBus
from backend.core.bus import dumps as for_redis
from backend.core.clock import utcnow
from backend.core.config import Settings
from backend.core.crypto import SecretUnreadableError
from backend.core.mqtt import MqttLink, MqttServer
from backend.database.models import BehaviorEvent, Clip, Integration, ObjectTrack
from backend.database.session import Database
from backend.integrations import alerts, broker, entities
from backend.integrations.alerts import Alert
from backend.integrations.entities import OFFLINE, ONLINE, Naming, Now, dumps
from backend.integrations.panorama import Panorama
from backend.integrations.state import FRESH_SECONDS, MQTT_LAST_KEY, MQTT_STATUS_KEY, MQTT_TOLD_KEY, TEST
from backend.notifications.media import MediaDesk
from backend.notifications.photographer import NotYet, Photographer
from backend.recorder import moments
from backend.risk_engine.levels import Level

logger = logging.getLogger(__name__)

# Mesmo sem novidade, confere tudo neste ritmo.
REFRESH_SECONDS = 30
# Em um lugar movimentado os números mudam várias vezes por segundo.
_BREATH = 1.0
_GOODBYE_SECONDS = 8
# A foto de um acontecimento leva alguns segundos. Com o servidor com problema, vai sem ela.
_PHOTO_TRIES, _PHOTO_PAUSE = 20, 1.0
_PHOTO_REFUSALS = 2
NO_PHOTO = Path(__file__).with_name("sem-foto.jpg")

_FROM_DATABASE = {"incident.updated", "camera.changed", "sensor.changed", "settings.updated"}
_LIVE = {"camera.status", "recording.status", "track.count", "track.status", "system.storage", "system.services"}


@dataclass(frozen=True, slots=True)
class _Plan:
    server: MqttServer
    names: Naming


@dataclass(frozen=True, slots=True)
class _Note:
    """Um aviso a publicar: ``last`` é o que fica como último alerta, com o acontecimento de onde sai a foto."""

    last: dict[str, Any]
    # De que incidente, e como ele estava. Nulos em um teste.
    incident: str | None = None
    sign: tuple[str, Level] | None = None


class Publisher:
    def __init__(self, settings: Settings, db: Database, redis: Redis, bus: EventBus) -> None:
        self.settings = settings
        self.db = db
        self.redis = redis
        self.bus = bus
        self.panorama = Panorama(db, redis)
        self.desk = MediaDesk(
            settings.data_dir, Path(tempfile.gettempdir()) / f"casa-{uuid.uuid4().hex[:8]}",
            partial(moments.find, db, settings.data_dir),
        )  # fmt: skip
        self.photographer = Photographer(db, redis, self.desk, settings.go2rtc_rtsp_url)
        # Algo mudou e pode precisar ser contado.
        self.news = asyncio.Event()
        # O que foi escolhido no painel mudou.
        self.changed = asyncio.Event()
        self.plan: _Plan | None = None
        self.link: MqttLink | None = None
        self._job: asyncio.Task[None] | None = None
        self._again = self._test = False
        self._lock = asyncio.Lock()
        # O que o servidor MQTT guarda de nós, nesta conexão, e o que ele guardava antes e não existe mais.
        self._said: dict[str, str] = {}
        self._stray: set[str] = set()
        self._greeted = False
        # O que já foi avisado de cada incidente em andamento, e o último aviso. Ficam no Redis.
        self._told: dict[str, tuple[str, Level]] | None = None
        self._last: dict[str, Any] | None = None
        self._photo: asyncio.Task[None] | None = None
        self._status: dict[str, Any] = {
            "state": "off", "detail": None, "since": utcnow(), "entities": None, "cameras": None,
        }  # fmt: skip

    # ------------------------------------------------------------ avisos do sistema

    def hear(self, kind: str, data: dict[str, Any]) -> None:
        if kind in _FROM_DATABASE:
            self.panorama.stale = True
            self.news.set()
        elif kind in _LIVE:
            self.news.set()
        elif data.get("key") == broker.KEY and kind in ("integration.changed", TEST):
            if kind == TEST:
                self._test = True
                self.news.set()
            else:
                # Salvar de novo, mesmo sem mudar nada, é pedir para refazer tudo.
                self._again = True
                self.changed.set()

    # ------------------------------------------------------------ ligação

    async def follow(self) -> None:
        """Mantém a ligação de acordo com o que está salvo."""
        plan, problem = await self._wanted()
        stopped = plan is not None and (self._job is None or self._job.done())
        if self._again or stopped or plan != self.plan:
            self._again = False
            await self._leave(forget=self._moved(plan))
            self.plan = plan
            if plan is not None:
                await self._tell("connecting")
                self._join(plan)
        if plan is None:
            await self._tell("error" if problem else "off", problem)
        await self._write_status()

    async def _wanted(self) -> tuple[_Plan | None, str | None]:
        async with self.db.session() as session:
            saved = await session.get(Integration, broker.KEY)
        if saved is None or not saved.enabled:
            return None, None
        config = broker.read(saved.config)
        try:
            server = broker.server_of(config, saved.secret_encrypted, self.settings)
        except SecretUnreadableError:
            return None, "A senha salva não pôde ser lida. Digite a senha de novo."
        return _Plan(server, Naming(broker.node(), config.prefix, config.discovery_prefix, config.photo)), None

    def _moved(self, plan: _Plan | None) -> bool:
        """O que foi publicado no lugar antigo não pode ficar para trás."""
        old = self.plan
        if old is None:
            return False
        where = (old.server.host, old.server.port, old.names.prefix, old.names.discovery)
        return plan is None or where != (
            plan.server.host, plan.server.port, plan.names.prefix, plan.names.discovery,
        )  # fmt: skip

    def _join(self, plan: _Plan) -> None:
        names = plan.names
        self.link = MqttLink(
            plan.server, names.node, tell=self._connection,
            will=aiomqtt.Will(names.status, OFFLINE, qos=1, retain=True),
        )  # fmt: skip
        topics = (f"{names.discovery}/+/{names.node}/+/config", f"{names.prefix}/cameras/#")
        self._job = asyncio.create_task(self.link.run(topics, self._heard), name="MQTT")

    async def _connection(self, problem: str | None) -> None:
        if problem:
            # Um teste só serve na hora em que é pedido.
            self._test = False
            await self._tell("error", problem)
            return
        self._said, self._stray, self._greeted = {}, set(), False
        self.news.set()

    def _heard(self, topic: str, payload: bytes, stored: bool) -> None:
        """Restos de câmeras excluídas ou renomeadas enquanto este serviço estava parado.

        Um conteúdo vazio é alguém apagando o item no Home Assistant, e isso é respeitado até a próxima conexão.
        """
        if stored and payload and topic not in self._said:
            self._stray.add(topic)
            self.news.set()

    async def leave(self) -> None:
        """Este serviço vai parar: os itens ficam indisponíveis, mas continuam existindo."""
        await self._leave(forget=False)
        self.desk.clear()

    async def _leave(self, *, forget: bool) -> None:
        if self._photo is not None:
            self._photo.cancel()
        async with self._lock:
            link, plan, job = self.link, self.plan, self._job
            self.link = self._job = None
            if link is not None and plan is not None and link.connected:
                with suppress(TimeoutError, ConnectionError):
                    async with asyncio.timeout(_GOODBYE_SECONDS):
                        if forget:
                            await _erase(link, [*self._said, plan.names.picture, plan.names.status])
                        else:
                            await link.publish(plan.names.status, OFFLINE, retain=True, qos=1)
            if job is not None:
                job.cancel()
                (error,) = await asyncio.gather(job, return_exceptions=True)
                if isinstance(error, Exception):
                    logger.error("A ligação por MQTT parou por um erro", exc_info=error)

    async def _tell(self, state: str, detail: str | None = None, **more: int) -> None:
        now = {"state": state, "detail": detail, "entities": None, "cameras": None, **more}
        if any(self._status[key] != value for key, value in now.items()):
            since = self._status["since"] if self._status["state"] == state else utcnow()
            self._status = {**now, "since": since}
            await self._write_status()
            await self.bus.publish("integration.status", {"key": broker.KEY, **self._status})

    async def _write_status(self) -> None:
        await self.redis.set(MQTT_STATUS_KEY, for_redis(self._status), ex=FRESH_SECONDS)

    # ------------------------------------------------------------ publicação

    async def refresh(self) -> None:
        """Calcula tudo de novo e publica o que mudou."""
        async with self._lock:
            link, plan = self.link, self.plan
            if link is None or plan is None or not link.connected:
                return
            await self._remember()
            now = await self.panorama.read()
            notes, wait = self._fresh(now)
            last = notes[-1].last if notes else self._last
            try:
                await self._say(link, plan.names, replace(now, last=last and last["payload"]))
                for note in notes:
                    # Depois de todo o resto: quem reage ao aviso já encontra os outros itens atualizados.
                    await _send(link, plan.names.events, dumps(note.last["payload"]))
            except ConnectionError:
                return  # a próxima conexão recomeça, e nada foi dado como contado
            await self._save(notes, last)
            self._picture(link, plan.names)
        self._look_again(wait.total_seconds() if wait else None)
        await asyncio.sleep(_BREATH)

    async def _say(self, link: MqttLink, names: Naming, now: Now) -> None:
        wanted = entities.messages(now, names)
        gone = [topic for topic in (*self._said, *self._stray) if topic not in wanted]
        if not self._greeted:
            gone += [topic for topic in entities.optional(names) if topic not in wanted]
        await _erase(link, gone)
        for topic in gone:
            self._said.pop(topic, None)
        # Outros restos podem ter chegado enquanto estes eram apagados.
        self._stray -= {*gone, *wanted}
        for topic, payload in wanted.items():
            if self._said.get(topic) != payload:
                await _send(link, topic, payload, retain=True)
                self._said[topic] = payload
        if not self._greeted:
            await _send(link, names.status, ONLINE, retain=True)
            self._greeted = True
        found = entities.items(now, names)
        await self._tell("online", entities=len(found), cameras=len(now.cameras))

    def _look_again(self, wait: float | None) -> None:
        """Algo vai mudar só com a passagem do tempo."""
        waits = [value for value in (wait, self.panorama.soon) if value is not None]
        if waits:
            asyncio.get_running_loop().call_later(min(waits) + 0.05, self.news.set)

    # ------------------------------------------------------------ alertas

    async def _remember(self) -> None:
        if self._told is None:
            raw = await self.redis.hgetall(MQTT_TOLD_KEY)  # type: ignore[misc]
            last = await self.redis.get(MQTT_LAST_KEY)
            self._told = {key: tuple(json.loads(value)) for key, value in raw.items()}
            self._last = json.loads(last) if last else None

    def _fresh(self, now: Now) -> tuple[list["_Note"], timedelta | None]:
        """O que precisa ser avisado agora. O mais novo passa a ser o último alerta."""
        assert self._told is not None
        found, wait = alerts.fresh(now.alerts, self._told, now.at)
        notes = [
            _Note(
                {"payload": _payload(alert, now), "event": str(alert.incident.lead_id or ""), "photo": False},
                str(alert.incident.id), (alert.main.key, alert.level),
            )
            for alert in found
        ]  # fmt: skip
        if self._test:
            notes.append(_Note({"payload": _test(now), "event": None, "photo": False}))
        return notes, wait

    async def _save(self, notes: list["_Note"], last: dict[str, Any] | None) -> None:
        assert self._told is not None
        fresh = {note.incident: note.sign for note in notes if note.incident and note.sign}
        self._told |= fresh
        self._last = last
        if any(note.incident is None for note in notes):
            self._test = False
        over = self._told.keys() - self.panorama.open
        for key in over:
            del self._told[key]
        if over:
            await self.redis.hdel(MQTT_TOLD_KEY, *over)  # type: ignore[misc]
        if fresh:
            mapping = {key: dumps(value) for key, value in fresh.items()}
            await self.redis.hset(MQTT_TOLD_KEY, mapping=mapping)  # type: ignore[misc]
        if notes:
            await self.redis.set(MQTT_LAST_KEY, dumps(last))

    def _picture(self, link: MqttLink, names: Naming) -> None:
        """Começa a preparar a foto do último alerta. A de um alerta anterior, se ainda não saiu, não sai mais."""
        last = self._last
        if not names.photo or last is None or last["photo"] or last.get("refused", 0) >= _PHOTO_REFUSALS:
            return
        if self._photo is not None and not self._photo.done():
            if self._photo.get_name() == _photo_name(last):
                return
            self._photo.cancel()
        self._photo = asyncio.create_task(self._send_picture(link, names, last), name=_photo_name(last))

    async def _send_picture(self, link: MqttLink, names: Naming, last: dict[str, Any]) -> None:
        picture = await self._take(last)
        data = await asyncio.to_thread((picture or NO_PHOTO).read_bytes)
        if await link.publish(names.picture, data, retain=True, qos=1):
            last["photo"] = True
        else:
            # Pode ser a conexão que caiu, ou um servidor que derruba quem manda uma mensagem grande.
            last["refused"] = last.get("refused", 0) + 1
            if last["refused"] == _PHOTO_REFUSALS:
                logger.warning("O servidor MQTT não aceitou a foto do alerta, de %d KB", len(data) // 1024)
        if last is self._last:
            await self.redis.set(MQTT_LAST_KEY, dumps(last))
        self.desk.tidy()

    async def _take(self, last: dict[str, Any]) -> Path | None:
        """Nula quando o alerta não tem imagem nenhuma, como o de um sensor longe das câmeras."""
        name, since = f"casa-{uuid.uuid4().hex[:12]}", utcnow()
        if last["event"] is None:
            sample = await self.photographer.sample(name)
            return sample[0] if sample else None
        for _ in range(_PHOTO_TRIES):
            try:
                async with self.db.session() as session:
                    event = await session.get(BehaviorEvent, uuid.UUID(last["event"])) if last["event"] else None
                    clip = await session.get(Clip, event.clip_id) if event and event.clip_id else None
                    track = await session.get(ObjectTrack, event.track_id) if event and event.track_id else None
                if event is None:
                    return None
                return await self.photographer.best(event, clip, track, since=since, name=name)
            except NotYet:
                pass
            except Exception:
                logger.exception("A foto do alerta ainda não pôde ser preparada")
            await asyncio.sleep(_PHOTO_PAUSE)
        return None


def _photo_name(last: dict[str, Any]) -> str:
    return f"foto {last['event']} {last['payload']['at']}"


def _payload(alert: Alert, now: Now) -> dict[str, Any]:
    about = alerts.details(alert, now=now.at, place=now.place, panel_url=now.panel_url)
    moment = now.at.astimezone(now.place.zone).isoformat(timespec="seconds")
    return {"event_type": alert.main.label, "kind": alert.main.key, "at": moment, **about}


def _test(now: Now) -> dict[str, Any]:
    """Pedido no painel, para conferir uma automação sem esperar por um alerta de verdade."""
    moment = now.at.astimezone(now.place.zone).isoformat(timespec="seconds")
    return {
        "event_type": alerts.TEST, "kind": "test", "at": moment, "title": "Teste do SmartGuard AI",
        "text": "Isto é um teste, pedido no painel. Nada aconteceu.", "score": 0, "level": "info",
        "level_name": "Informativo", "stage": None, "cameras": [], "sensors": [], "place": None, "since": moment,
        "incident": None, "url": now.panel_url or None, "simulation": True,
    }  # fmt: skip


async def _send(link: MqttLink, topic: str, payload: str, *, retain: bool = False) -> None:
    if not await link.publish(topic, payload, retain=retain, qos=1):
        raise ConnectionError(f"A conexão com o servidor MQTT caiu antes de {topic}")


async def _erase(link: MqttLink, topics: Iterable[str]) -> None:
    for topic in topics:
        await _send(link, topic, "", retain=True)
