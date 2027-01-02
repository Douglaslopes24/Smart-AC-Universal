"""Situação de vários itens no Redis: um serviço escreve e os outros leem."""

import json
from datetime import datetime
from typing import Any
from uuid import UUID

from redis.asyncio import Redis

from backend.core.bus import dumps
from backend.core.clock import utcnow

# Sem renovação por este tempo, a situação deixa de ser conhecida.
FRESH_SECONDS = 60


class StatusBoard:
    def __init__(self, key: str, unknown: dict[str, Any]) -> None:
        self.key = key
        self.unknown = unknown

    async def write(self, redis: Redis, items: dict[UUID, dict[str, Any]]) -> None:
        if items:
            now = utcnow()
            await redis.hset(
                self.key, mapping={str(i): dumps({**value, "checked_at": now}) for i, value in items.items()}
            )

    async def forget(self, redis: Redis, *ids: UUID | str) -> None:
        if ids:
            await redis.hdel(self.key, *[str(i) for i in ids])

    async def keep_only(self, redis: Redis, ids: set[UUID]) -> None:
        known = {str(i) for i in ids}
        await self.forget(redis, *[i for i in await redis.hkeys(self.key) if i not in known])

    async def read_all(self, redis: Redis) -> dict[str, dict[str, Any]]:
        now, result = utcnow(), {}
        for item_id, raw in (await redis.hgetall(self.key)).items():
            value = json.loads(raw)
            checked = datetime.fromisoformat(value.pop("checked_at"))
            result[item_id] = value if (now - checked).total_seconds() < FRESH_SECONDS else dict(self.unknown)
        return result
