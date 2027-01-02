"""Decide se um incidente pede uma mensagem para alguém, e qual.

Não guarda nada nem conversa com ninguém: olha o incidente como está agora e o que já foi dito. Repetir a pergunta,
depois de uma queda ou por dois processos ao mesmo tempo, dá a mesma resposta com a mesma chave, e o banco não
aceita duas mensagens com a mesma chave para a mesma pessoa.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import cast
from zoneinfo import ZoneInfo

from backend.database.models import BehaviorEvent, Incident, Notification
from backend.notifications.policy import AlertSettings, Reason, Wants
from backend.risk_engine.levels import LEVELS, Level
from backend.risk_engine.retention import DISMISSED

# Nos primeiros segundos um incidente ainda muda de nome e de nota. O que é crítico não espera.
SETTLE = timedelta(seconds=6)
# A espera entre dois avisos do mesmo incidente para de dobrar aqui.
_LONGEST_WAIT = timedelta(hours=8)
_PENDING = ("waiting", "sending")


@dataclass(frozen=True, slots=True)
class Step:
    """Uma mensagem a ser criada."""

    reason: Reason
    key: str
    level: Level
    # De que acontecimento sai a foto.
    event_id: uuid.UUID
    happened_at: datetime
    # A partir de quando pode sair.
    at: datetime


def shown(wants: Wants, incident: Incident, events: Sequence[BehaviorEvent]) -> BehaviorEvent | None:
    """O acontecimento que esta pessoa vê na mensagem: o que dá nome ao incidente ou, se não for para ela, outro."""
    mine = [event for event in events if wants.cares(event)]
    named = next((event for event in mine if event.id == incident.lead_id), None)
    return named or max(mine, key=lambda e: (LEVELS.index(cast(Level, e.level)), e.occurred_at), default=None)


def _last_seen(events: Sequence[BehaviorEvent], now: datetime) -> datetime:
    # No banco, a duração do que está em andamento só é atualizada de tempos em tempos.
    return now if any(event.active for event in events) else max(event.ended_at for event in events)


def decide(
    wants: Wants,
    incident: Incident,
    events: Sequence[BehaviorEvent],
    told: Sequence[Notification],
    now: datetime,
    zone: ZoneInfo,
    settings: AlertSettings,
) -> Step | None:
    """``told`` são as mensagens que já existem sobre este incidente para esta pessoa, enviadas ou não."""
    mine = [event for event in events if wants.cares(event)]
    lead = shown(wants, incident, events)
    if lead is None or incident.review in DISMISSED or not wants.enough(incident.level):
        return None
    last = _last_seen(mine, now)
    if not wants.awake(incident, last, zone):
        return None
    level = cast(Level, incident.level)

    def step(reason: Reason, key: str, event: BehaviorEvent, at: datetime) -> Step:
        return Step(reason, f"incident:{incident.id}:{key}", level, event.id, event.occurred_at, at)

    if not told:
        ready = now if level == "critical" else max(now, incident.created_at + SETTLE)
        return step("first", level, lead, ready)
    if any(message.status in _PENDING for message in told):
        # A que ainda não saiu é escrita na hora do envio, e vai contar como as coisas estão.
        return None
    if LEVELS.index(level) > max(LEVELS.index(cast(Level, message.level)) for message in told):
        return step("raised", level, lead, now)
    if not settings.repeat_minutes or incident.review != "pending":
        return None  # alguém já olhou
    previous = max(message.sent_at or message.created_at for message in told)
    repeated = sum(":again:" in message.key for message in told)
    wait = min(timedelta(minutes=settings.repeat_minutes) * 2**repeated, _LONGEST_WAIT)
    if now - previous < wait or last <= previous:
        return None
    latest = max(mine, key=lambda event: (event.active, event.occurred_at))
    return step("again", f"again:{repeated + 1}", latest, now)


def hurries(incident: Incident, message: Notification, now: datetime) -> bool:
    """Ficou crítico enquanto a mensagem esperava o incidente se definir: ela pode sair."""
    return (
        incident.level == "critical"
        and message.status == "waiting"
        and not message.attempts
        and message.next_at > now
    )
