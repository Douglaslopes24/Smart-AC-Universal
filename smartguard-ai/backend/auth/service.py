"""Regras de usuários e sessões."""

import re
import secrets
import unicodedata
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.auth import passwords
from backend.auth.permissions import Role
from backend.core.clock import utcnow
from backend.core.config import Settings
from backend.core.crypto import sign, token_hash
from backend.database.models import User, UserSession

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,63}$")
_TOUCH_INTERVAL = timedelta(minutes=5)


class AuthError(Exception):
    """Falha esperada, com mensagem própria para mostrar à pessoa."""


class LastAdminError(AuthError):
    pass


def normalize_username(raw: str) -> str:
    value = unicodedata.normalize("NFKC", raw).strip().lower()
    if not USERNAME_RE.fullmatch(value):
        raise AuthError(
            "O nome de usuário precisa ter de 3 a 64 caracteres, usando letras sem acento, números, ponto, "
            "hífen ou sublinhado."
        )
    return value


async def count_users(session: AsyncSession) -> int:
    return await session.scalar(select(func.count()).select_from(User)) or 0


async def create_user(
    session: AsyncSession,
    *,
    username: str,
    full_name: str,
    password: str,
    role: Role,
    must_change_password: bool = False,
) -> User:
    username = normalize_username(username)
    passwords.check_strength(password, username)
    if await session.scalar(select(User.id).where(User.username == username)):
        raise AuthError("Já existe um usuário com esse nome.")
    user = User(
        username=username,
        full_name=full_name.strip(),
        password_hash=await passwords.hash_password(password),
        role=role.value,
        must_change_password=must_change_password,
    )
    session.add(user)
    await session.flush()
    return user


async def authenticate(session: AsyncSession, username: str, password: str) -> User | None:
    """Devolve o usuário quando a senha confere. O tempo gasto é igual para usuário inexistente."""
    user = await session.scalar(select(User).where(User.username == username.strip().lower()))
    valid = await passwords.verify_password(password, user.password_hash if user else passwords.DUMMY_HASH)
    if not user or not valid or not user.is_active:
        return None
    if passwords.needs_rehash(user.password_hash):
        user.password_hash = await passwords.hash_password(password)
    user.last_login_at = utcnow()
    return user


async def set_password(session: AsyncSession, user: User, password: str, *, must_change: bool = False) -> None:
    passwords.check_strength(password, user.username)
    user.password_hash = await passwords.hash_password(password)
    user.password_changed_at = utcnow()
    user.must_change_password = must_change


async def open_session(
    session: AsyncSession, settings: Settings, user: User, *, ip: str | None, user_agent: str | None, remember: bool
) -> tuple[str, UserSession]:
    """Cria a sessão e devolve o token. O banco guarda somente o hash."""
    token = secrets.token_urlsafe(32)
    lifetime = timedelta(days=settings.session_max_days) if remember else timedelta(hours=settings.session_hours)
    record = UserSession(
        user_id=user.id,
        token_hash=token_hash(token),
        expires_at=utcnow() + lifetime,
        ip=ip,
        user_agent=(user_agent or "")[:300] or None,
    )
    record.user = user
    session.add(record)
    await session.flush()
    return token, record


async def resolve_session(session: AsyncSession, token: str) -> UserSession | None:
    now = utcnow()
    record = await session.scalar(
        select(UserSession).where(UserSession.token_hash == token_hash(token), UserSession.expires_at > now)
    )
    if record is None or not record.user.is_active:
        return None
    if now - record.last_seen_at > _TOUCH_INTERVAL:
        await session.execute(update(UserSession).where(UserSession.id == record.id).values(last_seen_at=now))
    return record


async def close_session(session: AsyncSession, session_id: UUID) -> None:
    await session.execute(delete(UserSession).where(UserSession.id == session_id))


async def close_all_sessions(session: AsyncSession, user_id: UUID, *, keep: UUID | None = None) -> int:
    query = delete(UserSession).where(UserSession.user_id == user_id)
    if keep:
        query = query.where(UserSession.id != keep)
    return (await session.execute(query)).rowcount or 0


async def purge_expired_sessions(session: AsyncSession, now: datetime | None = None) -> int:
    result = await session.execute(delete(UserSession).where(UserSession.expires_at <= (now or utcnow())))
    return result.rowcount or 0


def csrf_token(session_token: str) -> str:
    """Token anti-CSRF amarrado à sessão. Um site externo não consegue ler nem calcular."""
    return sign(token_hash(session_token), "csrf")


async def ensure_admin_remains(session: AsyncSession, user: User) -> None:
    """Impede que o sistema fique sem nenhum administrador ativo."""
    if user.role != Role.ADMIN or not user.is_active:
        return
    # Trava as linhas de administradores para que duas remoções simultâneas não passem juntas.
    admins = (
        await session.scalars(
            select(User.id).where(User.role == Role.ADMIN.value, User.is_active).with_for_update()
        )
    ).all()
    if len(admins) <= 1:
        raise LastAdminError("Este é o único administrador ativo. Crie outro antes de alterar este.")
