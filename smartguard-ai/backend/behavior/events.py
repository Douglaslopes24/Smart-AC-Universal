"""Como um acontecimento é mostrado. O mesmo formato vai para a API e para o aviso em tempo real."""

from typing import Any

from backend.behavior.text import describe, title
from backend.database.models import BehaviorEvent

UPDATED = "behavior.event"
_FIELDS = (
    "id", "camera_id", "camera_name", "sensor_id", "sensor_name", "environment_name", "is_simulation",
    "zone_id", "zone_name", "zone_kind", "rule", "stage", "level", "experimental", "notify", "kind", "track_id",
    "started_at", "occurred_at", "ended_at", "active", "confirmed_at", "box", "details", "clip_id",
    "incident_id",
)  # fmt: skip


def summary(event: BehaviorEvent) -> dict[str, Any]:
    return {
        **{name: getattr(event, name) for name in _FIELDS},
        "title": title(event.rule, event.zone_name, event.stage),
        "text": describe(event.rule, event.kind, event.details, event.zone_name, active=event.active),
    }
