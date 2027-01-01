"""Avisa quando a própria vigilância tem um problema: câmera sem imagem, disco cheio, serviço parado, falta de luz.

Cada problema é avisado uma vez, quando começa e quando acaba, e vários ao mesmo tempo saem em uma mensagem só. O
que já foi dito fica no Redis. Se ele for perdido, a chave de cada mensagem no banco ainda evita que ela se repita.
"""

import hashlib
import json
from collections.abc import Collection, Iterable
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import Any
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import select, update

from backend.cameras import state as cameras_state
from backend.core.bus import METRICS_HISTORY, SERVICES_KEY, dumps
from backend.core.clock import utcnow
from backend.database.models import Camera, Notification, Recipient, Sensor
from backend.database.session import Database
from backend.integrations.state import STATUS_KEY as HOME_KEY
from backend.notifications import outbox
from backend.notifications.catalog import Topic
from backend.notifications.message import Place, about_system
from backend.notifications.policy import AlertSettings, Wants, active
from backend.recorder.state import STORAGE_KEY
from backend.risk_engine.levels import Level
from backend.system import settings as system_settings

TOLD_KEY = "sg:notifier:told"
ALIVE_KEY = "sg:notifier:alive"

# Uma queda de luz derruba várias câmeras com segundos de diferença: saem na mesma mensagem.
_TOGETHER = timedelta(seconds=30)
# Voltou de verdade, e não por um instante. Com outras ainda voltando, espera por elas até o segundo prazo.
_STEADY, _STEADY_AT_MOST = timedelta(seconds=20), timedelta(seconds=90)
# Uma atualização do sistema reinicia os serviços em segundos.
_SERVICE_OFF = timedelta(seconds=90)
# O Home Assistant leva minutos para reiniciar.
_HOME_OFF = timedelta(minutes=5)
_OUTAGE = timedelta(minutes=5)
_STORAGE_RANK = {"ok": 0, "recycling": 1, "full": 2, "stopped": 3}
_STORAGE_LEVEL: dict[str, Level] = {
    "ok": "info",
    "recycling": "attention",
    "full": "suspect",
    "stopped": "critical",
}
_STORAGE_STEADY, _SAME_STORAGE = timedelta(seconds=60), timedelta(hours=24)
# Parados, deixam a vigilância incompleta. Os outros têm a sua própria tela, ou são este serviço mesmo.
_SERVICES = {"recorder", "vision", "engine", "cameras", "integrations", "api", "go2rtc", "mqtt", "monitor"}

# Do que se trata, como "camera:<id>", e o que foi dito: desde quando, com que mensagem e a quem.
type Told = dict[str, dict[str, Any]]


class Watch:
    def __init__(self, db: Database, redis: Redis) -> None:
        self.db = db
        self.redis = redis
        # Mensagens postas na fila na última olhada.
        self.created = 0
        self._storage: tuple[str, datetime] | None = None
        # Desde quando o monitor não conta como estão os serviços.
        self._quiet: datetime | None = None

    async def look(self, channels: Collection[str]) -> int:
        """Devolve quantas mensagens entraram na fila."""
        now, self.created = utcnow(), 0
        raw = await self.redis.hgetall(TOLD_KEY)  # type: ignore[misc]
        told: Told = {key: json.loads(value) for key, value in raw.items()}
        before = {key: dumps(value) for key, value in told.items()}
        async with self.db.session() as session:
            people = active(await session.scalars(select(Recipient)), channels)
            settings = await system_settings.load(session, "alerts", AlertSettings)
            self.place = Place.of(await system_settings.load_general(session))
            query = select(Camera.id, Camera.name).where(Camera.enabled)
            cameras: dict[str, str] = {str(row.id): row.name for row in await session.execute(query)}
            sensors = await session.scalar(select(Sensor.id).where(Sensor.enabled).limit(1)) is not None
        await self._cameras(people, told, cameras, timedelta(minutes=settings.offline_minutes), now)
        await self._disk(people, told, now)
        await self._services(people, told, now, sensors=sensors)
        await self._keep(told, before)
        return self.created

    async def _keep(self, told: Told, before: dict[str, str]) -> None:
        now = {key: dumps(value) for key, value in told.items()}
        if gone := before.keys() - now.keys():
            await self.redis.hdel(TOLD_KEY, *gone)  # type: ignore[misc]
        if fresh := {key: value for key, value in now.items() if before.get(key) != value}:
            await self.redis.hset(TOLD_KEY, mapping=fresh)  # type: ignore[misc]

    # ------------------------------------------------------------ mensagens

    async def _say(
        self, people: Iterable[Wants], topic: Topic, key: str, details: dict[str, Any], level: Level, now: datetime
    ) -> list[str]:
        """Põe o aviso na fila de quem quer saber disto. Devolve quem soube, agora ou antes."""
        title, to = about_system(details, now=now, place=self.place).title, []
        async with self.db.session() as session:
            for wants in people:
                if topic in wants.system:
                    added = await outbox.put(
                        session, wants, "system", key, title=title, happened_at=now, level=level, details=details
                    )  # fmt: skip
                    self.created += added is not None
                    to.append(str(wants.id))
        return to

    async def _over(
        self, people: list[Wants], topic: Topic, key: str, about: str, items: list[dict[str, Any]], now: datetime,
        **more: Any,
    ) -> None:  # fmt: skip
        """Acabou. Só interessa a quem soube que tinha começado."""
        for wants in people:
            mine = [item for item in items if str(wants.id) in item["off"]["to"]]
            keys = {item["off"]["key"] for item in mine}
            unsaid = {name for name in keys if await self._withdraw(wants.id, name)}
            shown = [
                {name: value for name, value in item.items() if name != "off"}
                for item in mine
                if item["off"]["key"] not in unsaid
            ]
            if shown:
                await self._say([wants], topic, key, {"about": about, "items": shown, **more}, "info", now)

    async def _withdraw(self, recipient_id: UUID, key: str) -> bool:
        """O problema acabou antes de o aviso sair: os dois avisos perdem o sentido."""
        mine = (Notification.recipient_id == recipient_id, Notification.key == key)
        async with self.db.session() as session:
            result = await session.execute(
                update(Notification)
                .where(*mine, Notification.status == "waiting")
                .values(status="canceled", error="Voltou ao normal antes do envio.")
            )
        return bool(result.rowcount)  # type: ignore[attr-defined]

    # ------------------------------------------------------------ câmeras

    async def _cameras(
        self, people: list[Wants], told: Told, cameras: dict[str, str], limit: timedelta, now: datetime
    ) -> None:
        statuses = await cameras_state.board.read_all(self.redis)
        since: dict[str, dict[str, datetime]] = {"offline": {}, "online": {}}
        for number in cameras:
            status = statuses.get(number, cameras_state.UNKNOWN)
            if status["since"] and status["status"] in since:
                since[status["status"]][number] = datetime.fromisoformat(status["since"])
        for name in [name for name in told if name.startswith("camera:") and name[7:] not in cameras]:
            del told[name]  # excluída ou desligada de propósito

        fresh = {number: at for number, at in since["offline"].items() if f"camera:{number}" not in told}
        if any(now - at >= limit for at in fresh.values()):
            items = [
                {
                    "id": number,
                    "name": cameras[number],
                    "since": at.isoformat(),
                    "reason": statuses[number]["reason"],
                }
                for number, at in sorted(fresh.items(), key=lambda item: item[1])
                if now - at >= limit - _TOGETHER
            ]
            key = _key("cameras_off", items[0]["since"], [item["id"] for item in items])
            for item in items:
                told[f"camera:{item['id']}"] = {"since": item["since"], "key": key, "to": []}
            for wants in people:
                mine = [item for item in items if not wants.cameras or UUID(item["id"]) in wants.cameras]
                if mine:
                    details = {"about": "cameras_off", "items": mine}
                    to = await self._say([wants], "cameras", key, details, "suspect", now)
                    for item in mine:
                        told[f"camera:{item['id']}"]["to"] += to

        back = {number: now - at for number, at in since["online"].items() if f"camera:{number}" in told}
        if _settled(back.values()):
            items = []
            for number in [number for number, steady in back.items() if steady >= _STEADY]:
                off = told.pop(f"camera:{number}")
                missing = since["online"][number] - datetime.fromisoformat(off["since"])
                seconds = missing.total_seconds()
                items.append({"id": number, "name": cameras[number], "off": off, "seconds": seconds})
            key = _key("cameras_on", now.isoformat(), [item["id"] for item in items])
            await self._over(people, "cameras", key, "cameras_on", items, now)

    # ------------------------------------------------------------ disco

    async def _disk(self, people: list[Wants], told: Told, now: datetime) -> None:
        raw = await self.redis.get(STORAGE_KEY)
        if raw is None:
            return  # o gravador não está respondendo, e isso é outro aviso
        storage = json.loads(raw)
        code = storage["code"] if storage["code"] in _STORAGE_RANK else "ok"
        if self._storage is None or self._storage[0] != code:
            self._storage = (code, now)
        last = told.get("storage", {"code": "ok", "said": {}})
        before = last["code"]
        # A gravação parada não espera. O resto pode ser um vaivém no limite.
        if code == before or (code != "stopped" and now - self._storage[1] < _STORAGE_STEADY):
            return
        said = {name: at for name, at in last["said"].items() if now - datetime.fromisoformat(at) < _SAME_STORAGE}
        told["storage"] = {"code": code, "said": said}
        worse = _STORAGE_RANK[code] > _STORAGE_RANK[before]
        # A gravação voltou, mesmo que o disco continue no limite.
        solved = _STORAGE_RANK[before] >= _STORAGE_RANK["full"] > _STORAGE_RANK[code]
        if not solved and (not worse or code in said):
            return
        shown = "ok" if solved else code
        said[shown] = now.isoformat()
        details = {"about": "storage", "code": shown, "since": now.isoformat(), "percent": storage.get("percent")}
        key = _key("storage", f"{now:%Y-%m-%dT%H}", [shown])
        await self._say(people, "storage", key, details, _STORAGE_LEVEL[shown], now)

    # ------------------------------------------------------------ serviços

    async def _stopped(self, now: datetime, *, sensors: bool) -> dict[str, tuple[str, datetime]]:
        """Nome e início da parada de cada serviço parado."""
        raw = await self.redis.get(SERVICES_KEY)
        if raw is None:
            self._quiet = self._quiet or now
            return {"monitor": ("Monitor do sistema", self._quiet)}
        self._quiet = None
        found = {
            item["name"]: (item["label"], datetime.fromisoformat(item["since"]))
            for item in json.loads(raw)
            if item["status"] == "offline" and item["name"] in _SERVICES
        }
        home = json.loads(await self.redis.get(HOME_KEY) or "{}")
        if sensors and home.get("state") == "error":
            # Sem ele, os sensores de fumaça e de gás não avisam.
            found["home_assistant"] = ("Home Assistant", datetime.fromisoformat(home["since"]))
        return found

    async def _services(self, people: list[Wants], told: Told, now: datetime, *, sensors: bool) -> None:
        stopped = await self._stopped(now, sensors=sensors)
        fresh = {
            # Quanto falta para cada um contar como parado. Negativo: já conta.
            name: (_HOME_OFF if name == "home_assistant" else _SERVICE_OFF) - (now - at)
            for name, (_, at) in stopped.items()
            if f"service:{name}" not in told
        }
        if any(left <= timedelta(0) for left in fresh.values()):
            items = [
                {"service": name, "name": stopped[name][0], "since": stopped[name][1].isoformat()}
                for name, left in fresh.items()
                if left <= _TOGETHER
            ]
            key = _key("service_off", items[0]["since"], [item["service"] for item in items])
            to = await self._say(people, "server", key, {"about": "service_off", "items": items}, "critical", now)
            for item in items:
                about = {"since": item["since"], "key": key, "to": to, "name": item["name"]}
                told[f"service:{item['service']}"] = about

        mine = [name for name in told if name.startswith("service:")]
        back = [name for name in mine if name[8:] not in stopped]
        for name in mine:
            if name in back:
                told[name].setdefault("back", now.isoformat())
            else:
                told[name].pop("back", None)
        steady = {name: now - datetime.fromisoformat(told[name]["back"]) for name in back}
        if _settled(steady.values()):
            items = []
            for name in [name for name in back if steady[name] >= _STEADY]:
                off = told.pop(name)
                missing = datetime.fromisoformat(off["back"]) - datetime.fromisoformat(off["since"])
                seconds = missing.total_seconds()
                items.append({"service": name[8:], "name": off["name"], "off": off, "seconds": seconds})
            left = any(name.startswith("service:") for name in told)
            key = _key("service_on", now.isoformat(), [item["service"] for item in items])
            await self._over(people, "server", key, "service_on", items, now, all=not left)

    # ------------------------------------------------------------ servidor

    async def alive(self) -> None:
        await self.redis.set(ALIVE_KEY, utcnow().isoformat())

    async def wake_up(self, channels: Collection[str]) -> int:
        """Ao ligar: conta se o servidor inteiro ficou parado, por falta de luz, por exemplo.

        Este serviço parado sozinho não é uma parada do sistema. O monitor mede o servidor a cada poucos segundos:
        se ele também não mediu nada naquele tempo, nada estava funcionando.
        """
        now, raw, self.created = utcnow(), await self.redis.get(ALIVE_KEY), 0
        await self.alive()
        last = datetime.fromisoformat(raw) if raw else now
        if now - last < _OUTAGE:
            return 0
        entries = await self.redis.xrange(METRICS_HISTORY, min=round(last.timestamp() * 1000))
        measured = [datetime.fromtimestamp(int(number.split("-")[0]) / 1000, UTC) for number, _ in entries]
        gap, since = max((after - before, before) for before, after in pairwise([last, *measured, now]))
        if gap < _OUTAGE:
            return 0
        details = {"about": "server_back", "since": since.isoformat(), "until": (since + gap).isoformat()}
        async with self.db.session() as session:
            people = active(await session.scalars(select(Recipient)), channels)
            self.place = Place.of(await system_settings.load_general(session))
        await self._say(people, "server", _key("server_back", since.isoformat(), []), details, "suspect", now)
        return self.created


def _settled(steady: Collection[timedelta]) -> bool:
    """Todos já voltaram de verdade, ou o primeiro já espera há bastante tempo pelos outros."""
    return bool(steady) and (min(steady) >= _STEADY or max(steady) >= _STEADY_AT_MOST)


def _key(about: str, moment: str, parts: Iterable[str]) -> str:
    digest = hashlib.sha256("|".join(sorted(parts)).encode()).hexdigest()[:12]
    return f"{about}:{moment[:26]}:{digest}"
