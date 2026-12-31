"""Dependências compartilhadas pelas rotas."""

import hmac
import ipaddress
from collections.abc import AsyncIterator, Callable, Coroutine
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import HTTPConnection

from backend.api.errors import ApiError
from backend.auth import service
from backend.auth.permissions import Permission, permissions_for
from backend.core.bus import EventBus
from backend.core.config import Settings
from backend.database.models import User, UserSession

SESSION_COOKIE = "sg_session"
CSRF_HEADER = "x-csrf-token"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# Com a senha provisória, só é possível trocar a senha ou sair.
_ALLOWED_WITH_TEMPORARY_PASSWORD = {"/api/v1/auth/me", "/api/v1/auth/logout", "/api/v1/auth/password"}


def app_settings(conn: HTTPConnection) -> Settings:
    return conn.app.state.settings


def event_bus(conn: HTTPConnection) -> EventBus:
    return conn.app.state.bus


async def db_session(conn: HTTPConnection) -> AsyncIterator[AsyncSession]:
    async with conn.app.state.db.session() as session:
        yield session


# scope="function": o commit acontece antes da resposta. Se ele falhar, a pessoa recebe o erro.
DbSession = Annotated[AsyncSession, Depends(db_session, scope="function")]
AppSettings = Annotated[Settings, Depends(app_settings)]
Bus = Annotated[EventBus, Depends(event_bus)]


def client_ip(conn: HTTPConnection) -> str:
    """IP de quem fez a chamada. O cabeçalho do proxy só vale quando a conexão vem de uma rede confiável."""
    peer = conn.client.host if conn.client else "127.0.0.1"
    try:
        address = ipaddress.ip_address(peer)
    except ValueError:
        return "127.0.0.1"
    forwarded = conn.headers.get("x-real-ip")
    if forwarded:
        networks = [ipaddress.ip_network(n) for n in app_settings(conn).trusted_proxies]
        if any(address.version == n.version and address in n for n in networks):
            try:
                return str(ipaddress.ip_address(forwarded.strip()))
            except ValueError:
                return str(address)
    return str(address)


ClientIp = Annotated[str, Depends(client_ip)]


@dataclass(slots=True)
class Principal:
    user: User
    session: UserSession
    csrf: str
    permissions: frozenset[Permission]

    def can(self, permission: Permission) -> bool:
        return permission in self.permissions


async def resolve_principal(conn: HTTPConnection, session: AsyncSession) -> Principal | None:
    token = conn.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    record = await service.resolve_session(session, token)
    if record is None:
        return None
    return Principal(record.user, record, service.csrf_token(token), permissions_for(record.user.role))


async def current_principal(request: Request, session: DbSession) -> Principal:
    principal = await resolve_principal(request, session)
    if principal is None:
        raise ApiError(401, "unauthenticated", "Entre na sua conta para continuar.")
    if request.method not in SAFE_METHODS and not hmac.compare_digest(
        request.headers.get(CSRF_HEADER, "").encode(), principal.csrf.encode()
    ):
        raise ApiError(403, "csrf", "A sessão desta página expirou. Recarregue e tente de novo.")
    if principal.user.must_change_password and request.url.path not in _ALLOWED_WITH_TEMPORARY_PASSWORD:
        raise ApiError(403, "password_change_required", "Troque a senha provisória antes de continuar.")
    return principal


CurrentPrincipal = Annotated[Principal, Depends(current_principal)]


def require(permission: Permission) -> Callable[..., Coroutine[Any, Any, Principal]]:
    async def check(principal: CurrentPrincipal) -> Principal:
        if not principal.can(permission):
            raise ApiError(403, "forbidden", "Seu perfil não tem permissão para isso.")
        return principal

    return check
