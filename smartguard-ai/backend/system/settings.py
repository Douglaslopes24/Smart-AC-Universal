"""Configurações alteradas pelo painel, validadas por seção e guardadas na tabela ``settings``."""

from typing import Any
from uuid import UUID
from zoneinfo import available_timezones

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.clock import utcnow
from backend.core.config import get_settings
from backend.database.models import Setting


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GeneralSettings(Section):
    site_name: str = Field(default="SmartGuard AI", min_length=1, max_length=80)
    timezone: str = Field(default_factory=lambda: get_settings().timezone)

    @field_validator("site_name")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Informe o nome do local")
        return value

    @field_validator("timezone")
    @classmethod
    def _known(cls, value: str) -> str:
        if value not in available_timezones():
            raise ValueError("Fuso horário desconhecido")
        return value


SECTIONS: dict[str, type[Section]] = {
    "general": GeneralSettings,
}


async def load[T: Section](session: AsyncSession, key: str, model: type[T]) -> T:
    """Lê uma seção. Campos desconhecidos (de versões antigas) são ignorados e os ausentes usam o padrão."""
    row = await session.get(Setting, key)
    if row is None:
        return model()
    known = {name: value for name, value in row.value.items() if name in model.model_fields}
    return model.model_validate(known)


async def load_general(session: AsyncSession) -> GeneralSettings:
    return await load(session, "general", GeneralSettings)


async def save(session: AsyncSession, key: str, value: Section, user_id: UUID | None = None) -> dict[str, Any]:
    data = value.model_dump(mode="json")
    now = utcnow()
    statement = insert(Setting).values(key=key, value=data, updated_by=user_id, updated_at=now)
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[Setting.key], set_={"value": data, "updated_by": user_id, "updated_at": now}
        )
    )
    return data
