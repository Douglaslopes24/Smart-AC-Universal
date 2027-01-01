"""Uma câmera vista pelo motor de comportamento: recebe as posições, mantém os fatos e aplica as regras."""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from backend.behavior.facts import Passage, Presence, Subject
from backend.behavior.ledger import Change, Finding, Ledger, Who
from backend.behavior.measure import Measure
from backend.behavior.policy import CameraPlan, HourProfile, ZonePlan
from backend.behavior.rules import RULES, View, group_of
from backend.tracking.likeness import CHANCE, COMPATIBLE, SAME, alike
from backend.tracking.plane import Plane
from backend.zones.schedule import covered

# O rastreador perde quem passa atrás de algo. Um objeto novo no lugar de um que acabou de sumir é o mesmo.
_KEEP_STILL = 20.0
_KEEP_MOVING = 4.0
_SAME_PLACE = 1.2
_WALKING = 1.8
# Sem nenhuma mensagem por este tempo, a câmera parou e ninguém mais está à vista.
SILENCE = 20.0
_UNUSUAL_SECONDS = 2.0
# Zonas em que se contam as passagens de quem volta.
_COUNTED = ("watch", "access")
_MAX_PASSAGES = 300
# Quantas comparações valem a medida feita em laboratório, antes de a própria câmera mostrar outra coisa.
_TRUST = 30


@dataclass(frozen=True, slots=True)
class Visit:
    """Alguém em uma zona, para o histórico. Em uma linha, ``entered`` e ``left`` são o instante da passagem."""

    zone_id: str
    track: str
    kind: str
    since: float
    entered: float
    left: float
    active: bool
    side: Literal["ab", "ba"] | None = None


@dataclass(slots=True)
class Memory:
    """O estado de uma câmera que atravessa uma parada do serviço."""

    subjects: dict[str, Subject] = field(default_factory=dict)
    # Quem sumiu há pouco e pode ser reencontrado.
    lost: list[Subject] = field(default_factory=list)
    # O que é da câmera, e não de alguém em particular.
    ledger: Ledger = field(default_factory=Ledger)
    heard: float = 0.0
    # Passagens recentes por zona.
    passages: dict[str, list[Passage]] = field(default_factory=dict)
    # Pares de pessoas vistas ao mesmo tempo: quantos foram comparados e quantos tinham a roupa igual.
    compared: float = 0.0
    similar: float = 0.0


class CameraScene:
    def __init__(self, plan: CameraPlan, clock: Callable[[float], datetime], memory: Memory | None = None) -> None:
        """``clock`` converte segundos no relógio do local."""
        self.plan = plan
        self.clock = clock
        self.memory = memory or Memory()
        self.profile = HourProfile()
        self._minute = -1
        self._zones: tuple[ZonePlan, ...] = ()
        self._open = False
        self._measure = Measure()

    def replace(self, plan: CameraPlan) -> None:
        self.plan, self._minute = plan, -1

    # ------------------------------------------------------------ mensagens

    def hear(self, message: dict[str, Any], looks: dict[str, str] | None = None) -> Iterator[Change | Visit]:
        """Uma imagem analisada. ``looks`` traz as cores da roupa de quem foi bem visto."""
        at, memory = message["at"] / 1000, self.memory
        if at < memory.heard - 1:
            # O relógio do computador voltou: os tempos medidos deixaram de fazer sentido.
            yield from self.silence()
            memory.lost.clear()
        elif at - memory.heard > SILENCE:
            yield from self.silence()
        memory.heard = at
        plane = message.get("plane")
        measure = self._measure = Measure(message.get("aspect") or 16 / 9, Plane(*plane) if plane else Plane())
        zones, is_open = self._now(at)
        present: set[str] = set()
        shared: list[tuple[Finding, Who]] = []
        for track in message["tracks"]:
            group = group_of(track["kind"])
            if group is None:
                continue
            mine = tuple(zone for zone in zones if group in zone.groups)
            subject, arrival = self._subject(track, group, at, measure, (looks or {}).get(track["id"]))
            present.add(subject.id)
            subject.seen = at
            if arrival == "back":
                yield from self._visits(subject, active=True)
            if track["seen"]:
                yield from self._follow(subject, track, at, measure, mine, new=arrival == "new")
            company = [
                item.look for item in memory.subjects.values()
                if item is not subject and item.look and item.group == "person"
            ]  # fmt: skip
            view = View(
                self.plan, mine, measure, at, is_open and self.plan.enabled,
                memory.passages, company, self._chance(),
            )  # fmt: skip
            found = [(finding, subject.who) for rule in RULES for finding in rule(subject, view)]
            yield from subject.ledger.settle(found, at)
            shared += [(finding, subject.who) for finding in self._camera_rules(subject, view)]
        yield from memory.ledger.settle(shared, at)
        for subject_id in [*memory.subjects]:
            if subject_id not in present:
                yield from self._leave(memory.subjects.pop(subject_id))
        if not memory.subjects:
            yield from memory.ledger.finish()
        self.forget(at)

    def silence(self) -> Iterator[Change | Visit]:
        """A câmera parou de mandar notícias: encerra tudo no último instante visto."""
        for subject in self.memory.subjects.values():
            yield from self._leave(subject)
        self.memory.subjects.clear()
        yield from self.memory.ledger.finish()

    def underway(self) -> Iterator[Change | Visit]:
        """O que está acontecendo agora, para quem acabou de voltar saber o que continua."""
        for subject in self.memory.subjects.values():
            yield from self._visits(subject, active=True)
        for ledger in (self.memory.ledger, *(subject.ledger for subject in self.memory.subjects.values())):
            for key, entry in ledger.entries.items():
                if entry.active:
                    yield Change(key, "update", entry)

    # ------------------------------------------------------------ quem está em cena

    def _now(self, at: float) -> tuple[tuple[ZonePlan, ...], bool]:
        """Zonas que valem agora. Os horários são conferidos uma vez por minuto."""
        minute = int(at // 60)
        if minute != self._minute:
            moment, self._minute = self.clock(at), minute
            self._zones = tuple(zone for zone in self.plan.zones if covered(zone.schedules, moment))
            self._open = covered(self.plan.schedules, moment)
        return self._zones, self._open

    def _subject(
        self, track: dict[str, Any], group: str, at: float, measure: Measure, look: str | None
    ) -> tuple[Subject, Literal["same", "new", "back"]]:
        memory = self.memory
        for subject in memory.subjects.values():
            if subject.track == track["id"]:
                subject.look = look or subject.look
                return subject, "same"
        newcomer = Subject.arrive(track, group, at)
        newcomer.look = look
        again = self._same_as_before(newcomer, measure)
        if again is not None:
            memory.lost.remove(again)
            again.track, again.number, again.kind = newcomer.track, newcomer.number, newcomer.kind
            again.look = newcomer.look or again.look
            newcomer = again
        memory.subjects[newcomer.id] = newcomer
        return newcomer, "new" if again is None else "back"

    def _same_as_before(self, newcomer: Subject, measure: Measure) -> Subject | None:
        """Alguém que sumiu há pouco e reapareceu onde estaria, com a mesma roupa.

        Com mais de um candidato, não arrisca. Sem ver a roupa, também não, se houver outra pessoa em cena: no meio
        de muita gente, quase sempre é outra pessoa que apareceu no lugar.
        """
        company = any(item.group == newcomer.group for item in self.memory.subjects.values())
        found = []
        for subject in self.memory.lost:
            if subject.track == newcomer.track:
                return subject
            gap = newcomer.since - subject.spot.at
            if subject.group != newcomer.group or gap < 0:
                continue
            if newcomer.group == "person":
                if newcomer.look and subject.look:
                    if alike(newcomer.look, subject.look) < COMPATIBLE:
                        continue
                elif company:
                    continue
            apart = measure.meters(subject.spot, newcomer.spot, newcomer.kind)
            still = subject.still >= 3
            if (still and gap <= _KEEP_STILL and apart <= _SAME_PLACE) or (
                not still and gap <= _KEEP_MOVING and apart <= _SAME_PLACE + _WALKING * gap
            ):
                found.append(subject)
        return found[0] if len(found) == 1 else None

    def _follow(
        self, subject: Subject, track: dict[str, Any], at: float, measure: Measure, zones: Iterable[ZonePlan],
        *, new: bool,
    ) -> Iterator[Visit]:  # fmt: skip
        before = subject.spot
        if not new:
            before = subject.move(track, at, measure)
        active = set()
        for zone in zones:
            active.add(zone.id)
            if zone.kind == "line":
                crossing = subject.cross(zone, before, measure)
                if crossing:
                    yield Visit(
                        zone.id, subject.track, subject.kind, subject.since, crossing.at, crossing.at, False,
                        crossing.side,
                    )  # fmt: skip
            elif subject.enter(zone, measure):
                yield self._visit(subject, zone.id, subject.zones[zone.id], active=True)
        for zone_id, presence in [*subject.zones.items()]:
            started = presence.entered
            passage, track = subject.passage(zone_id, measure) if started is not None else None, presence.track
            if zone_id not in active:
                # Saiu do horário, foi editada ou apagada.
                del subject.zones[zone_id]
                left: float | None = presence.seen
            else:
                left = subject.gone_from(zone_id, at)
            if passage is not None and left is not None:
                self._remember(subject, zone_id, passage)
                yield Visit(zone_id, track, subject.kind, subject.since, passage.entered, left, False)

    def _visits(self, subject: Subject, *, active: bool) -> Iterator[Visit]:
        for zone_id, presence in subject.zones.items():
            if presence.entered is not None:
                yield self._visit(subject, zone_id, presence, active=active)

    def _visit(self, subject: Subject, zone_id: str, presence: Presence, *, active: bool) -> Visit:
        assert presence.entered is not None
        return Visit(
            zone_id, presence.track, subject.kind, subject.since, presence.entered, presence.seen, active
        )  # fmt: skip

    def _leave(self, subject: Subject) -> Iterator[Change | Visit]:
        yield from self._visits(subject, active=False)
        for zone_id, presence in subject.zones.items():
            if presence.entered is not None:
                self._remember(subject, zone_id, subject.passage(zone_id, self._measure))
        yield from subject.ledger.finish()
        self._compare(subject)
        self.memory.lost.append(subject)

    # ------------------------------------------------------------ passagens

    def _remember(self, subject: Subject, zone_id: str, passage: Passage) -> None:
        zone = next((zone for zone in self.plan.zones if zone.id == zone_id), None)
        if subject.group != "person" or zone is None or zone.kind not in _COUNTED:
            return
        # A mesma estada termina de novo quando alguém some por um instante e volta.
        known = [
            item for item in self.memory.passages.get(zone_id, ())
            if (item.subject, item.entered) != (passage.subject, passage.entered)
        ]  # fmt: skip
        self.memory.passages[zone_id] = sorted([*known, passage], key=lambda item: item.entered)[-_MAX_PASSAGES:]

    def forget(self, at: float) -> bool:
        """Nada que lembre a roupa de alguém fica além do tempo configurado, nem com a câmera vazia.

        Verdadeiro quando havia o que esquecer.
        """
        memory = self.memory
        lost = [item for item in memory.lost if at - item.seen <= _KEEP_STILL]
        changed = len(lost) < len(memory.lost)
        memory.lost = lost
        oldest = at - self.plan.repeated_seconds
        for zone_id, known in [*memory.passages.items()]:
            recent = [item for item in known if item.left >= oldest]
            if len(recent) == len(known):
                continue
            changed = True
            if recent:
                memory.passages[zone_id] = recent
            else:
                del memory.passages[zone_id]
        return memory.ledger.forget(at) or changed

    def _compare(self, subject: Subject) -> None:
        """Quem está em cena ao mesmo tempo é gente diferente: mostra quanto as roupas se parecem por aqui."""
        memory = self.memory
        for other in memory.subjects.values() if subject.look else ():
            if other is not subject and other.group == "person" and other.look:
                memory.compared += 1
                memory.similar += alike(subject.look, other.look) >= SAME  # type: ignore[arg-type]
        if memory.compared > 10 * _TRUST:
            memory.compared, memory.similar = memory.compared / 2, memory.similar / 2

    def _chance(self) -> float:
        return (self.memory.similar + CHANCE * _TRUST) / (self.memory.compared + _TRUST)

    # ------------------------------------------------------------ a câmera inteira

    def _camera_rules(self, subject: Subject, view: View) -> Iterator[Finding]:
        """O que vale uma vez para a câmera, e não uma vez para cada pessoa."""
        if subject.group != "person" or not view.open or "unusual" in self.plan.off:
            return
        moment = self.clock(view.at)
        rare = self.profile.rare(moment)
        if rare and view.at - subject.since >= _UNUSUAL_SECONDS:
            details = {"hour": moment.hour, "busy": rare[0], "days": rare[1]}
            yield Finding(
                "unusual", subject.since, subject.spot.at, details, "suspicion", self.plan.level, self.plan.notify,
                mark=f"{moment:%Y%m%d%H}", once=True,
            )  # fmt: skip
