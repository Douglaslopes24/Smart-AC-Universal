"""Modelos relacionais. Importar este pacote registra todas as tabelas no metadata."""

from backend.database.models.access import AuditLog, User, UserSession
from backend.database.models.cameras import Camera, CameraStatusEvent, Device, Environment
from backend.database.models.recordings import Clip, Recording, RecordingLock, StoragePurge
from backend.database.models.system import Setting, SystemLog

__all__ = [
    "AuditLog",
    "Camera",
    "CameraStatusEvent",
    "Clip",
    "Device",
    "Environment",
    "Recording",
    "RecordingLock",
    "Setting",
    "StoragePurge",
    "SystemLog",
    "User",
    "UserSession",
]
