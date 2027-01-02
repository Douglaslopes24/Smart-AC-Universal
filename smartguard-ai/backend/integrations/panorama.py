"""Junta em um retrato só como tudo está agora: o que o banco guarda e o que cada serviço conta em tempo real."""

import json
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from backend.cameras import state as cameras_state
from backend.core.bus import METRICS_KEY, SERVICES_KEY
from backend.core.clock import utcnow
from backend.core.words import listed
from backend.database.models import Camera, Incident, Sensor
from backend.database.session import Database
from backend.detection import state as vision_state
from backend.integrations.alerts import Alert, alert_of
from backend.integrations.entities import CameraNow, Now
from backend.integrations.state import STATUS_KEY
from backend.notifications.message import Place, link_to
from backend.notifications.policy import AlertSettings
from backend.recorder import state as recorder_state
from backend.risk_engine import incidents
from backend.risk_engine.levels import LABELS, level_of
from backend.risk_engine.retention import DISMISSED
from backend.risk_engine.text import explain
from backend.system import settings as system_settings

logger = logging.getLogger(__name__)

# O que vem do banco é relido a cada aviso de mudança, e também neste ritmo, para o caso de um aviso se perder.
_REREAD = timedelta(seconds=30)
# Uma atualização reinicia os serviços em segundos, e isso não é um problema.
_STEADY = timedelta(seconds=60)
_SENSORS_STEADY = timedelta(minutes=5)
_SAMPLE = timedelta(seconds=60)
_GIGABYTE = 1000**3

_DISK = {
    "stopped": "A gravação parou: o disco está cheio", "full": "O disco está cheio",
    "recycling": "O disco chegou ao limite",
}  # fmt: skip
_RECORDING = {"recording": True, "waiting": False, "off": False, "full": False}


@dataclass(frozen=True, slots=True)
class _Saved:
    cameras: tuple[Camera, ...]
    opened: tuple[Incident, ...]
    alerts: tuple[Alert, ...]
    sensors: frozenset[str]
    place: Place
    panel_url: str


@dataclass(slots=True)
class _Live:
    """Sem notícia de um serviço, o que ele contava fica vazio, e não como estava."""

    cameras: dict[str, dict[str, Any]]
    recorder: dict[str, dict[str, Any]]
    vision: dict[str, dict[str, Any]]
    storage: dict[str, Any] | None
    services: list[dict[str, Any]] | None
    engine: dict[str, Any] | None
    home: dict[str, Any] | None


class Panorama:
    def __init__(self, db: Database, redis: Redis, clock: Callable[[], datetime] = utcnow) -> None:
        self.db = db
        self.redis = redis
        self.clock = clock
        # O que vem do banco mudou e precisa ser lido de novo.
        self.stale = True
        self.open: frozenset[str] = frozenset()
        self._saved: _Saved | None = None
        self._read_at = self._sampled_at = datetime.min.replace(tzinfo=utcnow().tzinfo)
        self._metrics: dict[str, int | None] = {"cpu": None, "memory": None, "gpu": None}
        self._blind: datetime | None = None
        self._people = _Counts()

    async def read(self) -> Now:
        now = self.clock()
        saved = await self._from_database(now)
        try:
            live, blind = await self._from_services(), False
            await self._sample(now)
            self._blind = None
        except (RedisError, OSError):
            self._blind = self._blind or now
            if now - self._blind < _STEADY:
                raise  # uma reconexão, e o que já foi contado ainda vale
            live, blind = _Live({}, {}, {}, None, [], None, None), True
            self._metrics = dict.fromkeys(self._metrics)
        self.open = frozenset(str(incident.id) for incident in saved.opened)
        cameras = tuple(self._camera(camera, live, now) for camera in saved.cameras)
        self._people.keep_only({camera.id for camera in cameras})
        score, risk = _risk(saved)
        return Now(
            place=saved.place, at=now, panel_url=saved.panel_url, cameras=cameras, alerts=saved.alerts,
            score=score, risk=risk, storage=_storage(live.storage), sensors=saved.sensors, **self._metrics,
            problems=("Mensagens internas fora do ar",) if blind else tuple(_problems(live, cameras, now)),
        )  # fmt: skip

    @property
    def soon(self) -> float | None:
        """Em quantos segundos um número vai cair, mesmo que nada aconteça até lá."""
        return self._people.next_in(self.clock())

    # ------------------------------------------------------------ banco

    async def _from_database(self, now: datetime) -> _Saved:
        if self._saved is None or self.stale or now - self._read_at >= _REREAD:
            # Uma mudança que chegue durante a leitura pede outra.
            self.stale = False
            try:
                self._saved = await self._load()
                self._read_at = now
            except (SQLAlchemyError, OSError) as exc:
                self.stale = True
                if self._saved is None:
                    raise
                logger.warning("O Home Assistant continua com o que já sabia, sem o banco de dados: %s", exc)
        return self._saved

    async def _load(self) -> _Saved:
        async with self.db.session() as session:
            cameras = tuple(await session.scalars(select(Camera).order_by(Camera.position, Camera.name)))
            opened = tuple(await session.scalars(
                select(Incident).where(Incident.open).order_by(Incident.score.desc(), Incident.started_at)
            ))  # fmt: skip
            leads = await incidents.leads_of(session, opened)
            sensors = frozenset(await session.scalars(select(Sensor.kind).where(Sensor.enabled).distinct()))
            general = await system_settings.load_general(session)
            settings = await system_settings.load(session, "alerts", AlertSettings)
        found = (alert_of(incident, leads.get(incident.lead_id)) for incident in opened)
        return _Saved(
            cameras, opened, tuple(alert for alert in found if alert), sensors, Place.of(general),
            settings.panel_url,
        )  # fmt: skip

    # ------------------------------------------------------------ serviços

    async def _from_services(self) -> _Live:
        storage, services, engine, home = await self.redis.mget(
            recorder_state.STORAGE_KEY, SERVICES_KEY, vision_state.ENGINE_KEY, STATUS_KEY
        )
        boards = [
            await board.read_all(self.redis)
            for board in (cameras_state.board, recorder_state.board, vision_state.board)
        ]
        return _Live(*boards, *(_json(raw) for raw in (storage, services, engine, home)))

    async def _sample(self, now: datetime) -> None:
        """Os números do servidor mudam o tempo todo. Uma amostra por minuto basta para um gráfico."""
        if now - self._sampled_at < _SAMPLE:
            return
        metrics = _json(await self.redis.get(METRICS_KEY))
        if metrics is None:
            self._metrics = dict.fromkeys(self._metrics)
            return  # pergunta de novo na próxima vez
        gpus = [gpu["percent"] for gpu in metrics["gpus"] if gpu["percent"] is not None]
        self._metrics = {
            "cpu": round(metrics["cpu"]["percent"]), "memory": round(metrics["memory"]["percent"]),
            "gpu": round(max(gpus)) if gpus else None,
        }  # fmt: skip
        self._sampled_at = now

    def _camera(self, camera: Camera, live: _Live, now: datetime) -> CameraNow:
        key = str(camera.id)
        status = live.cameras.get(key, cameras_state.UNKNOWN)["status"] if camera.enabled else "disabled"
        recording = live.recorder.get(key, recorder_state.UNKNOWN)["state"] if camera.enabled else "off"
        vision = live.vision.get(key, vision_state.UNKNOWN)
        people = vision["counts"].get("person", 0) if vision["state"] in ("active", "late") else None
        return CameraNow(
            id=camera.id, name=camera.name, place=camera.environment.name if camera.environment else None,
            maker=camera.manufacturer, model=camera.model, simulation=camera.is_simulation,
            status=status if status in ("online", "offline", "disabled") else "unknown",
            recording=_RECORDING.get(recording), people=self._people.steady(camera.id, people, now),
        )  # fmt: skip


class _Counts:
    """Quantas pessoas há em cada câmera. Sobe na hora, e só desce quando a queda dura.

    Quem passa atrás de uma árvore some por um instante, e uma automação de luz não pode piscar por isso.
    """

    DROP = timedelta(seconds=3)

    def __init__(self) -> None:
        self._told: dict[UUID, int] = {}
        self._lower: dict[UUID, datetime] = {}

    def steady(self, camera_id: UUID, count: int | None, now: datetime) -> int | None:
        told = self._told.get(camera_id)
        if count is None:
            self._told.pop(camera_id, None)
        elif told is None or count >= told:
            self._told[camera_id] = count
        elif now - self._lower.setdefault(camera_id, now) < self.DROP:
            return told
        else:
            self._told[camera_id] = count
        self._lower.pop(camera_id, None)
        return count

    def keep_only(self, cameras: set[UUID]) -> None:
        for known in (self._told, self._lower):
            for camera_id in known.keys() - cameras:
                del known[camera_id]

    def next_in(self, now: datetime) -> float | None:
        ends = [(since + self.DROP - now).total_seconds() for since in self._lower.values()]
        return max(0.0, min(ends)) if ends else None


def _json(raw: str | bytes | None) -> Any:
    return json.loads(raw) if raw else None


def _risk(saved: _Saved) -> tuple[int, dict[str, Any]]:
    """A nota do momento, como no painel: a maior entre os incidentes abertos que ninguém descartou."""
    worst = next((incident for incident in saved.opened if incident.review not in DISMISSED), None)
    score = worst.score if worst else 0
    level = level_of(score)
    about: dict[str, Any] = {"level": level, "level_name": LABELS[level]}
    if worst:
        about |= {
            "title": worst.title, "incident": str(worst.id),
            "url": link_to(saved.panel_url, worst.id) or None,
            "reasons": [f"{explain(line)} ({line['points']:+d})" for line in worst.reasons],
        }  # fmt: skip
    return score, about


def _storage(found: dict[str, Any] | None) -> dict[str, Any] | None:
    if found is None:
        return None
    days = found.get("fits_days")
    return {
        "percent": round(found["percent"]), "free_gb": round(found["free"] / _GIGABYTE),
        "total_gb": round(found["total"] / _GIGABYTE), "days": round(days) if days is not None else None,
        "situation": found["code"] or "ok",
    }  # fmt: skip


def _problems(live: _Live, cameras: Iterable[CameraNow], now: datetime) -> Iterable[str]:
    def lasting(since: str | None, limit: timedelta = _STEADY) -> bool:
        return since is not None and now - datetime.fromisoformat(since) >= limit

    if live.services is None:
        yield "Monitor do sistema fora do ar"
    down = (item for item in live.services or () if item["status"] != "online" and lasting(item["since"]))
    stopped = {item["name"]: f"{item['label']} fora do ar" for item in down}
    yield from stopped.values()
    code = live.storage["code"] if live.storage else None
    if code in _DISK:
        yield _DISK[code]
    engine = live.engine
    if engine and engine["enabled"] and engine["problem"]:
        yield "A análise de imagens parou"
    # Sem imagem não há o que gravar, e isso tem um item próprio.
    unrecorded = [
        camera.name for camera in cameras
        if camera.status == "online" and (row := live.recorder.get(str(camera.id)))
        and row["state"] == "waiting" and lasting(row["since"])
    ]  # fmt: skip
    if unrecorded and "recorder" not in stopped and code != "stopped":
        many = len(unrecorded) > 1
        yield f"{listed(unrecorded)} não {'estão sendo gravadas' if many else 'está sendo gravada'}"
    if live.home and live.home["state"] == "error" and lasting(live.home["since"], _SENSORS_STEADY):
        yield "Os sensores do Home Assistant não estão chegando"
