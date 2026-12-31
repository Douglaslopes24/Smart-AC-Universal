"""Configurações alteradas pelo painel, validadas por seção e guardadas na tabela ``settings``."""

from collections.abc import Callable, Mapping
from typing import Any
from uuid import UUID
from zoneinfo import available_timezones

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.clock import utcnow
from backend.core.config import get_settings
from backend.database.models import Setting


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


# Seções conhecidas. Cada módulo registra a sua com ``@section``.
SECTIONS: dict[str, type[Section]] = {}


def section[T: type[Section]](key: str) -> Callable[[T], T]:
    def register(model: T) -> T:
        SECTIONS[key] = model
        return model

    return register


def tolerant[T: BaseModel](model: type[T], stored: Mapping[str, Any]) -> T:
    """Lê dados salvos por outra versão: ignora campos desconhecidos e usa o padrão no lugar dos inválidos."""
    known = {name: value for name, value in stored.items() if name in model.model_fields}
    try:
        return model.model_validate(known)
    except ValidationError as exc:
        bad = {str(error["loc"][0]) for error in exc.errors() if error["loc"]}
        return model.model_validate({name: value for name, value in known.items() if name not in bad})


@section("general")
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


async def load[T: Section](session: AsyncSession, key: str, model: type[T]) -> T:
    row = await session.get(Setting, key)
    return tolerant(model, row.value) if row is not None else model()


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
