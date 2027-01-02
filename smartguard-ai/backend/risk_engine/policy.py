"""Quanto cada coisa pesa na nota de risco. Tudo pode ser mudado no painel."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import Field, StringConstraints, field_validator

from backend.cameras import options
from backend.cameras.options import CameraOptions, camera_options
from backend.database.models import Camera
from backend.risk_engine.levels import Level
from backend.system.settings import Section, section
from backend.zones.schedule import Schedule

Points = Annotated[int, Field(ge=0, le=100)]
Adjustment = Annotated[int, Field(ge=-50, le=50)]

# Pontos de cada acontecimento. Cada tipo conta uma vez por incidente, por mais que se repita.
WEIGHTS: dict[str, int] = {
    "climbing": 40, "crossing": 35, "intrusion": 35,
    "running": 20, "repeated": 20, "touring": 20,
    "restricted_dwell": 15, "access_dwell": 15, "approaches": 15, "dwell": 15, "standing": 15, "pacing": 15,
    "roaming": 15, "wrong_way": 15, "unusual": 15, "vehicle": 10,
    "fire": 75, "smoke": 50, "water": 25,
    "smoke_sensor": 80, "heat_sensor": 80, "gas_sensor": 85, "co_sensor": 85, "temperature_sensor": 50,
    "leak_sensor": 50, "flood_sensor": 75,
}  # fmt: skip


class RiskPeriod(Schedule):
    """Uma faixa de horário em que o que alguém faz preocupa mais, ou menos."""

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    points: Adjustment


@section("risk")
class RiskSettings(Section):
    # Só o que difere de ``WEIGHTS``. Zero: não conta e não abre incidente.
    weights: dict[str, Points] = {}
    # Mais de uma câmera percebeu, e duas ou mais pessoas ao mesmo tempo.
    cameras: Points = 10
    people: Points = 10
    periods: Annotated[tuple[RiskPeriod, ...], Field(max_length=10)] = (
        RiskPeriod(name="Madrugada", start="22:00", end="06:00", points=15),
    )
    # Sem nada novo no lugar por este tempo, o incidente termina.
    gap_minutes: int = Field(default=5, ge=1, le=60)
    # A partir deste nível, os vídeos do incidente ficam guardados por mais tempo.
    keep_level: Literal["suspect", "critical", "never"] = "critical"
    keep_days: int = Field(default=365, ge=30, le=3650)

    @field_validator("weights")
    @classmethod
    def _known(cls, value: dict[str, int]) -> dict[str, int]:
        # Um tipo que só existia em outra versão é deixado de lado, e os outros pesos continuam valendo.
        return {rule: points for rule, points in value.items() if points != WEIGHTS.get(rule, points)}


@camera_options("risk")
class CameraRisk(CameraOptions):
    # Somado uma vez ao incidente: um cofre preocupa mais do que um corredor.
    points: Adjustment = 0


@dataclass(frozen=True, slots=True)
class RiskPlan:
    """Os pesos em vigor e os ajustes de cada câmera."""

    settings: RiskSettings = field(default_factory=RiskSettings)
    # Câmeras com ajuste próprio.
    cameras: Mapping[str, int] = field(default_factory=dict)
    zone: ZoneInfo = field(default_factory=lambda: ZoneInfo("UTC"))

    def weight(self, rule: str) -> int:
        return self.settings.weights.get(rule, WEIGHTS.get(rule, 0))

    def period(self, moment: datetime) -> RiskPeriod | None:
        """A faixa que vale neste instante. Com mais de uma, a que soma mais."""
        local = moment.astimezone(self.zone)
        found = [period for period in self.settings.periods if period.covers(local)]
        return max(found, key=lambda period: period.points, default=None)

    def keeps(self, level: Level) -> bool:
        return (level == "critical" and self.settings.keep_level != "never") or level == self.settings.keep_level


def risk_plan(settings: RiskSettings, cameras: list[Camera], timezone: ZoneInfo) -> RiskPlan:
    own = {str(camera.id): options.read(camera, "risk", CameraRisk).points for camera in cameras}
    return RiskPlan(settings, {camera_id: points for camera_id, points in own.items() if points}, timezone)
