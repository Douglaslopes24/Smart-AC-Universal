"""Segue, por exclusão, alguém que anda sozinho de uma câmera para outra.

Não compara rosto nem roupa. Alguém some de uma câmera e logo aparece alguém sozinho em outra: se ninguém mais foi
visto no último minuto, deve ser a mesma pessoa. Com mais gente no local não há como saber, e nada é ligado.
"""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field

from backend.behavior.ledger import Change, Finding, Ledger, Who
from backend.risk_engine.levels import Level

# Entre sumir de uma câmera e aparecer na outra. Quem sumiu há mais tempo foi embora.
_GAP = 60.0
# Sem ser visto por este tempo, saiu dali. O rastreador ainda o espera por mais alguns segundos.
_OUT_OF_SIGHT = 1.5
# Os relógios de duas câmeras não batem exatamente. Visto nas duas por mais do que isto, são duas pessoas.
_TOLERANCE = 0.5
# Quem está parado há tanto tempo é o porteiro na cadeira, ou um casaco confundido com gente.
_SETTLED = 120.0
# O rastreador leva alguns instantes para ter certeza de que há alguém. Mais do que isto, já estava lá.
_NEWCOMER = 5.0
# Por quanto tempo lembrar a que caminho cada um pertence.
_REMEMBER = 3600.0
_MAX_STOPS = 50


@dataclass(frozen=True, slots=True)
class Seen:
    """Alguém em uma câmera: quando apareceu, última vez à vista e há quantos segundos está parado."""

    id: str
    first: float
    last: float
    still: float = 0.0


@dataclass(slots=True)
class Trace:
    """De alguém visto no último minuto: em que câmera, desde quando e até quando."""

    camera: str
    first: float
    last: float


@dataclass(slots=True)
class Stop:
    camera: str
    at: float


@dataclass(slots=True)
class Journey:
    """O caminho de quem está sozinho no local. ``person`` é como ele é chamado na câmera em que está agora."""

    id: str
    person: str
    stops: list[Stop] = field(default_factory=list)


@dataclass(slots=True)
class Memory:
    traces: dict[str, Trace] = field(default_factory=dict)
    journey: Journey | None = None
    # De cada pessoa, o caminho a que pertence e quando foi vista.
    owners: dict[str, tuple[str, float]] = field(default_factory=dict)
    ledger: Ledger = field(default_factory=Ledger)


@dataclass(frozen=True, slots=True)
class Place:
    """O que se precisa saber de uma câmera em que alguém foi visto."""

    name: str
    level: Level = "attention"
    notify: bool = True
    # Falso quando ela não participa da contagem, ou estava fora do horário.
    counts: bool = True


class Journeys:
    def __init__(self, place: Callable[[str, float], Place | None]) -> None:
        """``place`` descreve uma câmera em um instante. ``None`` se ela não existe mais."""
        self.place = place
        self.memory = Memory()
        # A partir de quantas câmeras, e em quanto tempo, o passeio vira acontecimento.
        self.cameras = 3
        self.seconds = 600.0

    def of(self, person: str) -> str:
        """O caminho de que esta pessoa faz parte. Sozinha, é o dela mesma."""
        known = self.memory.owners.get(person)
        return known[0] if known else person

    def see(self, camera: str, at: float, people: Iterable[Seen]) -> list[Change]:
        """Uma imagem analisada. ``people`` são as pessoas da câmera, à vista ou perdidas há pouco."""
        memory = self.memory
        for seen in people:
            if at - seen.last > _OUT_OF_SIGHT:
                continue
            if seen.still >= _SETTLED:
                # Está ali, mas não é quem anda por aí. Quando se levantar, continua sendo ele mesmo.
                memory.traces.pop(seen.id, None)
                memory.owners[seen.id] = (self.of(seen.id), seen.last)
                continue
            if seen.id in memory.owners:
                memory.owners[seen.id] = (self.of(seen.id), seen.last)
            trace = memory.traces.get(seen.id)
            if trace is None:
                arrived = seen.first if seen.last - seen.first <= _NEWCOMER else seen.last
                memory.traces[seen.id] = Trace(camera, arrived, seen.last)
                continue
            if seen.last - trace.last > _OUT_OF_SIGHT:
                trace.first = seen.last
            trace.last = seen.last
        visible = [person for person, trace in memory.traces.items() if at - trace.last <= _OUT_OF_SIGHT]
        if len(visible) == 1:
            self._walk(visible[0])
        return self.check(at)

    def check(self, at: float) -> list[Change]:
        return self.memory.ledger.settle(self._found(at), at)

    def _walk(self, person: str) -> None:
        """Só esta pessoa está à vista."""
        memory = self.memory
        trace, journey = memory.traces[person], memory.journey
        if journey is None or journey.person != person:
            if journey is not None and self._continues(person, journey):
                del memory.traces[journey.person]
                journey.person = person
            else:
                journey = memory.journey = Journey(self.of(person), person)
        if not journey.stops or journey.stops[-1].camera != trace.camera:
            journey.stops = [*journey.stops[-_MAX_STOPS + 1 :], Stop(trace.camera, trace.first)]
        memory.owners[person] = (journey.id, trace.last)

    def _continues(self, person: str, journey: Journey) -> bool:
        """É quem acabou de sumir de outra câmera, porque não pode ser mais ninguém."""
        traces = self.memory.traces
        arrived = traces[person].first
        gone = [other for other, trace in traces.items() if other != person and arrived - trace.last <= _GAP]
        known = self.memory.owners.get(person)
        return (
            gone == [journey.person]
            and arrived - traces[journey.person].last >= -_TOLERANCE
            # Quem já era conhecido por outro caminho não pode ser este.
            and (known is None or known[0] == journey.id)
        )

    def _found(self, at: float) -> Iterator[tuple[Finding, Who]]:
        """Andou por várias câmeras e voltou a alguma. Só atravessar o local, como quem chega, não conta."""
        journey = self.memory.journey
        trace = self.memory.traces.get(journey.person) if journey else None
        if journey is None or trace is None or at - trace.last > _OUT_OF_SIGHT:
            return
        if len(journey.stops) <= self.cameras:
            return
        recent = [
            (stop, place)
            for stop in journey.stops if trace.last - stop.at <= self.seconds
            if (place := self.place(stop.camera, stop.at)) is not None and place.counts
        ]  # fmt: skip
        here = self.place(trace.camera, trace.last)
        different = {stop.camera for stop, _ in recent}
        if here is None or not here.counts or not self.cameras <= len(different) < len(recent):
            return
        first = recent[0][0].at
        details = {
            "cameras": [*dict.fromkeys(place.name for _, place in recent)], "limit": self.cameras,
            "seconds": round(recent[-1][0].at - first),
        }  # fmt: skip
        finding = Finding(
            "touring", first, trace.last, details, "suspicion", here.level, here.notify, mark=journey.id, once=True
        )
        yield finding, Who(journey.person, "person", first, None, trace.camera)

    def underway(self) -> Iterator[Change]:
        for key, entry in self.memory.ledger.entries.items():
            if entry.active:
                yield Change(key, "update", entry)

    def forget(self, at: float) -> None:
        """O caminho de quem foi embora não fica guardado."""
        memory = self.memory
        memory.owners = {person: known for person, known in memory.owners.items() if at - known[1] <= _REMEMBER}
        memory.traces = {person: trace for person, trace in memory.traces.items() if at - trace.last <= _GAP}
        if memory.journey and memory.journey.person not in memory.traces:
            memory.journey = None
        memory.ledger.forget(at)
