"""Os ajustes gerais dos alertas e o que cada destinatário escolheu receber."""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, cast
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator

from backend.database.models import BehaviorEvent, Incident, Recipient
from backend.notifications.catalog import Channel
from backend.risk_engine.levels import Level, at_least
from backend.system.settings import Section, section
from backend.zones.schedule import Schedule, covered, stored

# Silêncio pedido no celular, e horário de descanso, não valem para isto.
_ALWAYS: frozenset[str] = frozenset({"fire"})


@section("alerts")
class AlertSettings(Section):
    # Como o painel é aberto no celular de quem recebe. Vazio, as mensagens vão sem o atalho.
    panel_url: str = Field(default="", max_length=255)
    # Continuando a acontecer, avisa de novo depois deste tempo. A espera dobra a cada aviso. Zero: nunca.
    repeat_minutes: int = Field(default=10, ge=0, le=240)
    # Câmeras caem e voltam em segundos, sem que seja problema.
    offline_minutes: int = Field(default=2, ge=1, le=120)
    # Passando disto em uma hora, só o que é crítico continua chegando. Zero: sem limite.
    most_per_hour: int = Field(default=30, ge=0, le=500)
    history_days: int = Field(default=90, ge=7, le=3650)

    @field_validator("panel_url")
    @classmethod
    def _address(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if not value:
            return ""
        try:
            parts = urlsplit(value)
            valid = parts.scheme in ("http", "https") and parts.hostname and parts.port != 0
        except ValueError:
            valid = False
        if not valid or parts.query or parts.fragment or parts.username or any(char.isspace() for char in value):
            raise ValueError("Informe o endereço como ele aparece no navegador. Exemplo: https://192.168.1.20")
        return value


@dataclass(frozen=True, slots=True)
class Wants:
    """Um destinatário, pronto para as decisões."""

    id: uuid.UUID
    name: str
    channel: Channel
    address: str
    min_level: Level = "suspect"
    off: frozenset[str] = frozenset()
    cameras: frozenset[uuid.UUID] = frozenset()
    schedules: tuple[Schedule, ...] = ()
    always_critical: bool = True
    system: frozenset[str] = frozenset()
    photo: bool = True
    video: bool = True
    can_answer: bool = False
    paused_until: datetime | None = None
    since: datetime | None = None

    def may_see(self, event: BehaviorEvent) -> bool:
        """Quem escolheu câmeras não recebe imagem nem notícia das outras. Um sensor sem câmera avisa a todos."""
        if not self.cameras:
            return True
        # Sem câmera e sem sensor, a câmera foi apagada há pouco. Ela não era uma das escolhidas, que continuam lá.
        return event.camera_id in self.cameras if event.camera_id else bool(event.sensor_name)

    def cares(self, event: BehaviorEvent) -> bool:
        return event.notify and event.rule not in self.off and self.may_see(event)

    def awake(self, incident: Incident, moment: datetime, zone: ZoneInfo) -> bool:
        """``moment`` é a última vez em que algo que interessa foi visto."""
        if self.since and moment < self.since:
            return False
        if incident.theme in _ALWAYS:
            return True
        if self.paused_until and moment < self.paused_until:
            return False
        urgent = self.always_critical and incident.level == "critical"
        return urgent or covered(self.schedules, moment.astimezone(zone))

    def enough(self, level: str) -> bool:
        return at_least(cast(Level, level), self.min_level)


def wants_of(recipient: Recipient) -> Wants:
    return Wants(
        id=recipient.id, name=recipient.name, channel=cast(Channel, recipient.channel),
        address=recipient.address, min_level=cast(Level, recipient.min_level), off=frozenset(recipient.off),
        cameras=frozenset(recipient.camera_ids), schedules=stored(recipient.schedules),
        always_critical=recipient.always_critical, system=frozenset(recipient.system), photo=recipient.photo,
        video=recipient.video, can_answer=recipient.can_answer, paused_until=recipient.paused_until,
        since=recipient.since,
    )  # fmt: skip


def active(recipients: Iterable[Recipient], channels: Iterable[str]) -> list[Wants]:
    """Só quem está ligado, em um canal que também está."""
    working = set(channels)
    return [wants_of(item) for item in recipients if item.enabled and item.channel in working]


Reason = Literal["first", "raised", "again"]
