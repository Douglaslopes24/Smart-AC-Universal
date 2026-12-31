"""Ambientes: os lugares em que as câmeras são organizadas."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from backend.api.deps import Bus, ClientIp, DbSession, Principal, require
from backend.api.errors import ApiError, not_found
from backend.api.schemas import Input, Output
from backend.auth import audit
from backend.auth.permissions import Permission
from backend.cameras.service import next_position
from backend.database.models import Camera, Environment

router = APIRouter(prefix="/api/v1/environments", tags=["ambientes"])
Viewer = Annotated[Principal, Depends(require(Permission.LIVE_VIEW))]
Manager = Annotated[Principal, Depends(require(Permission.CAMERAS_MANAGE))]


class EnvironmentIn(Input):
    name: str = Field(min_length=1, max_length=80)


class EnvironmentOrder(Input):
    ids: list[UUID] = Field(max_length=500)


class EnvironmentOut(Output):
    id: UUID
    name: str
    position: int
    cameras: int = 0


async def _named(session: DbSession, name: str, current: Environment | None = None) -> str:
    name = " ".join(name.split())
    if not name:
        raise ApiError(422, "invalid", "Informe o nome.", fields={"name": "Campo obrigatório."})
    other = await session.scalar(select(Environment).where(func.lower(Environment.name) == name.lower()))
    if other is not None and other is not current:
        raise ApiError(422, "invalid", "Nome repetido.", fields={"name": "Já existe um ambiente com este nome."})
    return name


@router.get("")
async def list_environments(_: Viewer, session: DbSession) -> list[EnvironmentOut]:
    counts = dict((await session.execute(
        select(Camera.environment_id, func.count()).where(Camera.environment_id.is_not(None))
        .group_by(Camera.environment_id)
    )).all())  # fmt: skip
    rows = await session.scalars(select(Environment).order_by(Environment.position, Environment.name))
    return [EnvironmentOut(id=r.id, name=r.name, position=r.position, cameras=counts.get(r.id, 0)) for r in rows]


@router.post("", status_code=201)
async def create_environment(
    body: EnvironmentIn, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp
) -> EnvironmentOut:
    item = Environment(name=await _named(session, body.name), position=await next_position(session, Environment))
    session.add(item)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ApiError(422, "invalid", "Nome repetido.", fields={"name": "Já existe um ambiente assim."}) from exc
    audit.record(
        session, "environment.created", user=principal.user, entity="environment", entity_id=item.id, ip=ip,
        details={"name": item.name},
    )  # fmt: skip
    await session.commit()
    await bus.publish("camera.changed")
    return EnvironmentOut(id=item.id, name=item.name, position=item.position)


@router.put("/order", status_code=204)
async def reorder(body: EnvironmentOrder, _: Manager, session: DbSession, bus: Bus) -> None:
    rows = {row.id: row for row in await session.scalars(select(Environment))}
    for position, item_id in enumerate(body.ids):
        if item_id in rows:
            rows[item_id].position = position
    await session.commit()
    await bus.publish("camera.changed")


@router.patch("/{environment_id}")
async def rename_environment(
    environment_id: UUID, body: EnvironmentIn, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp
) -> EnvironmentOut:
    item = await session.get(Environment, environment_id)
    if item is None:
        raise not_found("Ambiente")
    before, item.name = item.name, await _named(session, body.name, item)
    audit.record(
        session, "environment.updated", user=principal.user, entity="environment", entity_id=item.id, ip=ip,
        details={"name": item.name, "before": before},
    )  # fmt: skip
    await session.commit()
    await bus.publish("camera.changed")
    return EnvironmentOut(id=item.id, name=item.name, position=item.position)


@router.delete("/{environment_id}", status_code=204)
async def delete_environment(
    environment_id: UUID, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp
) -> None:
    """As câmeras do ambiente não são apagadas: ficam sem ambiente."""
    item = await session.get(Environment, environment_id)
    if item is None:
        raise not_found("Ambiente")
    audit.record(
        session, "environment.deleted", user=principal.user, entity="environment", entity_id=item.id, ip=ip,
        details={"name": item.name},
    )  # fmt: skip
    await session.delete(item)
    await session.commit()
    await bus.publish("camera.changed")
