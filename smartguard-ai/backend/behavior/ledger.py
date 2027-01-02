"""Livro de ocorrências: transforma o que as regras veem a cada instante em acontecimentos com começo e fim.

Uma regra vê a mesma coisa várias vezes por segundo. Aqui isso vira um acontecimento só, que é atualizado enquanto
dura. Se a situação some e volta logo, continua sendo o mesmo.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Literal

from backend.behavior.catalog import Stage
from backend.behavior.policy import ZonePlan
from backend.risk_engine.levels import LEVELS, Level

_RANK: dict[Stage, int] = {"detection": 0, "suspicion": 1, "confirmed": 2}
# Sem ser vista por este tempo, a situação acabou. Voltando antes do segundo prazo, é a mesma.
_GRACE = 3.0
REARM = 60.0
# Um acontecimento longo é gravado de tempos em tempos, para uma queda não apagar a duração dele.
_SAVE_SECONDS = 15.0
_FORGET = 7200.0


@dataclass(frozen=True, slots=True)
class Finding:
    """O que uma regra vê neste instante."""

    rule: str
    # Desde quando vale e quando foi visto pela última vez.
    since: float
    until: float
    details: dict[str, Any]
    stage: Stage
    level: Level
    notify: bool = False
    zone: ZonePlan | None = None
    # Separa acontecimentos da mesma regra na mesma zona, como os dois lados de uma linha.
    mark: str = ""
    # Um só para cada marca, por mais que demore a voltar.
    once: bool = False

    @property
    def key(self) -> str:
        return f"{self.rule}:{self.zone.id if self.zone else ''}:{self.mark}"


@dataclass(frozen=True, slots=True)
class Who:
    """Quem ou o que estava em cena quando o acontecimento começou. Fogo, água e sensores não têm trajetória."""

    track: str | None
    kind: str
    since: float
    box: list[float] | None
    # Só para o que anda de uma câmera para outra: aquela em que o acontecimento começou.
    camera: str | None = None


@dataclass(slots=True)
class Occurrence:
    """Um acontecimento em andamento ou terminado há pouco."""

    rule: str
    who: Who
    # Qual vez é esta, para a mesma regra, zona e pessoa. Faz parte do identificador.
    number: int
    started: float
    occurred: float
    seen: float
    stage: Stage
    level: Level
    notify: bool
    details: dict[str, Any]
    zone_id: str | None = None
    zone_name: str | None = None
    zone_kind: str | None = None
    confirmed: float | None = None
    active: bool = True
    saved: float = 0.0


# Novo, mudou de estágio ou de nível, só atualizou números, acabou, ou voltou logo depois de acabar.
News = Literal["new", "stage", "update", "end", "back"]


@dataclass(frozen=True, slots=True)
class Change:
    key: str
    news: News
    occurrence: Occurrence


@dataclass(slots=True)
class Ledger:
    entries: dict[str, Occurrence] = field(default_factory=dict)

    def settle(self, findings: Iterable[tuple[Finding, Who]], at: float) -> list[Change]:
        """Compara o que vale agora com o que valia. Devolve só o que precisa ser gravado."""
        changes, present = [], set()
        for finding, who in findings:
            present.add(finding.key)
            entry = self.entries.get(finding.key)
            if entry is None or not (entry.active or finding.once or at - entry.seen <= REARM):
                changes.append(self._open(finding, who, at, entry.number + 1 if entry else 1))
            else:
                changes += self._continue(finding, entry, at)
        for key, entry in [*self.entries.items()]:
            if entry.active and key not in present and at - entry.seen > _GRACE:
                changes.append(self._close(key, entry))
        return changes

    def forget(self, at: float) -> bool:
        """Apaga o que terminou há muito tempo. Só para o livro da câmera: o de uma pessoa acaba com ela.

        Enquanto a pessoa está em cena, é preciso lembrar quantas vezes cada coisa já aconteceu.
        """
        old = [key for key, entry in self.entries.items() if not entry.active and at - entry.seen > _FORGET]
        for key in old:
            del self.entries[key]
        return bool(old)

    def finish(self) -> list[Change]:
        """Saiu de cena: nada mais está acontecendo."""
        return [self._close(key, entry) for key, entry in self.entries.items() if entry.active]

    def _open(self, finding: Finding, who: Who, at: float, number: int) -> Change:
        zone = finding.zone
        entry = self.entries[finding.key] = Occurrence(
            rule=finding.rule, who=who, number=number, started=min(finding.since, at), occurred=at,
            seen=finding.until, stage=finding.stage, level=finding.level, notify=finding.notify,
            details=finding.details, zone_id=zone.id if zone else None,
            zone_name=zone.name if zone else None, zone_kind=zone.kind if zone else None,
            confirmed=at if finding.stage == "confirmed" else None, saved=at,
        )  # fmt: skip
        return Change(finding.key, "new", entry)

    def _continue(self, finding: Finding, entry: Occurrence, at: float) -> list[Change]:
        news: News | None = None if entry.active else "back"
        entry.active, entry.seen, entry.details = True, finding.until, finding.details
        if _RANK[finding.stage] > _RANK[entry.stage]:
            entry.stage, news = finding.stage, "stage"
            if finding.stage == "confirmed":
                entry.confirmed = at
        if LEVELS.index(finding.level) > LEVELS.index(entry.level):
            entry.level, news = finding.level, "stage"
        if news is None and at - entry.saved >= _SAVE_SECONDS:
            news = "update"
        if news is None:
            return []
        entry.saved = at
        return [Change(finding.key, news, entry)]

    def _close(self, key: str, entry: Occurrence) -> Change:
        entry.active = False
        return Change(key, "end", entry)
