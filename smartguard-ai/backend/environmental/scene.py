"""Uma câmera vista pelo motor do ambiente: recebe o que o modelo opinou e decide o que é motivo de alerta."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any, Protocol

from backend.behavior.ledger import REARM, Change, Finding, Ledger, Who
from backend.environmental import fire, smoke, water
from backend.environmental.catalog import HAZARDS, Hazard
from backend.environmental.evidence import Field, Region, Timing, joined, where
from backend.environmental.judgement import Demand, Sensitivity
from backend.environmental.policy import PlacePlan
from backend.environmental.verdict import Verdict
from backend.risk_engine.levels import LEVELS, Level

# Sem nenhuma mensagem por este tempo, a câmera parou de ser observada.
SILENCE = 30.0


class Module(Protocol):
    """O que cada perigo precisa dizer de si. Um não depende do outro."""

    TIMING: Timing
    DEMANDS: dict[Sensitivity, Demand]

    @staticmethod
    def assess(region: Region, burning: bool) -> Verdict: ...


MODULES: dict[Hazard, Module] = {"fire": fire, "smoke": smoke, "water": water}  # type: ignore[dict-item]


@dataclass(frozen=True, slots=True)
class Witness:
    """Quem mais percebeu o mesmo perigo no mesmo lugar."""

    # "sensor" ou "camera".
    kind: str
    name: str
    level: Level = "info"


@dataclass(slots=True)
class Watching:
    """Um perigo em uma câmera."""

    field: Field = field(default_factory=Field)
    # Há motivo de alerta agora.
    on: bool = False
    # Do acontecimento atual, ou do último: começo, quanto chegou a ocupar e quando foi visto pela última vez.
    since: float = 0.0
    largest: float = 0.0
    seen: float = 0.0


@dataclass(slots=True)
class Memory:
    """O que atravessa uma parada do serviço."""

    hazards: dict[str, Watching] = field(default_factory=dict)
    ledger: Ledger = field(default_factory=Ledger)
    heard: float = 0.0


def _higher(a: Level, b: Level) -> Level:
    return max(a, b, key=LEVELS.index)


class CameraSurroundings:
    def __init__(self, plan: PlacePlan, memory: Memory | None = None) -> None:
        self.plan = plan
        self.memory = memory or Memory()

    def saw(self, hazards: frozenset[Hazard], since: float) -> bool:
        """Percebeu algum destes perigos de ``since`` para cá?"""
        found = self.memory.hazards
        return any(hazard in found and found[hazard].seen >= since for hazard in hazards)

    def hear(
        self, message: dict[str, Any], witnesses: Callable[[Hazard, float], list[Witness]]
    ) -> Iterator[Change]:
        """Uma imagem avaliada. ``witnesses`` diz quem mais percebeu o perigo, no mesmo lugar."""
        at, memory = message["at"] / 1000, self.memory
        if at < memory.heard - 1 or at - memory.heard > SILENCE:
            yield from self.silence()
        memory.heard = at
        size = (message["size"][0], message["size"][1])
        found: list[tuple[Hazard, Region]] = []
        for hazard in HAZARDS:
            sensitivity = self.plan.watch.get(hazard)
            if sensitivity is None:
                memory.hazards.pop(hazard, None)
                continue
            watching = memory.hazards.setdefault(hazard, Watching())
            opinions = ((index, score / 100, stir) for index, score, stir in message.get(hazard, ()))
            region = self._look(hazard, watching, size, opinions, MODULES[hazard].DEMANDS[sensitivity], at)
            if region is not None:
                found.append((hazard, region))
        burning = any(hazard == "fire" for hazard, _ in found)
        findings = [
            (self._finding(hazard, region, burning, witnesses(hazard, at), at), region.box)
            for hazard, region in found
        ]
        yield from memory.ledger.settle(
            [(finding, Who(None, finding.rule, finding.since, box)) for finding, box in findings], at
        )
        memory.ledger.forget(at)

    def _look(
        self, hazard: Hazard, watching: Watching, size: tuple[int, int], opinions: Any, demand: Demand, at: float
    ) -> Region | None:
        """Junta a opinião nova com as anteriores. Devolve a região que é motivo de alerta agora."""
        watching.field.update(size, opinions, at, MODULES[hazard].TIMING, demand)
        needed = demand.to_continue() if watching.on else demand
        region = joined([item for item in watching.field.regions() if item.meets(needed, at)])
        was, watching.on = watching.on, region is not None
        if region is None:
            entry = self.memory.ledger.entries.get(f"{hazard}::")
            if was and entry is not None and watching.field.accustomed():
                # Não acabou: ficou tanto tempo igual que não é mais novidade. Quem lê precisa saber disso.
                entry.details = {**entry.details, "usual": True}
            return None
        if at - watching.seen > REARM:
            watching.since, watching.largest = region.since, 0.0
        watching.largest, watching.seen = max(watching.largest, region.area), at
        return region

    def silence(self) -> Iterator[Change]:
        """A câmera parou de ser observada: nada mais está acontecendo, que se saiba."""
        for watching in self.memory.hazards.values():
            watching.on = False
        yield from self.memory.ledger.finish()

    def underway(self) -> Iterator[Change]:
        for key, entry in self.memory.ledger.entries.items():
            if entry.active:
                yield Change(key, "update", entry)

    def _finding(
        self, hazard: Hazard, region: Region, burning: bool, witnesses: list[Witness], at: float
    ) -> Finding:
        watching, verdict = self.memory.hazards[hazard], MODULES[hazard].assess(region, burning)
        details: dict[str, Any] = {
            "seconds": round(at - watching.since), "area": round(watching.largest, 4),
            "score": round(region.peak, 2), "where": where(region.box), "box": region.box, **verdict.details,
        }  # fmt: skip
        level = verdict.level
        sensors = [item for item in witnesses if item.kind == "sensor"]
        for item in sensors:
            level = _higher(level, item.level)
        if witnesses:
            details["witnesses"] = [{"kind": item.kind, "name": item.name} for item in witnesses]
        # Outra câmera pode se enganar pelo mesmo motivo, como a neblina. Só um sensor confirma.
        stage = "confirmed" if sensors else "suspicion"
        return Finding(hazard, watching.since, at, details, stage, level, self.plan.notify)
