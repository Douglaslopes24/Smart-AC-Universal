"""Aplicação FastAPI."""

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response

from backend import __version__
from backend.api import websocket
from backend.api.deps import client_ip
from backend.api.errors import install_error_handlers
from backend.api.routers import (
    analysis,
    auth,
    behavior,
    cameras,
    channels,
    clips,
    devices,
    environments,
    health,
    incidents,
    live,
    mqtt,
    notifications,
    recordings,
    sensors,
    setup,
    system,
    tracks,
    users,
    zones,
)
from backend.auth import setup as first_run
from backend.core.bus import EventBus, create_redis
from backend.core.config import Settings, get_settings
from backend.core.ids import uuid7
from backend.core.logging import setup_logging
from backend.database.session import Database
from backend.system.heartbeat import Heartbeat

logger = logging.getLogger("backend.api")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = settings
        app.state.db = Database(settings)
        app.state.redis = create_redis(settings.redis_url)
        app.state.bus = EventBus(app.state.redis)
        app.state.hub = websocket.Hub(app.state.bus)
        app.state.snapshots = cameras.SnapshotCache()
        heartbeat = Heartbeat("api", app.state.redis, watchdog=settings.environment == "production")
        tasks = [
            asyncio.create_task(job)
            for job in (app.state.hub.run(), app.state.hub.follow_tracks(), heartbeat.run())
        ]
        async with app.state.db.session() as session:
            await first_run.prepare(session, app.state.redis, settings)
        logger.info("API pronta, versão %s", __version__)
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await heartbeat.goodbye()
            await app.state.redis.aclose()
            await app.state.db.close()

    docs = settings.environment != "production"
    app = FastAPI(
        title="SmartGuard AI",
        version=__version__,
        lifespan=lifespan,
        openapi_url="/api/openapi.json" if docs else None,
        docs_url="/api/docs" if docs else None,
        redoc_url=None,
    )
    install_error_handlers(app)

    @app.middleware("http")
    async def envelope(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        request_id, started = uuid7().hex, time.perf_counter()
        response = await call_next(request)
        elapsed = round((time.perf_counter() - started) * 1000, 1)
        response.headers["X-Request-ID"] = request_id
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'none'; frame-ancestors 'none'" if not docs else "frame-ancestors 'none'",
        )
        if not request.url.path.startswith("/api/health"):
            logger.log(
                logging.WARNING if response.status_code >= 500 else logging.INFO,
                "%s %s %s", request.method, request.url.path, response.status_code,
                extra={"request_id": request_id, "ms": elapsed, "ip": client_ip(request)},
            )  # fmt: skip
        return response

    for module in (
        health, setup, auth, users, system, environments, devices, cameras, zones, live, recordings, clips, tracks,
        behavior, sensors, incidents, channels, notifications, analysis, mqtt,
    ):  # fmt: skip
        app.include_router(module.router)
    app.include_router(websocket.router)
    return app


def main() -> None:
    import uvicorn

    settings = get_settings()
    setup_logging("api", settings.log_level, settings.log_format)
    uvicorn.run(
        create_app(settings), host="0.0.0.0", port=8000, log_config=None, access_log=False,  # noqa: S104
        server_header=False, proxy_headers=False, timeout_graceful_shutdown=10,
        ws_max_size=64 * 1024, ws_ping_interval=20, ws_ping_timeout=20,
    )  # fmt: skip


if __name__ == "__main__":
    main()
