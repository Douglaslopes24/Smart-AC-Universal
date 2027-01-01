"""Serviço ``monitor``: mede o servidor, vigia os outros serviços e guarda os avisos no banco."""

import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Any

import httpx
from redis.exceptions import ResponseError
from sqlalchemy import delete, insert, text

from backend.auth.service import purge_expired_sessions
from backend.core.bus import LOG_STREAM, METRICS_HISTORY, METRICS_KEY, SERVICES_KEY, dumps
from backend.core.clock import utcnow
from backend.core.config import Settings
from backend.database.models import AuditLog, SystemLog
from backend.system.heartbeat import read_heartbeats
from backend.system.metrics import MetricsCollector
from backend.workers.base import Worker

logger = logging.getLogger(__name__)

LABELS = {
    "api": "Servidor do painel",
    "monitor": "Monitor do sistema",
    "postgres": "Banco de dados",
    "redis": "Mensagens internas",
    "go2rtc": "Central de vídeo",
    "cameras": "Vigia das câmeras",
    "recorder": "Gravador",
    "vision": "Análise de imagens",
    "engine": "Análise de comportamento",
    "integrations": "Integrações",
    "notifier": "Alertas no celular",
    "discovery": "Busca na rede",
    "mqtt": "MQTT",
}
_METRICS_SECONDS = 3
_HISTORY_SECONDS = 15
_HISTORY_POINTS = 24 * 3600 // _HISTORY_SECONDS
_LOG_GROUP = "monitor"
_LOG_RETENTION = timedelta(days=30)
_AUDIT_RETENTION = timedelta(days=365)


class MonitorWorker(Worker):
    name = "monitor"

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.collector = MetricsCollector(settings.data_dir)
        self.http = httpx.AsyncClient(timeout=3)
        self._since: dict[str, tuple[str, datetime]] = {}
        self._last_services: list[dict[str, Any]] = []
        self._last_history = 0.0

    async def run(self) -> None:
        async with asyncio.TaskGroup() as group:
            group.create_task(self.every(_METRICS_SECONDS, self.publish_metrics))
            group.create_task(self.every(10, self.check_services))
            group.create_task(self.persist_logs())
            group.create_task(self.every(3600, self.cleanup_old_data, jitter=60))

    async def cleanup(self) -> None:
        await self.http.aclose()

    async def publish_metrics(self) -> None:
        metrics = {**await self.collector.collect(), "ts": utcnow()}
        payload = dumps(metrics)
        await self.redis.set(METRICS_KEY, payload, ex=30)
        await self.bus.publish("system.metrics", metrics)
        now = asyncio.get_running_loop().time()
        if now - self._last_history >= _HISTORY_SECONDS:
            self._last_history = now
            point = {
                "ts": metrics["ts"],
                "cpu": metrics["cpu"]["percent"],
                "memory": metrics["memory"]["percent"],
                "disk": metrics["disk"]["percent"] if metrics["disk"] else None,
                "gpu": metrics["gpus"][0]["percent"] if metrics["gpus"] else None,
            }
            await self.bus.append(METRICS_HISTORY, point, maxlen=_HISTORY_POINTS)

    async def check_services(self) -> None:
        postgres, go2rtc, mqtt, discovery = await asyncio.gather(
            self._postgres(), self._go2rtc(), self._mqtt(), self._discovery()
        )
        found: dict[str, tuple[bool, str | None]] = {
            "postgres": postgres,
            "redis": (True, None),
            "go2rtc": go2rtc,
            "mqtt": mqtt,
            "discovery": discovery,
        }
        for name, beat in (await read_heartbeats(self.redis)).items():
            found[name] = (beat is not None, str(beat["version"]) if beat else None)

        now, services = utcnow(), []
        for name, (online, version) in found.items():
            status = "online" if online else "offline"
            previous, since = self._since.get(name, (None, now))
            if previous != status:
                since = now
                self._since[name] = (status, now)
                if previous is not None:
                    log = logger.info if online else logger.error
                    log("%s está %s", LABELS.get(name, name), "funcionando" if online else "fora do ar")
            services.append(
                {
                    "name": name,
                    "label": LABELS.get(name, name),
                    "status": status,
                    "since": since,
                    "version": version,
                }
            )
        services.sort(key=lambda s: (s["status"] == "online", s["label"]))
        await self.redis.set(SERVICES_KEY, dumps(services), ex=60)
        if services != self._last_services:
            self._last_services = services
            await self.bus.publish("system.services", {"items": services})

    async def _postgres(self) -> tuple[bool, str | None]:
        try:
            async with asyncio.timeout(4), self.db.engine.connect() as connection:
                version = await connection.scalar(text("SHOW server_version"))
            return True, str(version).split(" ")[0]
        except Exception:
            return False, None

    async def _go2rtc(self) -> tuple[bool, str | None]:
        try:
            response = await self.http.get(f"{self.settings.go2rtc_api_url}/api")
            response.raise_for_status()
            return True, response.json().get("version")
        except (httpx.HTTPError, ValueError):
            return False, None

    async def _discovery(self) -> tuple[bool, str | None]:
        # Fica na rede do host, sem acesso ao Redis: responde só pelo arquivo de socket.
        transport = httpx.AsyncHTTPTransport(uds=str(self.settings.discovery_socket))
        try:
            async with httpx.AsyncClient(transport=transport, timeout=3) as client:
                return True, (await client.get("http://discovery/health")).json().get("version")
        except (httpx.HTTPError, ValueError):
            return False, None

    async def _mqtt(self) -> tuple[bool, str | None]:
        try:
            async with asyncio.timeout(3):
                _, writer = await asyncio.open_connection(self.settings.mqtt_host, self.settings.mqtt_port)
            writer.close()
            return True, None
        except (OSError, TimeoutError):
            return False, None

    async def persist_logs(self) -> None:
        """Copia os avisos do Redis para o banco. A confirmação só ocorre depois do commit."""
        try:
            await self.redis.xgroup_create(LOG_STREAM, _LOG_GROUP, id="0", mkstream=True)
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise
        cursor = "0"  # primeiro o que ficou pendente de uma execução anterior
        while True:
            try:
                batches = await self.redis.xreadgroup(
                    _LOG_GROUP, "monitor", {LOG_STREAM: cursor}, count=100, block=5000
                )
                entries = batches[0][1] if batches else []
                if not entries:
                    cursor = ">"
                    continue
                rows = [row for _, fields in entries if (row := _log_row(fields))]
                if rows:
                    async with self.db.session() as session:
                        await session.execute(insert(SystemLog), rows)
                await self.redis.xack(LOG_STREAM, _LOG_GROUP, *[entry_id for entry_id, _ in entries])
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if "NOGROUP" in str(exc):  # o Redis foi apagado
                    await self.redis.xgroup_create(LOG_STREAM, _LOG_GROUP, id="0", mkstream=True)
                    continue
                # Sem encaminhar este aviso, para não criar um ciclo de logs sobre logs.
                logger.warning("Avisos ainda não salvos no banco: %s", exc, extra={"_no_forward": True})
                cursor = "0"
                await asyncio.sleep(5)

    async def cleanup_old_data(self) -> None:
        now = utcnow()
        async with self.db.session() as session:
            await purge_expired_sessions(session, now)
            await session.execute(delete(SystemLog).where(SystemLog.at < now - _LOG_RETENTION))
            await session.execute(delete(AuditLog).where(AuditLog.at < now - _AUDIT_RETENTION))


def _log_row(fields: dict[str, str]) -> dict[str, Any] | None:
    try:
        entry = json.loads(fields["d"])
        return {
            "at": datetime.fromisoformat(entry["ts"]),
            "level": str(entry["level"])[:10],
            "service": str(entry["service"])[:32],
            "logger": str(entry["logger"])[:120],
            "message": str(entry["message"])[:4000].replace("\x00", ""),
            "context": entry.get("context", {}),
            "exception": (entry.get("exception") or "")[:8000].replace("\x00", "") or None,
        }
    except (KeyError, ValueError, TypeError):
        return None
