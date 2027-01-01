"""O que procurar em cada câmera e a partir de quanto."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from pydantic import Field, field_validator

from backend.cameras import options
from backend.cameras.options import CameraOptions, camera_options
from backend.database.models import Camera, Zone
from backend.risk_engine.levels import Level
from backend.system.settings import Section, section
from backend.zones.catalog import Kind, Sensitivity, Side
from backend.zones.geometry import Point
from backend.zones.schedule import Schedule, Schedules, stored

# Comportamentos que podem ser desligados em uma câmera. Os outros só existem em zonas desenhadas para eles.
CAMERA_RULES = ("standing", "pacing", "repeated", "roaming", "touring", "unusual", "climbing")


@section("behavior")
class BehaviorSettings(Section):
    standing_seconds: int = Field(default=120, ge=10, le=7200)
    pacing_turns: int = Field(default=4, ge=2, le=20)
    approaches: int = Field(default=3, ge=2, le=20)
    # Passagens de alguém com roupa parecida, e em quantos minutos. As cores da roupa são esquecidas depois disso.
    repeated: int = Field(default=3, ge=2, le=20)
    repeated_minutes: int = Field(default=30, ge=2, le=120)
    areas: int = Field(default=3, ge=2, le=20)
    # Câmeras por onde alguém sozinho no local passou, e em quantos minutos.
    cameras: int = Field(default=3, ge=2, le=20)
    cameras_minutes: int = Field(default=10, ge=1, le=60)
    # Metros por segundo. Andar depressa fica perto de 2.
    running_speed: float = Field(default=2.8, ge=1.5, le=8)
    # A partir deste nível, o vídeo do momento é separado da gravação.
    clip_level: Level = "attention"
    history_days: int = Field(default=180, ge=1, le=3650)


@camera_options("behavior")
class CameraBehavior(CameraOptions):
    """``None`` segue o padrão do sistema. Vale para a câmera inteira: cada zona tem os próprios ajustes."""

    enabled: bool = True
    # Uma loja aberta tem gente parada o dia inteiro: aqui se diz quando isso interessa.
    schedules: Schedules = ()
    off: list[str] = Field(default=[], max_length=len(CAMERA_RULES))
    standing_seconds: int | None = Field(default=None, ge=10, le=7200)
    pacing_turns: int | None = Field(default=None, ge=2, le=20)
    level: Level = "attention"
    notify: bool = True

    @field_validator("off")
    @classmethod
    def _known(cls, value: list[str]) -> list[str]:
        if unknown := set(value) - set(CAMERA_RULES):
            raise ValueError(f"Comportamento desconhecido: {', '.join(sorted(unknown))}.")
        return [rule for rule in CAMERA_RULES if rule in value]


@dataclass(frozen=True, slots=True)
class Tuning:
    """O que a sensibilidade muda."""

    # Segundos dentro da zona antes de contar como entrada, e a partir de quando o fato está confirmado.
    enter: float
    confirm: float
    # Quanto é preciso passar da linha, em alturas do objeto.
    margin: float
    # Desvio da direção permitida, em graus, a partir do qual é sentido contrário.
    tolerance: float
    # Multiplica a velocidade de corrida.
    fast: float
    # Somado à quantidade de repetições.
    repeats: int


TUNING: dict[Sensitivity, Tuning] = {
    "low": Tuning(enter=2.0, confirm=5.0, margin=0.35, tolerance=140, fast=1.2, repeats=1),
    "normal": Tuning(enter=1.0, confirm=3.0, margin=0.2, tolerance=120, fast=1.0, repeats=0),
    "high": Tuning(enter=0.4, confirm=1.5, margin=0.08, tolerance=100, fast=0.85, repeats=-1),
}


@dataclass(frozen=True, slots=True)
class ZonePlan:
    id: str
    name: str
    kind: Kind
    points: tuple[Point, ...]
    groups: frozenset[str]
    max_seconds: int | None = None
    side: Side | None = None
    heading: int | None = None
    schedules: tuple[Schedule, ...] = ()
    sensitivity: Sensitivity = "normal"
    level: Level = "attention"
    notify: bool = True
    # Muda quando alguém edita a zona: a contagem de quem está nela recomeça.
    version: str = ""

    @property
    def tuning(self) -> Tuning:
        return TUNING[self.sensitivity]


@dataclass(frozen=True, slots=True)
class CameraPlan:
    id: str
    name: str
    is_simulation: bool = False
    zones: tuple[ZonePlan, ...] = ()
    enabled: bool = True
    schedules: tuple[Schedule, ...] = ()
    off: frozenset[str] = frozenset()
    standing_seconds: int = 120
    pacing_turns: int = 4
    approaches: int = 3
    repeated: int = 3
    repeated_seconds: int = 1800
    areas: int = 3
    running_speed: float = 2.8
    level: Level = "attention"
    notify: bool = True


def zone_plan(zone: Zone) -> ZonePlan:
    values: dict[str, Any] = {
        name: getattr(zone, name)
        for name in ("name", "kind", "max_seconds", "side", "heading", "sensitivity", "level", "notify")
    }
    return ZonePlan(
        id=str(zone.id), points=tuple((float(x), float(y)) for x, y in zone.points), groups=frozenset(zone.objects),
        schedules=stored(zone.schedules), version=zone.updated_at.isoformat(), **values,
    )  # fmt: skip


def camera_plan(camera: Camera, zones: list[Zone], defaults: BehaviorSettings) -> CameraPlan:
    own = options.read(camera, "behavior", CameraBehavior)

    def chosen(name: Literal["standing_seconds", "pacing_turns"]) -> int:
        value = getattr(own, name)
        return value if value is not None else getattr(defaults, name)

    return CameraPlan(
        id=str(camera.id), name=camera.name, is_simulation=camera.is_simulation,
        zones=tuple(zone_plan(zone) for zone in zones if zone.enabled and zone.kind != "ignore"),
        enabled=own.enabled, schedules=own.schedules, off=frozenset(own.off), level=own.level, notify=own.notify,
        standing_seconds=chosen("standing_seconds"), pacing_turns=chosen("pacing_turns"),
        approaches=defaults.approaches, repeated=defaults.repeated, repeated_seconds=defaults.repeated_minutes * 60,
        areas=defaults.areas, running_speed=defaults.running_speed,
    )  # fmt: skip


@dataclass(frozen=True, slots=True)
class HourProfile:
    """Em quantos dias houve gente em cada hora do dia, no relógio do local."""

    days: int = 0
    active: tuple[int, ...] = (0,) * 24

    def rare(self, moment: datetime) -> tuple[int, int] | None:
        """(dias com gente nesta hora, dias observados), se a hora for de pouco movimento."""
        busy = self.active[moment.hour]
        return (busy, self.days) if self.days >= 14 and busy <= 0.1 * self.days else None
