"""Gestão de usuários. Restrita a administradores."""

import secrets
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from backend.api.deps import ClientIp, DbSession, Principal, require
from backend.api.errors import ApiError, not_found
from backend.api.schemas import Input, Name, Password, UserOut
from backend.auth import audit, service
from backend.auth.passwords import WeakPasswordError
from backend.auth.permissions import Permission, Role
from backend.database.models import User

router = APIRouter(prefix="/api/v1/users", tags=["usuários"])
Manager = Annotated[Principal, Depends(require(Permission.USERS_MANAGE))]


class UserCreate(Input):
    username: str = Field(min_length=1, max_length=64)
    full_name: Name
    password: Password
    role: Role
    must_change_password: bool = True


class UserUpdate(Input):
    full_name: Name | None = None
    role: Role | None = None
    is_active: bool | None = None


class TemporaryPassword(BaseModel):
    password: str


async def _get(session: DbSession, user_id: UUID) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise not_found("Usuário")
    return user


@router.get("")
async def list_users(_: Manager, session: DbSession) -> list[UserOut]:
    rows = await session.scalars(select(User).order_by(User.full_name))
    return [UserOut.model_validate(row) for row in rows]


@router.post("", status_code=201)
async def create_user(body: UserCreate, principal: Manager, session: DbSession, ip: ClientIp) -> UserOut:
    try:
        user = await service.create_user(session, **body.model_dump())
    except WeakPasswordError as exc:
        raise ApiError(422, "invalid", str(exc), fields={"password": str(exc)}) from exc
    except service.AuthError as exc:
        raise ApiError(422, "invalid", str(exc), fields={"username": str(exc)}) from exc
    audit.record(
        session, "user.created", user=principal.user, entity="user", entity_id=user.id, ip=ip,
        details={"username": user.username, "role": user.role},
    )  # fmt: skip
    await session.refresh(user)
    return UserOut.model_validate(user)


@router.patch("/{user_id}")
async def update_user(
    user_id: UUID, body: UserUpdate, principal: Manager, session: DbSession, ip: ClientIp
) -> UserOut:
    user = await _get(session, user_id)
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    demoting = changes.get("role", user.role) != Role.ADMIN or changes.get("is_active", user.is_active) is False
    if demoting:
        try:
            await service.ensure_admin_remains(session, user)
        except service.LastAdminError as exc:
            raise ApiError(409, "last_admin", str(exc)) from exc
    for field, value in changes.items():
        setattr(user, field, value.value if isinstance(value, Role) else value)
    if changes.get("is_active") is False:
        await service.close_all_sessions(session, user.id)
    audit.record(
        session, "user.updated", user=principal.user, entity="user", entity_id=user.id, ip=ip,
        details={"username": user.username, **{k: str(v) for k, v in changes.items()}},
    )  # fmt: skip
    await session.flush()
    await session.refresh(user)
    return UserOut.model_validate(user)


@router.post("/{user_id}/reset-password")
async def reset_password(user_id: UUID, principal: Manager, session: DbSession, ip: ClientIp) -> TemporaryPassword:
    """Gera uma senha provisória, mostrada uma única vez. A pessoa é obrigada a trocá-la ao entrar."""
    user = await _get(session, user_id)
    if user.id == principal.user.id:
        raise ApiError(409, "own_account", "Para trocar a sua própria senha, use a página Minha conta.")
    password = "-".join(secrets.token_hex(3) for _ in range(3))
    await service.set_password(session, user, password, must_change=True)
    await service.close_all_sessions(session, user.id)
    audit.record(
        session, "user.password_reset", user=principal.user, entity="user", entity_id=user.id, ip=ip,
        details={"username": user.username},
    )  # fmt: skip
    return TemporaryPassword(password=password)


@router.delete("/{user_id}", status_code=204)
async def delete_user(user_id: UUID, principal: Manager, session: DbSession, ip: ClientIp) -> None:
    user = await _get(session, user_id)
    if user.id == principal.user.id:
        raise ApiError(409, "own_account", "Você não pode excluir a própria conta.")
    try:
        await service.ensure_admin_remains(session, user)
    except service.LastAdminError as exc:
        raise ApiError(409, "last_admin", str(exc)) from exc
    audit.record(
        session, "user.deleted", user=principal.user, entity="user", entity_id=user.id, ip=ip,
        details={"username": user.username},
    )  # fmt: skip
    await session.delete(user)
