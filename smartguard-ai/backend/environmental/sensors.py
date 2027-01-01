"""Sensores físicos: cada acionamento é um acontecimento, com começo e fim."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from backend.behavior.ledger import Change, Finding, Ledger, Who
from backend.environmental.catalog import SENSOR_KINDS, SensorKind
from backend.environmental.policy import SensorPlan
from backend.environmental.scene import Witness

# Sem notícia por este tempo, não se sabe mais se o sensor continua acionado. Ele repete a cada minuto o que marca.
SILENCE = 600.0
# Quanto a medida precisa recuar do limite para o acionamento acabar: sem isto, oscilar em cima dele viraria vários.
_RETREAT = 0.03


@dataclass(slots=True)
class Memory:
    on: bool = False
    since: float = 0.0
    # Última vez em que estava acionado, e última vez em que disse alguma coisa.
    seen: float = 0.0
    heard: float = 0.0
    value: float | None = None
    # A maior medida do acionamento atual.
    highest: float | None = None
    ledger: Ledger = field(default_factory=Ledger)


class SensorWatch:
    def __init__(self, plan: SensorPlan, memory: Memory | None = None) -> None:
        self.plan = plan
        self.memory = memory or Memory()

    @property
    def kind(self) -> SensorKind:
        return SENSOR_KINDS[self.plan.kind]

    def active_since(self, moment: float) -> bool:
        """Está acionado, ou esteve de ``moment`` para cá."""
        return self.memory.on or (self.memory.seen > 0 and self.memory.seen >= moment)

    def hear(self, message: dict[str, Any], witnesses: list[Witness]) -> Iterator[Change]:
        """Uma notícia do sensor. ``state`` vazio quer dizer que ele não respondeu: fica como estava."""
        at, memory = message["at"] / 1000, self.memory
        on = self._triggered(message)
        if on is None:
            return
        memory.heard = at
        if memory.on and not on:
            yield from self._note(at, witnesses)  # durou até agora
        if on and not memory.on:
            memory.since, memory.highest = at, None
        memory.on, memory.value = on, message.get("value")
        if memory.value is not None:
            memory.highest = max(memory.highest or memory.value, memory.value)
        yield from self.settle(at, witnesses)

    def settle(self, at: float, witnesses: list[Witness]) -> Iterator[Change]:
        memory = self.memory
        memory.on = memory.on and at - memory.heard <= SILENCE
        if memory.on:
            yield from self._note(at, witnesses)
        else:
            yield from memory.ledger.finish()

    def _note(self, at: float, witnesses: list[Witness]) -> Iterator[Change]:
        """Continua acionado em ``at``."""
        memory = self.memory
        at = max(at, memory.since)
        memory.seen = at
        details: dict[str, Any] = {"sensor": self.plan.name, "seconds": round(at - memory.since)}
        if self.kind.numeric:
            details |= {"value": memory.highest, "limit": self.plan.limit, "unit": self.plan.unit}
        if witnesses:
            details["witnesses"] = [{"kind": item.kind, "name": item.name} for item in witnesses]
        finding = Finding(
            self.kind.rule, memory.since, at, details, "confirmed", self.plan.level, self.plan.notify
        )  # fmt: skip
        yield from memory.ledger.settle([(finding, Who(None, "sensor", memory.since, None))], at)

    def underway(self) -> Iterator[Change]:
        for key, entry in self.memory.ledger.entries.items():
            if entry.active:
                yield Change(key, "update", entry)

    def _triggered(self, message: dict[str, Any]) -> bool | None:
        if not self.kind.numeric:
            return {"on": True, "off": False}.get(message.get("state") or "")
        value, limit = message.get("value"), self.plan.limit
        if value is None or limit is None:
            return None
        if self.memory.on:
            return value > limit - max(abs(limit) * _RETREAT, 0.5)
        return value > limit
