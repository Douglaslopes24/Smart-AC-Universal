"""O que gravar, por quanto tempo guardar e quanto disco usar."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from pydantic import Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from backend.cameras import options
from backend.cameras.options import CameraOptions, camera_options
from backend.cameras.sources import Kind
from backend.database.models import Camera
from backend.system import settings as system_settings
from backend.system.settings import Section, section

# No modo "só eventos" a gravação continua existindo, mas só o suficiente para montar o clipe de um evento.
EVENT_BUFFER = timedelta(minutes=10)
EXPORT_RETENTION = timedelta(days=7)
MAX_EXPORT = timedelta(hours=6)


@section("recording")
class RecordingSettings(Section):
    retention_days: int = Field(default=15, ge=1, le=3650)
    clip_retention_days: int = Field(default=90, ge=1, le=3650)
    pre_seconds: int = Field(default=15, ge=0, le=300)
    post_seconds: int = Field(default=45, ge=5, le=600)
    # Percentual do disco em que o sistema avisa e em que apaga o que há de mais antigo.
    warn_percent: int = Field(default=85, ge=50, le=97)
    limit_percent: int = Field(default=95, ge=55, le=98)

    @model_validator(mode="after")
    def _order(self) -> "RecordingSettings":
        if self.warn_percent >= self.limit_percent:
            raise ValueError("O aviso precisa vir antes do limite")
        return self


@camera_options("recording")
class CameraRecording(CameraOptions):
    """``None`` segue o padrão do sistema."""

    mode: Literal["continuous", "events", "off"] = "continuous"
    stream: Kind = "main"
    # Desligado por padrão: gravar conversas é mais invasivo do que gravar imagens.
    audio: bool = False
    retention_days: int | None = Field(default=None, ge=1, le=3650)
    pre_seconds: int | None = Field(default=None, ge=0, le=300)
    post_seconds: int | None = Field(default=None, ge=5, le=600)


@dataclass(frozen=True, slots=True)
class Policy:
    """Ajustes que valem para uma câmera, já com os padrões aplicados."""

    mode: Literal["continuous", "events", "off"]
    stream: Kind
    audio: bool
    keep: timedelta
    keep_clips: timedelta
    pre: timedelta
    post: timedelta


def effective(camera: Camera, defaults: RecordingSettings) -> Policy:
    own = options.read(camera, "recording", CameraRecording)
    days = own.retention_days if own.retention_days is not None else defaults.retention_days
    pre = own.pre_seconds if own.pre_seconds is not None else defaults.pre_seconds
    post = own.post_seconds if own.post_seconds is not None else defaults.post_seconds
    return Policy(
        mode=own.mode, stream=own.stream, audio=own.audio,
        keep=EVENT_BUFFER if own.mode == "events" else timedelta(days=days),
        keep_clips=timedelta(days=defaults.clip_retention_days),
        pre=timedelta(seconds=pre), post=timedelta(seconds=post),
    )  # fmt: skip


async def load_defaults(session: AsyncSession) -> RecordingSettings:
    return await system_settings.load(session, "recording", RecordingSettings)
