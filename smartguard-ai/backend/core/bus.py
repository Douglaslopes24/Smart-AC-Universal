"""Barramento em tempo real sobre Redis.

``publish`` avisa quem estiver ouvindo agora (o painel, por exemplo). ``append`` grava em um stream com
tamanho limitado, para consumidores que precisam ler depois. Nada essencial vive somente aqui.
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from contextlib import suppress
from datetime import datetime
from typing import Any
from uuid import UUID

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import ExponentialBackoff
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import RedisError
from redis.exceptions import TimeoutError as RedisTimeoutError

from backend.core.clock import utcnow

logger = logging.getLogger(__name__)

EVENTS_CHANNEL = "sg:events"
LOG_STREAM = "sg:logs"
METRICS_KEY = "sg:metrics:last"
METRICS_HISTORY = "sg:metrics:history"
SERVICES_KEY = "sg:services"


def _default(value: object) -> object:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    raise TypeError(f"Tipo não serializável: {type(value).__name__}")


def dumps(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, default=_default, separators=(",", ":"))


def create_redis(url: str) -> Redis:
    return Redis.from_url(
        url,
        decode_responses=True,
        socket_connect_timeout=5,
        socket_timeout=10,
        health_check_interval=15,
        retry=Retry(ExponentialBackoff(cap=1.0, base=0.05), retries=3),
        retry_on_error=[RedisConnectionError, RedisTimeoutError],
    )


class EventBus:
    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    async def publish(self, event_type: str, data: dict[str, Any] | None = None) -> None:
        """Avisa os painéis conectados. Uma falha aqui nunca interrompe quem publicou."""
        message = dumps({"type": event_type, "ts": utcnow(), "data": data or {}})
        try:
            await self.redis.publish(EVENTS_CHANNEL, message)
        except (RedisError, OSError) as exc:
            logger.debug("Aviso não publicado: %s", exc)

    async def append(self, stream: str, data: dict[str, Any], maxlen: int = 10_000) -> str:
        return await self.redis.xadd(stream, {"d": dumps(data)}, maxlen=maxlen, approximate=True)

    async def listen(self) -> AsyncIterator[str]:
        """Entrega os avisos como texto JSON e reconecta sozinho quando o Redis cai."""
        delay = 0.5
        while True:
            pubsub = self.redis.pubsub(ignore_subscribe_messages=True)
            try:
                await pubsub.subscribe(EVENTS_CHANNEL)
                delay = 0.5
                while True:
                    message = await pubsub.get_message(timeout=5)
                    if message is not None:
                        yield message["data"]
            except (RedisError, OSError) as exc:
                logger.warning("Conexão com o Redis perdida, tentando de novo: %s", exc)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 10)
            finally:
                with suppress(Exception):
                    await pubsub.aclose()
