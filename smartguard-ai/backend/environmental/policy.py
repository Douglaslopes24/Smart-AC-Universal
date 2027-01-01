"""O que observar em cada câmera e em cada sensor."""

from dataclasses import dataclass, field

from pydantic import Field

from backend.cameras import options
from backend.cameras.options import CameraOptions, camera_options
from backend.database.models import Camera, Sensor
from backend.environmental.catalog import HAZARDS, Hazard, SensorKey, Watchfulness
from backend.environmental.judgement import Sensitivity
from backend.risk_engine.levels import Level
from backend.system.settings import Section, section


@section("environment")
class EnvironmentSettings(Section):
    enabled: bool = True
    # Por quantos minutos o aviso de um sensor e o que a câmera do mesmo lugar viu contam como a mesma coisa.
    confirm_minutes: int = Field(default=10, ge=1, le=120)


@camera_options("environment")
class CameraEnvironment(CameraOptions):
    fire: Watchfulness = "normal"
    smoke: Watchfulness = "normal"
    # Desligada no padrão: em uma câmera na chuva, toda poça seria um aviso.
    water: Watchfulness = "off"
    notify: bool = True


@dataclass(frozen=True, slots=True)
class PlacePlan:
    """Uma câmera, para quem decide sobre o ambiente."""

    id: str
    name: str
    environment_id: str | None = None
    watch: dict[Hazard, Sensitivity] = field(default_factory=dict)
    notify: bool = True


@dataclass(frozen=True, slots=True)
class SensorPlan:
    id: str
    name: str
    kind: SensorKey
    environment_id: str | None = None
    # Câmera ligada ao sensor pelo painel.
    linked_id: str | None = None
    # De onde sai o vídeo: a câmera ligada, ou a primeira do mesmo ambiente.
    camera_id: str | None = None
    limit: float | None = None
    unit: str | None = None
    level: Level = "critical"
    notify: bool = True


def watched(camera: Camera) -> dict[Hazard, Sensitivity]:
    """Perigos procurados nesta câmera e com que sensibilidade."""
    if not camera.enabled:
        return {}
    own = options.read(camera, "environment", CameraEnvironment)
    chosen: dict[Hazard, Watchfulness] = {"fire": own.fire, "smoke": own.smoke, "water": own.water}
    return {hazard: chosen[hazard] for hazard in HAZARDS if chosen[hazard] != "off"}  # type: ignore[misc]


def place_plan(camera: Camera, defaults: EnvironmentSettings) -> PlacePlan:
    own = options.read(camera, "environment", CameraEnvironment)
    return PlacePlan(
        id=str(camera.id), name=camera.name,
        environment_id=str(camera.environment_id) if camera.environment_id else None,
        watch=watched(camera) if defaults.enabled else {}, notify=own.notify,
    )  # fmt: skip


def sensor_plan(sensor: Sensor, cameras: list[Camera]) -> SensorPlan:
    """``cameras`` na ordem do painel."""
    near = next(
        (camera for camera in cameras if camera.enabled and sensor.environment_id == camera.environment_id), None
    ) if sensor.environment_id else None  # fmt: skip
    filming = sensor.camera_id or (near.id if near else None)
    return SensorPlan(
        id=str(sensor.id), name=sensor.name, kind=sensor.kind,  # type: ignore[arg-type]
        environment_id=str(sensor.environment_id) if sensor.environment_id else None,
        linked_id=str(sensor.camera_id) if sensor.camera_id else None,
        camera_id=str(filming) if filming else None,
        limit=sensor.limit, unit=sensor.unit, level=sensor.level, notify=sensor.notify,  # type: ignore[arg-type]
    )  # fmt: skip
