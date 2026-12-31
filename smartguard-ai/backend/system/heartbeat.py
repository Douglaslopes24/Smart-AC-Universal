"""Sinal de vida dos processos, encaminhamento de avisos e proteção contra travamento."""

import asyncio
import json
import logging
import os
import platform
import threading
import time
from collections import deque

from redis.asyncio import Redis
from redis.exceptions import RedisError

from backend import __version__
from backend.core.bus import LOG_STREAM, dumps
from backend.core.clock import utcnow
from backend.core.logging import ForwardHandler

logger = logging.getLogger(__name__)

HEARTBEAT_PREFIX = "sg:heartbeat:"
HEARTBEAT_TTL = 30
KNOWN_SERVICES = "sg:services:known"
_INTERVAL = 5
_STALL_SECONDS = 60


class Heartbeat:
    """Mantém a chave de vida do serviço no Redis e envia os avisos acumulados.

    Uma thread observa o laço principal. Se ele parar por mais de um minuto, o processo é encerrado para que o
    Docker suba outro no lugar: um serviço travado é pior do que um serviço reiniciado.
    """

    def __init__(self, service: str, redis: Redis, *, watchdog: bool = True) -> None:
        self.service = service
        self.redis = redis
        self.detail: dict[str, object] = {}
        self._started = utcnow()
        self._logs: deque[dict[str, object]] = deque(maxlen=500)
        self._handler = ForwardHandler(service, self._logs.append)
        self._watchdog = watchdog
        self._last_beat = time.monotonic()
        self._stop = threading.Event()

    async def run(self) -> None:
        logging.getLogger().addHandler(self._handler)
        if self._watchdog:
            threading.Thread(target=self._watch, name="watchdog", daemon=True).start()
        try:
            while True:
                self._last_beat = time.monotonic()
                try:
                    await self._beat()
                    await self._flush_logs()
                except (RedisError, OSError) as exc:
                    logger.debug("Sinal de vida não enviado: %s", exc)
                await asyncio.sleep(_INTERVAL)
        finally:
            self._stop.set()
            logging.getLogger().removeHandler(self._handler)

    async def _beat(self) -> None:
        payload = dumps(
            {
                "service": self.service, "version": __version__, "pid": os.getpid(), "host": platform.node(),
                "started_at": self._started, "ts": utcnow(), "detail": self.detail,
            }
        )  # fmt: skip
        async with self.redis.pipeline(transaction=False) as pipe:
            pipe.set(HEARTBEAT_PREFIX + self.service, payload, ex=HEARTBEAT_TTL)
            pipe.hset(KNOWN_SERVICES, self.service, utcnow().isoformat())
            await pipe.execute()

    async def _flush_logs(self) -> None:
        while self._logs:
            entry = self._logs[0]
            await self.redis.xadd(LOG_STREAM, {"d": dumps(entry)}, maxlen=5000, approximate=True)
            self._logs.popleft()

    async def goodbye(self) -> None:
        """Encerramento normal: some da lista imediatamente, sem esperar a chave vencer."""
        try:
            await self._flush_logs()
            await self.redis.delete(HEARTBEAT_PREFIX + self.service)
        except (RedisError, OSError):
            pass

    def _watch(self) -> None:
        while not self._stop.wait(5):
            stalled = time.monotonic() - self._last_beat
            if stalled > _STALL_SECONDS:
                logger.critical("Processo travado há %d s. Encerrando para reinício automático.", int(stalled))
                os._exit(70)


async def is_alive(redis: Redis, service: str) -> bool:
    return bool(await redis.exists(HEARTBEAT_PREFIX + service))


async def read_heartbeats(redis: Redis) -> dict[str, dict[str, object] | None]:
    """Todos os serviços já vistos. ``None`` indica que o serviço está parado."""
    names = sorted(await redis.hkeys(KNOWN_SERVICES))
    if not names:
        return {}
    values = await redis.mget([HEARTBEAT_PREFIX + name for name in names])
    return {name: json.loads(value) if value else None for name, value in zip(names, values, strict=True)}
