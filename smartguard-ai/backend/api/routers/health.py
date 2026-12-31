"""Verificações usadas pelo Docker e pelo proxy. Não revelam detalhes do sistema."""

import asyncio

from fastapi import APIRouter, Request, Response
from sqlalchemy import text

router = APIRouter(prefix="/api/health", tags=["saúde"])


@router.get("/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
async def ready(request: Request, response: Response) -> dict[str, object]:
    async def database() -> bool:
        async with request.app.state.db.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        return True

    async def redis() -> bool:
        return bool(await request.app.state.redis.ping())

    async def check(probe: object) -> bool:
        try:
            async with asyncio.timeout(3):
                return await probe()  # type: ignore[operator]
        except Exception:
            return False

    ok_db, ok_redis = await asyncio.gather(check(database), check(redis))
    if not (ok_db and ok_redis):
        response.status_code = 503
    return {"status": "ok" if ok_db and ok_redis else "degraded", "database": ok_db, "redis": ok_redis}
