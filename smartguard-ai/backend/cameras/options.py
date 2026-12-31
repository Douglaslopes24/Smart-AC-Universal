"""Ajustes individuais de cada câmera.

Cada módulo (gravação, detecção, ambiente) registra a sua parte e lê somente ela. Guardados em ``cameras.options``.
"""

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, ConfigDict

from backend.database.models import Camera
from backend.system.settings import tolerant


class CameraOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")


OPTIONS: dict[str, type[CameraOptions]] = {}


def camera_options[T: type[CameraOptions]](key: str) -> Callable[[T], T]:
    def register(model: T) -> T:
        OPTIONS[key] = model
        return model

    return register


def read[T: CameraOptions](camera: Camera, key: str, model: type[T]) -> T:
    return tolerant(model, (camera.options or {}).get(key, {}))


def write(camera: Camera, key: str, value: CameraOptions) -> dict[str, Any]:
    """Guarda só o que difere do padrão. Assim, um padrão novo alcança quem nunca mexeu no ajuste."""
    changed = value.model_dump(mode="json", exclude_defaults=True)
    options = {name: data for name, data in (camera.options or {}).items() if name != key}
    camera.options = {**options, key: changed} if changed else options
    return value.model_dump(mode="json")
