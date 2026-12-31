"""Assistente de primeiro acesso."""

from fastapi import APIRouter, Request, Response
from pydantic import Field

from backend.api.deps import AppSettings, Bus, ClientIp, DbSession, Principal
from backend.api.errors import ApiError
from backend.api.routers.auth import me_payload, set_session_cookie
from backend.api.schemas import Input, MeOut, Name, Password
from backend.auth import audit, service, setup
from backend.auth.passwords import WeakPasswordError
from backend.auth.permissions import Role, permissions_for
from backend.auth.throttle import LoginThrottle
from backend.system import settings as system_settings

router = APIRouter(prefix="/api/v1/setup", tags=["primeiro acesso"])


class SetupIn(Input):
    setup_code: str = Field(min_length=1, max_length=64)
    username: str = Field(min_length=1, max_length=64)
    full_name: Name
    password: Password
    site_name: Name
    timezone: str = Field(min_length=1, max_length=64)


@router.get("/status")
async def status(session: DbSession) -> dict[str, bool]:
    return {"needs_setup": await service.count_users(session) == 0}


@router.post("", status_code=201)
async def run_setup(
    body: SetupIn,
    request: Request,
    response: Response,
    session: DbSession,
    settings: AppSettings,
    bus: Bus,
    ip: ClientIp,
) -> MeOut:
    throttle = LoginThrottle(bus.redis)
    if wait := await throttle.retry_after("setup", ip):
        raise ApiError(
            429, "throttled", f"Muitas tentativas. Aguarde {wait} segundos.", headers={"Retry-After": str(wait)}
        )
    if not await setup.lock(session):
        raise ApiError(409, "already_configured", "O sistema já foi configurado. Entre com seu usuário.")
    if not await setup.code_matches(bus.redis, settings, body.setup_code):
        await throttle.failure("setup", ip)
        raise ApiError(403, "wrong_setup_code", "Código incorreto.", fields={"setup_code": "Código incorreto."})
    try:
        general = system_settings.GeneralSettings(site_name=body.site_name, timezone=body.timezone)
    except ValueError as exc:
        raise ApiError(
            422, "invalid", "Fuso horário desconhecido.", fields={"timezone": "Escolha um fuso da lista."}
        ) from exc
    try:
        user = await service.create_user(
            session, username=body.username, full_name=body.full_name, password=body.password, role=Role.ADMIN
        )
    except WeakPasswordError as exc:
        raise ApiError(422, "invalid", str(exc), fields={"password": str(exc)}) from exc
    except service.AuthError as exc:
        raise ApiError(422, "invalid", str(exc), fields={"username": str(exc)}) from exc

    await system_settings.save(session, "general", general, user.id)
    token, record = await service.open_session(
        session, settings, user, ip=ip, user_agent=request.headers.get("user-agent"), remember=False
    )
    audit.record(session, "setup.completed", user=user, ip=ip)
    await session.commit()
    await bus.redis.delete(setup.SETUP_KEY)
    await throttle.success("setup", ip)
    set_session_cookie(response, settings, token, remember=False)
    return me_payload(Principal(user, record, service.csrf_token(token), permissions_for(user.role)), general)
