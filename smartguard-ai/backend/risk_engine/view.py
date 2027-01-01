"""Como um incidente é mostrado. O mesmo formato vai para a API e para o aviso em tempo real."""

from typing import Any

from backend.behavior import events
from backend.database.models import BehaviorEvent, Incident
from backend.risk_engine.text import explain

UPDATED = "incident.updated"
_FIELDS = (
    "id", "theme", "title", "started_at", "ended_at", "open", "score", "level", "stage", "notify", "events",
    "camera_ids", "sources", "environment_name", "is_simulation", "keep_until", "review", "note", "reviewer",
    "reviewed_at",
)  # fmt: skip


def summary(incident: Incident, lead: BehaviorEvent | None) -> dict[str, Any]:
    """``lead`` é o acontecimento que dá nome e foto. Pode já ter sido apagado pelo prazo."""
    return {
        **{name: getattr(incident, name) for name in _FIELDS},
        "reasons": [
            {"key": line["key"], "points": line["points"], "text": explain(line)} for line in incident.reasons
        ],
        "lead": events.summary(lead) if lead else None,
    }
