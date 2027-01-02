"""Modelos relacionais. Importar este pacote registra todas as tabelas no metadata."""

from backend.database.models.access import AuditLog, User, UserSession
from backend.database.models.behavior import BehaviorEvent, Zone, ZoneVisit
from backend.database.models.cameras import Camera, CameraStatusEvent, Device, Environment
from backend.database.models.incidents import Incident, RiskChange
from backend.database.models.integrations import Integration, Sensor
from backend.database.models.notifications import Notification, Recipient
from backend.database.models.recordings import Clip, Recording, RecordingLock, StoragePurge
from backend.database.models.system import Setting, SystemLog
from backend.database.models.tracking import ObjectTrack, TrackHour

__all__ = [
    "AuditLog",
    "BehaviorEvent",
    "Camera",
    "CameraStatusEvent",
    "Clip",
    "Device",
    "Environment",
    "Incident",
    "Integration",
    "Notification",
    "ObjectTrack",
    "Recipient",
    "Recording",
    "RecordingLock",
    "RiskChange",
    "Sensor",
    "Setting",
    "StoragePurge",
    "SystemLog",
    "TrackHour",
    "User",
    "UserSession",
    "Zone",
    "ZoneVisit",
]
