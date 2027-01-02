"""O que o Home Assistant chama de alerta: um incidente em andamento que merece atenção.

Aqui só há regras, sem banco nem rede.
"""

import re
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast

from backend.behavior.registry import OCCURRENCES
from backend.behavior.text import describe
from backend.core.words import listed
from backend.database.models import BehaviorEvent, Incident
from backend.notifications.decision import SETTLE
from backend.notifications.message import Place, link_to
from backend.risk_engine.levels import LABELS, LEVELS, Level, at_least
from backend.risk_engine.retention import DISMISSED

LOWEST: Level = "attention"
TEST = "Teste"


@dataclass(frozen=True, slots=True)
class Kind:
    """Um tipo de alerta. Cada um é um item no Home Assistant."""

    key: str
    label: str
    # A aparência e as palavras que o Home Assistant usa para ligado e desligado.
    device_class: str
    icon: str | None = None
    rules: tuple[str, ...] = ()
    # Só existe para quem cadastrou um destes sensores.
    sensors: tuple[str, ...] = ()


# Do mais urgente para o menos.
KINDS: dict[str, Kind] = {
    kind.key: kind
    for kind in (
        Kind("fire", "Fogo", "safety", "mdi:fire", ("fire",)),
        Kind("gas", "Gás", "gas", None, ("gas_sensor", "co_sensor"), ("gas", "co")),
        Kind("smoke", "Fumaça", "smoke", None, ("smoke", "smoke_sensor")),
        Kind("heat", "Calor", "heat", None, ("heat_sensor", "temperature_sensor"), ("heat", "temperature")),
        Kind("intrusion", "Invasão", "safety", "mdi:home-alert", ("intrusion", "crossing", "climbing")),
        Kind("water", "Água", "moisture", None, ("water", "leak_sensor", "flood_sensor")),
        Kind(
            "suspicious", "Comportamento suspeito", "safety", "mdi:account-alert",
            tuple(rule for rule, known in OCCURRENCES.items()
                  if known.family == "behavior" and rule not in ("intrusion", "crossing", "climbing")),
        ),
    )
}  # fmt: skip
_URGENCY = {key: number for number, key in enumerate(KINDS)}


def kinds_of(reasons: Iterable[Mapping[str, Any]]) -> tuple[str, ...]:
    """O que há no incidente, do mais urgente para o menos. Os ajustes da nota não contam."""
    rules = {reason["key"] for reason in reasons}
    return tuple(key for key, kind in KINDS.items() if rules.intersection(kind.rules))


@dataclass(frozen=True, slots=True)
class Alert:
    incident: Incident
    lead: BehaviorEvent | None
    kinds: tuple[str, ...]

    @property
    def level(self) -> Level:
        return cast(Level, self.incident.level)

    @property
    def main(self) -> Kind:
        return KINDS[self.kinds[0]]


def alert_of(incident: Incident, lead: BehaviorEvent | None) -> Alert | None:
    """Nulo quando não é para avisar: zona sem aviso, nota baixa, ou alguém já olhou e não era nada."""
    if not incident.notify or incident.review in DISMISSED or not at_least(cast(Level, incident.level), LOWEST):
        return None
    kinds = kinds_of(incident.reasons)
    return Alert(incident, lead, kinds) if kinds else None


def details(alert: Alert, *, now: datetime, place: Place, panel_url: str) -> dict[str, Any]:
    """O que vai junto com o alerta, para quem escreve automações."""
    incident, lead = alert.incident, alert.lead
    names = {
        kind: [source["name"] for source in incident.sources if source["kind"] == kind]
        for kind in ("camera", "sensor")
    }
    return {
        "title": incident.title,
        "text": sentence(alert, now=now, place=place),
        "score": incident.score, "level": incident.level, "level_name": LABELS[alert.level],
        "stage": incident.stage,
        "cameras": names["camera"], "sensors": names["sensor"], "place": incident.environment_name,
        "since": incident.started_at.astimezone(place.zone).isoformat(timespec="seconds"),
        "incident": str(incident.id), "url": link_to(panel_url, incident.id) or None,
        "simulation": incident.is_simulation or bool(lead and lead.is_simulation),
    }  # fmt: skip


def sentence(alert: Alert, *, now: datetime, place: Place) -> str:
    """O alerta em uma frase, que também pode ser lida em voz alta."""
    incident, lead = alert.incident, alert.lead
    where = listed([source["name"] for source in incident.sources])
    at = lead.occurred_at if lead else incident.started_at
    parts = [f"{where}, {place.clock(at, now)}." if where else f"{place.clock(at, now)}."]
    if incident.is_simulation:
        parts.insert(0, "Teste com câmera simulada.")
    if lead:
        parts.append(_stop(describe(lead.rule, lead.kind, lead.details, lead.zone_name, active=lead.active)))
    parts.append(f"Risco {incident.score} de 100.")
    return " ".join(parts)


def _stop(text: str) -> str:
    return text if re.search(r"[.!?]$", text) else f"{text}."


# ---------------------------------------------------------------- o que é novidade

# O que já foi contado de cada incidente: o tipo mais urgente e o nível.
type Told = Mapping[str, tuple[str, Level]]


def fresh(alerts: Sequence[Alert], told: Told, now: datetime) -> tuple[list[Alert], timedelta | None]:
    """Os alertas que ainda não foram contados, ou que pioraram depois disso, e em quanto tempo olhar de novo.

    Nos primeiros segundos um incidente ainda muda de nome e de nota, e contar cada mudança seria avisar duas vezes.
    O que é crítico não espera.
    """
    found, wait = [], None
    for alert in alerts:
        before = told.get(str(alert.incident.id))
        if before is None:
            left = alert.incident.created_at + SETTLE - now
            if alert.level != "critical" and left > timedelta():
                wait = min(wait or left, left)
                continue
        elif not _worse(alert, before):
            continue
        found.append(alert)
    return sorted(found, key=lambda alert: alert.incident.started_at), wait


def _worse(alert: Alert, before: tuple[str, Level]) -> bool:
    kind, level = before
    return LEVELS.index(alert.level) > LEVELS.index(level) or _URGENCY[alert.main.key] < _URGENCY.get(kind, 99)


def camera_ids(alerts: Iterable[Alert]) -> dict[uuid.UUID, Alert]:
    """O alerta mais grave em cada câmera."""
    found: dict[uuid.UUID, Alert] = {}
    for alert in alerts:
        for camera_id in alert.incident.camera_ids:
            if camera_id not in found or alert.incident.score > found[camera_id].incident.score:
                found[camera_id] = alert
    return found
