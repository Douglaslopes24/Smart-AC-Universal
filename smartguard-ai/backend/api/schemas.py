"""Formatos de entrada e saída compartilhados."""

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints

from backend.auth.permissions import Permission, Role

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Password = Annotated[str, StringConstraints(min_length=1, max_length=128)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page[T](BaseModel):
    """Página por cursor: ``next`` é enviado de volta em ``cursor`` para continuar."""

    items: list[T]
    next: str | None = None


class UserOut(Output):
    id: UUID
    username: str
    full_name: str
    role: Role
    is_active: bool
    must_change_password: bool
    created_at: datetime
    last_login_at: datetime | None


class MeOut(BaseModel):
    user: UserOut
    permissions: list[Permission]
    csrf: str
    site_name: str
    timezone: str


class SessionOut(Output):
    id: UUID
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    ip: str | None
    user_agent: str | None
    current: bool = False


class AuditOut(Output):
    id: UUID
    at: datetime
    username: str | None
    action: str
    entity: str | None
    entity_id: str | None
    ip: str | None
    details: dict[str, Any]


class LogOut(Output):
    id: int
    at: datetime
    level: str
    service: str
    logger: str
    message: str
    context: dict[str, Any]
    exception: str | None
