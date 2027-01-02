"""Calcula a nota de risco de um incidente e explica de onde ela veio.

Aqui só há contas, sem banco nem relógio. A soma das linhas da explicação é sempre a nota, e o mesmo tipo de
acontecimento conta uma vez só, por mais que se repita.
"""

import math
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from backend.behavior.catalog import STAGES, Stage
from backend.behavior.registry import OCCURRENCES
from backend.environmental.catalog import HAZARDS
from backend.risk_engine.levels import FLOORS, Level, level_of
from backend.risk_engine.policy import RiskPlan

# Do que trata um incidente. Um vazamento de água e alguém no quintal são duas histórias.
Theme = Literal["people", "fire", "water"]
THEMES: dict[Theme, str] = {
    "people": "Pessoas e veículos", "fire": "Fogo, fumaça e gás", "water": "Água",
}  # fmt: skip
_WATER = ("water", "leak_sensor", "flood_sensor")

# Regras que medem o mesmo fato por caminhos diferentes. De cada grupo conta só a que vale mais.
_SAME_FACT = {
    "restricted_dwell": "stay", "access_dwell": "stay", "dwell": "stay", "standing": "stay",
    "pacing": "back_and_forth", "approaches": "back_and_forth",
}  # fmt: skip
# Onde ninguém deveria estar, o que qualquer pessoa faz soma na mesma conta. Em lugar aberto ao público, não: dez
# clientes parados não são uma pessoa dez vezes mais suspeita.
RESTRICTED_ZONES = ("protected", "access", "line")
RESTRICTED_RULES = ("climbing", "unusual")
# O nível de um perigo visto pela câmera vem do tipo dele, e não de uma escolha: quem manda é o peso.
_UNCHOSEN = frozenset(HAZARDS)
_RANK = {stage: number for number, stage in enumerate(STAGES)}
# Começam como detecção e se confirmam quando duram o bastante. Visto só de relance, vale metade.
_CONFIRMABLE = frozenset({"intrusion", "crossing", "wrong_way"})


def theme_of(rule: str) -> Theme:
    if OCCURRENCES[rule].family == "behavior":
        return "people"
    return "water" if rule in _WATER else "fire"


@dataclass(frozen=True, slots=True)
class Fact:
    """O que a nota precisa saber de um acontecimento."""

    id: uuid.UUID
    rule: str
    stage: Stage
    level: Level
    at: datetime
    started: datetime
    ended: datetime
    kind: str = "person"
    # A mesma pessoa, mesmo que tenha passado de uma câmera para outra.
    person: uuid.UUID | None = None
    camera_id: uuid.UUID | None = None
    camera: str | None = None
    sensor: str | None = None
    zone: str | None = None
    zone_kind: str | None = None

    @property
    def shared(self) -> bool:
        return self.person is None or self.zone_kind in RESTRICTED_ZONES or self.rule in RESTRICTED_RULES

    @property
    def place(self) -> str | None:
        return self.zone or self.sensor


@dataclass(frozen=True, slots=True)
class Reason:
    """Uma linha da explicação. ``key`` é uma regra ou um dos ajustes de ``_adjust`` e de ``_limit``."""

    key: str
    points: int
    details: dict[str, Any]

    def dump(self) -> dict[str, Any]:
        return {"key": self.key, "points": self.points, **self.details}


@dataclass(frozen=True, slots=True)
class Assessment:
    score: int
    reasons: tuple[Reason, ...]
    # O acontecimento que dá nome e foto ao incidente.
    lead: Fact
    stage: Stage
    counted: tuple[Fact, ...]

    @property
    def level(self) -> Level:
        return level_of(self.score)


def assess(facts: Sequence[Fact], plan: RiskPlan) -> Assessment:
    """``facts`` na ordem em que aconteceram, todos do mesmo incidente. Pelo menos um."""
    counting = [fact for fact in facts if plan.weight(fact.rule)]
    if not counting:
        return Assessment(0, (), facts[0], facts[0].stage, ())
    shared = [fact for fact in counting if fact.shared]
    own: dict[uuid.UUID | None, list[Fact]] = {}
    for fact in counting:
        if not fact.shared:
            own.setdefault(fact.person, []).append(fact)
    choices = [_add_up([*shared, *mine], plan) for mine in own.values()] or [_add_up(shared, plan)]
    best = max(choices, key=lambda found: (found.score, found.lead.at))
    if others := len(counting) - len(best.counted):
        reasons = (*best.reasons, Reason("others", 0, {"times": others}))
        return Assessment(best.score, reasons, best.lead, best.stage, best.counted)
    return best


def _add_up(facts: list[Fact], plan: RiskPlan) -> Assessment:
    facts = sorted(facts, key=lambda fact: (fact.at, fact.id))
    seen: dict[str, list[Fact]] = {}
    for fact in facts:
        seen.setdefault(fact.rule, []).append(fact)
    worth = {rule: _worth(rule, found, plan) for rule, found in seen.items()}
    chosen: dict[str, str] = {}
    for rule in seen:
        group = _SAME_FACT.get(rule, rule)
        if group not in chosen or worth[rule] > worth[chosen[group]]:
            chosen[group] = rule
    lines = [_line(rule, seen[rule], worth[rule]) for rule in chosen.values()]
    lines.sort(key=lambda line: -line.points)
    lift = _lift([fact for rule in chosen.values() for fact in seen[rule]], worth)
    lead = lift[1] if lift else _leading(seen[lines[0].key])
    lines += [lift[0]] if lift else []
    lines += _adjust(facts, plan)
    total = sum(line.points for line in lines)
    limit = _limit(total, facts, plan)
    lines += [limit] if limit else []
    stage = max((fact.stage for fact in facts), key=_RANK.__getitem__)
    return Assessment(total + (limit.points if limit else 0), tuple(lines), lead, stage, tuple(facts))


def _brief(found: Iterable[Fact]) -> bool:
    """Visto por pouco tempo para ter certeza."""
    return all(fact.stage == "detection" and fact.rule in _CONFIRMABLE for fact in found)


def _worth(rule: str, found: list[Fact], plan: RiskPlan) -> int:
    weight = plan.weight(rule)
    return math.ceil(weight / 2) if _brief(found) else weight


def _leading(found: list[Fact]) -> Fact:
    """O primeiro entre os mais graves."""
    return max(found, key=lambda fact: (FLOORS[fact.level], -fact.at.timestamp()))


def _line(rule: str, found: list[Fact], points: int) -> Reason:
    places = [*dict.fromkeys(fact.place for fact in found if fact.place)]
    details: dict[str, Any] = {"places": places[:5], "times": len(found)}
    if _brief(found):
        details["brief"] = True
    return Reason(rule, points, details)


def _lift(facts: list[Fact], worth: dict[str, int]) -> tuple[Reason, Fact] | None:
    """O nível escolhido para a zona, a câmera ou o sensor é o mínimo: completa os pontos do mais grave."""
    raised = [fact for fact in facts if fact.rule not in _UNCHOSEN]
    if not raised:
        return None
    top = max(raised, key=lambda fact: (FLOORS[fact.level], worth[fact.rule], -fact.at.timestamp()))
    missing = FLOORS[top.level] - worth[top.rule]
    if missing <= 0:
        return None
    return Reason("level", missing, {"level": top.level, "place": top.place or top.camera}), top


def _adjust(facts: list[Fact], plan: RiskPlan) -> list[Reason]:
    """O que vale uma vez para o incidente inteiro."""
    lines = []
    cameras = {fact.camera_id: fact.camera for fact in facts if fact.camera_id and not fact.sensor}
    if len(cameras) > 1 and plan.settings.cameras:
        lines.append(Reason("cameras", plan.settings.cameras, {"names": [*cameras.values()][:10]}))
    people = theme_of(facts[0].rule) == "people"
    crowd = _together(facts) if people else 1
    if crowd > 1 and plan.settings.people:
        lines.append(Reason("people", plan.settings.people, {"count": crowd}))
    if cameras and plan.cameras:
        # Entre várias câmeras, vale a que mais preocupa.
        own = {camera_id: plan.cameras.get(str(camera_id), 0) for camera_id in cameras}
        camera_id = max(own, key=own.__getitem__)
        if own[camera_id]:
            lines.append(Reason("camera", own[camera_id], {"name": cameras[camera_id]}))
    if people:
        periods = [plan.period(fact.at) for fact in facts]
        # Um incidente que atravessa a mudança de horário fica com o momento mais preocupante.
        top = max(periods, key=lambda period: period.points if period else 0)
        if top and top.points:
            lines.append(Reason("period", top.points, {"name": top.name, "start": top.start, "end": top.end}))
    return lines


def _together(facts: list[Fact]) -> int:
    """Quantas pessoas diferentes ao mesmo tempo, no momento em que houve mais."""
    stays: dict[uuid.UUID, list[tuple[datetime, datetime]]] = {}
    for fact in facts:
        if fact.person and fact.kind == "person":
            stays.setdefault(fact.person, []).append((fact.started, fact.ended))
    moments = [start for periods in stays.values() for start, _ in periods]
    return max(
        (sum(any(a <= at <= b for a, b in periods) for periods in stays.values()) for at in moments), default=0
    )


def _limit(total: int, facts: list[Fact], plan: RiskPlan) -> Reason | None:
    if total >= FLOORS["critical"] and any(OCCURRENCES[fact.rule].experimental for fact in facts):
        proven = [fact for fact in facts if not OCCURRENCES[fact.rule].experimental]
        if not proven or _add_up(proven, plan).score < FLOORS["suspect"]:
            return Reason("experimental", FLOORS["critical"] - 1 - total, {})
    if total > 100:
        return Reason("most", 100 - total, {})
    if total < 0:
        return Reason("least", -total, {})
    return None
