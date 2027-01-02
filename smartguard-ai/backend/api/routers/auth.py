"""Entrada, saída e dados da própria conta."""

from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import Field
from sqlalchemy import select

from backend.api.deps import (
    SESSION_COOKIE,
    AppSettings,
    Bus,
    ClientIp,
    CurrentPrincipal,
    DbSession,
    Principal,
)
from backend.api.errors import ApiError, not_found
from backend.api.schemas import Input, MeOut, Password, SessionOut, UserOut
from backend.auth import audit, passwords, service
from backend.auth.permissions import permissions_for
from backend.auth.throttle import LoginThrottle
from backend.core.clock import utcnow
from backend.core.config import Settings
from backend.database.models import UserSession
from backend.system import settings as system_settings

router = APIRouter(prefix="/api/v1/auth", tags=["conta"])


class LoginIn(Input):
    username: str = Field(min_length=1, max_length=64)
    password: Password
    remember: bool = False


class PasswordIn(Input):
    current_password: Password
    new_password: Password


def set_session_cookie(response: Response, settings: Settings, token: str, *, remember: bool) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_max_days * 86400 if remember else None,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
    )


def me_payload(principal: Principal, general: system_settings.GeneralSettings) -> MeOut:
    return MeOut(
        user=UserOut.model_validate(principal.user),
        permissions=sorted(principal.permissions),
        csrf=principal.csrf,
        site_name=general.site_name,
        timezone=general.timezone,
    )


@router.post("/login")
async def login(
    body: LoginIn,
    request: Request,
    response: Response,
    session: DbSession,
    settings: AppSettings,
    bus: Bus,
    ip: ClientIp,
) -> MeOut:
    username = body.username.strip().lower()
    throttle = LoginThrottle(bus.redis)
    if wait := await throttle.retry_after(username, ip):
        raise ApiError(
            429, "throttled", f"Muitas tentativas. Aguarde {wait} segundos.", headers={"Retry-After": str(wait)}
        )
    user = await service.authenticate(session, username, body.password)
    if user is None:
        await throttle.failure(username, ip)
        audit.record(session, "login.failed", username=username[:64], ip=ip)
        await session.commit()
        raise ApiError(401, "wrong_credentials", "Usuário ou senha incorretos.")
    await throttle.success(username, ip)
    token, record = await service.open_session(
        session, settings, user, ip=ip, user_agent=request.headers.get("user-agent"), remember=body.remember
    )
    audit.record(session, "login.success", user=user, ip=ip)
    set_session_cookie(response, settings, token, remember=body.remember)
    general = await system_settings.load_general(session)
    return me_payload(Principal(user, record, service.csrf_token(token), permissions_for(user.role)), general)


@router.post("/logout", status_code=204)
async def logout(principal: CurrentPrincipal, response: Response, session: DbSession, ip: ClientIp) -> None:
    await service.close_session(session, principal.session.id)
    audit.record(session, "logout", user=principal.user, ip=ip)
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.get("/me")
async def me(principal: CurrentPrincipal, session: DbSession) -> MeOut:
    return me_payload(principal, await system_settings.load_general(session))


@router.post("/password", status_code=204)
async def change_password(
    body: PasswordIn, principal: CurrentPrincipal, session: DbSession, bus: Bus, ip: ClientIp
) -> None:
    throttle = LoginThrottle(bus.redis)
    username = principal.user.username
    if wait := await throttle.retry_after(username, ip):
        raise ApiError(429, "throttled", f"Muitas tentativas. Aguarde {wait} segundos.")
    if not await passwords.verify_password(body.current_password, principal.user.password_hash):
        await throttle.failure(username, ip)
        raise ApiError(
            422, "invalid", "Senha atual incorreta.", fields={"current_password": "Senha atual incorreta."}
        )
    if body.new_password == body.current_password:
        raise ApiError(
            422,
            "invalid",
            "Escolha uma senha diferente.",
            fields={"new_password": "Escolha uma senha diferente da atual."},
        )
    try:
        await service.set_password(session, principal.user, body.new_password)
    except passwords.WeakPasswordError as exc:
        raise ApiError(422, "invalid", str(exc), fields={"new_password": str(exc)}) from exc
    await service.close_all_sessions(session, principal.user.id, keep=principal.session.id)
    audit.record(session, "password.changed", user=principal.user, ip=ip)


@router.get("/sessions")
async def sessions(principal: CurrentPrincipal, session: DbSession) -> list[SessionOut]:
    rows = await session.scalars(
        select(UserSession)
        .where(UserSession.user_id == principal.user.id, UserSession.expires_at > utcnow())
        .order_by(UserSession.last_seen_at.desc())
    )
    result = []
    for row in rows:
        item = SessionOut(
            id=row.id, created_at=row.created_at, last_seen_at=row.last_seen_at, expires_at=row.expires_at,
            ip=str(row.ip) if row.ip else None, user_agent=row.user_agent, current=row.id == principal.session.id,
        )  # fmt: skip
        result.append(item)
    return result


@router.delete("/sessions/{session_id}", status_code=204)
async def end_session(session_id: UUID, principal: CurrentPrincipal, session: DbSession, ip: ClientIp) -> None:
    row = await session.get(UserSession, session_id)
    if row is None or row.user_id != principal.user.id:
        raise not_found("Sessão")
    await service.close_session(session, session_id)
    audit.record(session, "session.ended", user=principal.user, entity="session", entity_id=session_id, ip=ip)
