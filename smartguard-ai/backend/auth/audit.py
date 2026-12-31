"""Registro de ações administrativas e de acesso a imagens."""

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.models import AuditLog, User


def record(
    session: AsyncSession,
    action: str,
    *,
    user: User | None = None,
    username: str | None = None,
    entity: str | None = None,
    entity_id: UUID | str | None = None,
    ip: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Adiciona o registro à transação em andamento: a ação e o registro são salvos juntos, ou nenhum é."""
    session.add(
        AuditLog(
            action=action,
            user_id=user.id if user else None,
            username=user.username if user else username,
            entity=entity,
            entity_id=str(entity_id) if entity_id is not None else None,
            ip=ip,
            details=details or {},
        )
    )
