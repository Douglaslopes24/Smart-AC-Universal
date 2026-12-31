"""Situação das câmeras no Redis: escrita pelo serviço ``cameras`` e lida por todos os outros."""

import json
from datetime import datetime
from typing import Any
from uuid import UUID

from redis.asyncio import Redis

from backend.core.bus import dumps
from backend.core.clock import utcnow

STATUS_KEY = "sg:cameras"
# Sem renovação por este tempo, a situação deixa de ser conhecida.
_FRESH_SECONDS = 60

UNKNOWN = {"status": "unknown", "since": None, "code": None, "reason": None, "kbps": None}


async def write(redis: Redis, camera_id: UUID, value: dict[str, Any]) -> None:
    await redis.hset(STATUS_KEY, str(camera_id), dumps({**value, "checked_at": utcnow()}))


async def forget(redis: Redis, *camera_ids: UUID | str) -> None:
    if camera_ids:
        await redis.hdel(STATUS_KEY, *[str(c) for c in camera_ids])


async def read_all(redis: Redis) -> dict[str, dict[str, Any]]:
    now, result = utcnow(), {}
    for camera_id, raw in (await redis.hgetall(STATUS_KEY)).items():
        value = json.loads(raw)
        checked = datetime.fromisoformat(value.pop("checked_at"))
        result[camera_id] = value if (now - checked).total_seconds() < _FRESH_SECONDS else dict(UNKNOWN)
    return result
