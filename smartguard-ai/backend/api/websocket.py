"""Avisos em tempo real para o painel."""

import asyncio
import json
import logging
from contextlib import suppress
from urllib.parse import urlsplit

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.requests import HTTPConnection

from backend.api.deps import Principal, resolve_principal
from backend.auth.permissions import Permission
from backend.core.bus import METRICS_KEY, SERVICES_KEY, EventBus, dumps
from backend.core.clock import utcnow

logger = logging.getLogger(__name__)
router = APIRouter()

# Prefixo do aviso e permissão necessária. O que não estiver aqui não é enviado a ninguém.
_RULES = {
    "system.": Permission.SYSTEM_VIEW,
    "settings.": Permission.SYSTEM_VIEW,
    "camera.": Permission.LIVE_VIEW,
    "recording.": Permission.RECORDINGS_VIEW,
    "incident.": Permission.INCIDENTS_VIEW,
    "track.": Permission.LIVE_VIEW,
    "notification.": Permission.ALERTS_MANAGE,
}
_QUEUE_SIZE = 200
_RECHECK_SECONDS = 60

CLOSE_UNAUTHENTICATED = 4401
CLOSE_BAD_ORIGIN = 4403


class Client:
    def __init__(self, principal: Principal) -> None:
        self.principal = principal
        self.queue: asyncio.Queue[str] = asyncio.Queue(_QUEUE_SIZE)

    def offer(self, message: str) -> None:
        """Entrega sem esperar. Um navegador lento perde avisos antigos e recebe ordem de recarregar os dados."""
        try:
            self.queue.put_nowait(message)
        except asyncio.QueueFull:
            while not self.queue.empty():
                self.queue.get_nowait()
            self.queue.put_nowait(dumps({"type": "resync", "ts": utcnow(), "data": {}}))


class Hub:
    def __init__(self, bus: EventBus) -> None:
        self.bus = bus
        self.clients: set[Client] = set()

    async def run(self) -> None:
        async for message in self.bus.listen():
            self.dispatch(message)

    def dispatch(self, message: str) -> None:
        try:
            event_type = str(json.loads(message)["type"])
        except (ValueError, KeyError, TypeError):
            logger.warning("Aviso interno em formato inválido foi ignorado")
            return
        permission = next((p for prefix, p in _RULES.items() if event_type.startswith(prefix)), None)
        if permission is None:
            return
        for client in self.clients:
            if client.principal.can(permission):
                client.offer(message)


def origin_allowed(conn: HTTPConnection) -> bool:
    """Impede que outro site aberto no mesmo navegador use a sessão da pessoa."""
    origin = conn.headers.get("origin")
    if origin is None:
        return True  # programas, e não navegadores: continuam precisando do cookie
    if origin in conn.app.state.settings.allowed_origins:
        return True
    return urlsplit(origin).netloc == conn.headers.get("host")


async def _principal(websocket: WebSocket) -> Principal | None:
    async with websocket.app.state.db.session() as session:
        return await resolve_principal(websocket, session)


@router.websocket("/api/v1/ws")
async def events(websocket: WebSocket) -> None:
    await websocket.accept()
    if not origin_allowed(websocket):
        await websocket.close(CLOSE_BAD_ORIGIN)
        return
    principal = await _principal(websocket)
    if principal is None or principal.user.must_change_password:
        await websocket.close(CLOSE_UNAUTHENTICATED)
        return

    hub: Hub = websocket.app.state.hub
    client = Client(principal)
    hub.clients.add(client)
    if principal.can(Permission.SYSTEM_VIEW):
        for key, event_type in ((METRICS_KEY, "system.metrics"), (SERVICES_KEY, "system.services")):
            if raw := await hub.bus.redis.get(key):
                data = json.loads(raw)
                client.offer(
                    dumps(
                        {
                            "type": event_type,
                            "ts": utcnow(),
                            "data": data if isinstance(data, dict) else {"items": data},
                        }
                    )
                )

    async def send() -> None:
        while True:
            await websocket.send_text(await client.queue.get())

    async def receive() -> None:
        while True:
            await websocket.receive_text()

    async def recheck() -> None:
        """Sessão encerrada ou permissão alterada: o canal acompanha."""
        while True:
            await asyncio.sleep(_RECHECK_SECONDS)
            current = await _principal(websocket)
            if current is None:
                await websocket.close(CLOSE_UNAUTHENTICATED)
                return
            client.principal = current

    tasks = [asyncio.create_task(job()) for job in (send, receive, recheck)]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        hub.clients.discard(client)
        for task in tasks:
            task.cancel()
        for result in await asyncio.gather(*tasks, return_exceptions=True):
            if isinstance(result, Exception) and not isinstance(result, WebSocketDisconnect | RuntimeError):
                logger.warning("Canal em tempo real encerrado com erro: %s", result)
        with suppress(RuntimeError, WebSocketDisconnect):
            await websocket.close()
