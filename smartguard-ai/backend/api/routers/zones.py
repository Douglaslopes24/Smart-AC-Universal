"""Zonas desenhadas sobre a imagem de cada câmera."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import Field, StringConstraints, ValidationInfo, field_validator, model_validator
from sqlalchemy import func, select

from backend.api.deps import Bus, ClientIp, DbSession, Principal, require
from backend.api.errors import ApiError
from backend.api.routers.cameras import get_camera
from backend.api.schemas import Input, Output
from backend.auth import audit
from backend.auth.permissions import Permission
from backend.database.models import Camera, Zone
from backend.detection.catalog import GROUPS, Group
from backend.environmental.catalog import HAZARDS, Hazard
from backend.risk_engine.levels import Level
from backend.zones import geometry
from backend.zones.catalog import ZONE_KINDS, Kind, Sensitivity, Side
from backend.zones.schedule import Schedule, Schedules

router = APIRouter(prefix="/api/v1", tags=["zonas"])
Viewer = Annotated[Principal, Depends(require(Permission.LIVE_VIEW))]
Manager = Annotated[Principal, Depends(require(Permission.ZONES_MANAGE))]

_PER_CAMERA = 40
# Menor do que isto é um toque sem querer, e não uma zona.
_MIN_AREA = 0.0004
_MIN_LENGTH = 0.03

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Share = Annotated[float, Field(ge=0, le=1)]


class ZoneIn(Input):
    name: Name
    kind: Kind
    points: list[tuple[Share, Share]] = Field(max_length=32)
    enabled: bool = True
    # Fogo, fumaça e água só fazem sentido em uma zona ignorada: uma churrasqueira, uma chaminé, uma piscina.
    objects: list[Group | Hazard] = Field(default=["person"], min_length=1)
    max_seconds: int | None = Field(default=None, ge=5, le=86_400)
    side: Side | None = None
    heading: int | None = Field(default=None, ge=0, le=359)
    schedules: Schedules = ()
    sensitivity: Sensitivity = "normal"
    level: Level = "attention"
    notify: bool = True

    @field_validator("points")
    @classmethod
    def _shape(cls, value: list[tuple[float, float]], info: ValidationInfo) -> list[tuple[float, float]]:
        kind = ZONE_KINDS.get(info.data.get("kind", ""))
        points = [(round(x, 4), round(y, 4)) for x, y in value]
        if kind is None:
            return points
        if kind.line:
            if len(points) < 2:
                raise ValueError("Marque pelo menos dois pontos.")
            if geometry.length(points) < _MIN_LENGTH:
                raise ValueError("A linha ficou curta demais.")
            return points
        if len(points) < 3:
            raise ValueError("Marque pelo menos três pontos.")
        if geometry.tangled(points):
            raise ValueError("Os lados da área se cruzam. Mova um dos pontos.")
        if geometry.area(points) < _MIN_AREA:
            raise ValueError("A área ficou pequena demais.")
        return points

    @field_validator("objects")
    @classmethod
    def _ordered(cls, value: list[Group | Hazard], info: ValidationInfo) -> list[Group | Hazard]:
        known = (*GROUPS, *HAZARDS) if info.data.get("kind") == "ignore" else GROUPS
        chosen: list[Group | Hazard] = [item for item in known if item in value]
        if not chosen:
            raise ValueError("Escolha pelo menos um tipo de objeto.")
        return chosen

    @model_validator(mode="after")
    def _only_what_applies(self) -> "ZoneIn":
        """Trocar o tipo de uma zona não deixa para trás um ajuste que não aparece mais na tela."""
        if self.kind == "line":
            self.max_seconds = self.heading = None
        else:
            self.side = None
        if self.kind == "ignore":
            self.max_seconds = self.heading = None
            self.level, self.notify, self.sensitivity = "info", False, "normal"
        return self


class ZoneOut(Output):
    id: UUID
    camera_id: UUID
    name: str
    kind: Kind
    points: list[tuple[float, float]]
    enabled: bool
    objects: list[Group | Hazard]
    max_seconds: int | None
    side: Side | None
    heading: int | None
    schedules: list[Schedule]
    sensitivity: Sensitivity
    level: Level
    notify: bool


def _values(body: ZoneIn) -> dict[str, Any]:
    return body.model_dump(mode="json")


async def _get(session: DbSession, zone_id: UUID) -> Zone:
    zone = await session.get(Zone, zone_id)
    if zone is None:
        raise ApiError(404, "not_found", "Zona não encontrada.")
    return zone


async def _camera_name(session: DbSession, camera_id: UUID) -> str:
    return await session.scalar(select(Camera.name).where(Camera.id == camera_id)) or ""


@router.get("/zones")
async def list_zones(_: Viewer, session: DbSession, camera_id: UUID | None = None) -> list[ZoneOut]:
    """Todas as zonas, na ordem em que foram criadas."""
    query = select(Zone).order_by(Zone.id)
    if camera_id:
        query = query.where(Zone.camera_id == camera_id)
    return [ZoneOut.model_validate(zone) for zone in await session.scalars(query)]


@router.post("/cameras/{camera_id}/zones", status_code=201)
async def create_zone(
    camera_id: UUID, body: ZoneIn, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp
) -> ZoneOut:
    camera = await get_camera(session, camera_id)
    count = await session.scalar(select(func.count()).select_from(Zone).where(Zone.camera_id == camera_id))
    if (count or 0) >= _PER_CAMERA:
        raise ApiError(409, "too_many", f"Cada câmera aceita até {_PER_CAMERA} zonas.")
    zone = Zone(camera_id=camera_id, **_values(body))
    session.add(zone)
    await session.flush()
    audit.record(
        session, "zone.created", user=principal.user, entity="zone", entity_id=zone.id, ip=ip,
        details={"name": zone.name, "camera": camera.name, "kind": zone.kind},
    )  # fmt: skip
    await session.commit()
    await bus.publish("zone.changed", {"id": zone.id, "camera_id": camera_id})
    return ZoneOut.model_validate(zone)


@router.put("/zones/{zone_id}")
async def update_zone(
    zone_id: UUID, body: ZoneIn, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp
) -> ZoneOut:
    zone, values = await _get(session, zone_id), _values(body)
    changed = sorted(name for name, value in values.items() if getattr(zone, name) != value)
    if changed:
        for name in changed:
            setattr(zone, name, values[name])
        audit.record(
            session, "zone.updated", user=principal.user, entity="zone", entity_id=zone.id, ip=ip,
            details={
                "name": zone.name, "camera": await _camera_name(session, zone.camera_id), "changed": changed,
            },
        )  # fmt: skip
        await session.commit()
        await bus.publish("zone.changed", {"id": zone.id, "camera_id": zone.camera_id})
    return ZoneOut.model_validate(zone)


@router.delete("/zones/{zone_id}", status_code=204)
async def delete_zone(zone_id: UUID, principal: Manager, session: DbSession, bus: Bus, ip: ClientIp) -> None:
    """O que já aconteceu na zona continua no histórico, com o nome dela."""
    zone = await _get(session, zone_id)
    audit.record(
        session, "zone.deleted", user=principal.user, entity="zone", entity_id=zone.id, ip=ip,
        details={"name": zone.name, "camera": await _camera_name(session, zone.camera_id)},
    )  # fmt: skip
    camera_id = zone.camera_id
    await session.delete(zone)
    await session.commit()
    await bus.publish("zone.changed", {"id": zone_id, "camera_id": camera_id})
