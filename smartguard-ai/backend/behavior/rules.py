"""As regras. Cada uma lê os fatos de alguém em cena e diz o que vê, com os números que explicam o motivo.

Uma regra não decide se o acontecimento é novo nem se alguém deve ser avisado: isso é do livro de ocorrências e da
zona. Nenhuma julga a aparência de ninguém: só conta o que foi feito. A única que olha a roupa é a de passagens
repetidas, para saber se quem passa agora é parecido com quem passou há pouco.
"""

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

from backend.behavior.catalog import Stage
from backend.behavior.facts import DIRECTION_BODIES, LEFT_METERS, Passage, Presence, Subject
from backend.behavior.ledger import Finding
from backend.behavior.measure import Measure
from backend.behavior.policy import CameraPlan, ZonePlan
from backend.detection.catalog import KINDS
from backend.risk_engine.levels import LEVELS, Level
from backend.tracking.likeness import CHANCE, SAME, alike, by_chance, plain
from backend.zones.geometry import inside

WHEELS = ("vehicle", "motorcycle")
# Uma corrida precisa durar. Um salto na posição estimada não é corrida.
_RUN_SECONDS = 1.5
# Uma passagem pela linha continua em observação por este tempo, à espera da confirmação.
_CROSSING_SECONDS = 10.0
# Repetições mais espaçadas do que isto não são o mesmo comportamento.
_PACING_WINDOW = 300.0
_APPROACH_WINDOW = 900.0
_ROAMING_WINDOW = 600.0
# Entrada e saída são o caminho normal de quem chega e vai embora.
_ROAMING_KINDS = ("protected", "watch", "access", "dwell")
_PARKED_SECONDS = 3.0
# Subir de um lado e descer do outro são um acontecimento só.
_CLIMBED_SECONDS = 10.0
# Duas passagens são separadas por pelo menos isto. Menos é a mesma, interrompida por um poste.
_BETWEEN_PASSES = 10.0
# Em rua movimentada sempre há alguém de roupa parecida. Só vale o que o acaso explicaria em 2% dos casos, e em
# menos ainda quando há muita gente passando: quanto mais comparações, mais coincidências.
_LUCK = 0.02
_QUIET_STREET = 5
# Quantas pessoas a medida geral da câmera vale, perto do que se vê em volta desta pessoa.
_TRUST = 10
_SHOWN_PASSES = 12


@dataclass(frozen=True, slots=True)
class View:
    """O que uma regra pode consultar além da própria pessoa."""

    camera: CameraPlan
    # Zonas que valem neste horário e interessam a este tipo de objeto.
    zones: tuple[ZonePlan, ...]
    measure: Measure
    at: float
    # A câmera inteira está no horário de observação.
    open: bool = True
    # Passagens recentes por zona, roupa dos outros em cena agora e quanto gente diferente se parece nesta câmera.
    passages: Mapping[str, Sequence[Passage]] = field(default_factory=dict)
    company: Sequence[str] = ()
    chance: float = CHANCE


Rule = Callable[[Subject, View], Iterator[Finding]]


def _in(zone: ZonePlan, rule: str, since: float, until: float, stage: Stage, details: dict[str, Any], *,
        mark: str = "", level: Level | None = None) -> Finding:  # fmt: skip
    return Finding(rule, since, until, details, stage, level or zone.level, zone.notify, zone, mark)


def _milder(level: Level) -> Level:
    return LEVELS[max(0, LEVELS.index(level) - 1)]


def _stays(subject: Subject, view: View, *kinds: str) -> Iterator[tuple[ZonePlan, Presence, float]]:
    for zone in view.zones:
        if zone.kind in kinds and (presence := subject.present(zone)) is not None:
            assert presence.entered is not None
            yield zone, presence, presence.entered


def intrusion(subject: Subject, view: View) -> Iterator[Finding]:
    """Está dentro de uma zona protegida. Quem veio pela zona de entrada preocupa um pouco menos."""
    entrances = any(zone.kind == "entry" for zone in view.zones)
    for zone, presence, entered in _stays(subject, view, "protected"):
        seconds = presence.seen - entered
        details: dict[str, Any] = {"seconds": round(seconds)}
        if entrances:
            details["entry"] = subject.came_by
        level = _milder(zone.level) if subject.came_by else zone.level
        stage: Stage = "confirmed" if seconds >= zone.tuning.confirm else "detection"
        yield _in(zone, "intrusion", entered, presence.seen, stage, details, level=level)


def crossing(subject: Subject, view: View) -> Iterator[Finding]:
    """Passou por uma linha para um lado que não é o permitido."""
    for zone in view.zones:
        state = subject.lines.get(zone.id)
        last = state.last if state else None
        if last is None or last.side == zone.side or view.at - last.at > _CROSSING_SECONDS:
            continue
        now = subject.spot.at
        stage: Stage = "confirmed" if now - last.at >= zone.tuning.confirm else "detection"
        details = {"side": last.side, "seconds": round(now - last.at)}
        yield _in(zone, "crossing", last.at, now, stage, details, mark=last.side)


def wrong_way(subject: Subject, view: View) -> Iterator[Finding]:
    """Andou dentro da zona contra a seta desenhada nela, ou entrou pela saída."""
    for zone in view.zones:
        if zone.kind != "exit" or zone.heading is not None or subject.present(zone):
            continue
        start, spot = subject.start, subject.spot
        if not inside((start.x, start.y), zone.points) or inside((spot.x, spot.y), zone.points):
            continue
        if subject.away_from(zone, view.measure) >= LEFT_METERS:
            yield _in(zone, "wrong_way", subject.since, spot.at, "detection", {"exit": True})
    for zone, presence, entered in _stays(subject, view, "protected", "watch", "access", "dwell", "entry", "exit"):
        if zone.heading is None or view.measure.bodies(presence.origin, subject.spot) < DIRECTION_BODIES:
            continue
        off = _turned(view.measure.direction(presence.origin, subject.spot), zone.heading)
        if off >= zone.tuning.tolerance:
            stage: Stage = "confirmed" if presence.seen - entered >= zone.tuning.confirm else "detection"
            yield _in(zone, "wrong_way", entered, presence.seen, stage, {"angle": round(off)})


def running(subject: Subject, view: View) -> Iterator[Finding]:
    if subject.group != "person":
        return
    # Enquanto o chão não é conhecido, a velocidade é mais incerta e o limite sobe.
    base = view.camera.running_speed * (1 if view.measure.plane.ready else 1.25)
    for zone, _, _ in _stays(subject, view, "protected"):
        limit = base * zone.tuning.fast
        speed, start = subject.sprint(limit)
        now = subject.spot
        seconds = now.at - start.at
        # Quem some atrás de um muro baixo encolhe na imagem e parece disparar. Sem sair do lugar, não é corrida.
        if seconds >= _RUN_SECONDS and view.measure.meters(start, now) >= 0.7 * limit * seconds:
            details = {"speed": round(speed, 1), "limit": round(limit, 1), "seconds": round(seconds, 1)}
            yield _in(zone, "running", start.at, now.at, "suspicion", details)


def dwelling(subject: Subject, view: View) -> Iterator[Finding]:
    """Ficou em uma zona além do tempo máximo dela."""
    names = {"protected": "restricted_dwell", "access": "access_dwell"}
    for zone, presence, entered in _stays(subject, view, "protected", "watch", "access", "dwell", "entry", "exit"):
        seconds = presence.seen - entered
        if zone.max_seconds is not None and seconds >= zone.max_seconds:
            details = {"seconds": round(seconds), "limit": zone.max_seconds}
            yield _in(zone, names.get(zone.kind, "dwell"), entered, presence.seen, "suspicion", details)


def standing(subject: Subject, view: View) -> Iterator[Finding]:
    """Parado no mesmo lugar, em qualquer ponto da imagem. Zona com limite próprio responde por quem está nela."""
    if subject.group != "person" or not view.open or "standing" in view.camera.off:
        return
    limit = view.camera.standing_seconds
    if subject.still < limit:
        return
    if any(zone.max_seconds is not None and subject.present(zone) for zone in view.zones):
        return
    details = {"seconds": round(subject.still), "limit": limit}
    yield _anywhere(subject, view, "standing", subject.anchor.at, details)


def pacing(subject: Subject, view: View) -> Iterator[Finding]:
    if subject.group != "person" or not view.open or "pacing" in view.camera.off:
        return
    turns = [turn for turn in subject.legs.turns if view.at - turn <= _PACING_WINDOW]
    # Depois da última volta, o comportamento ainda vale por um tempo: a pessoa está no meio do trecho seguinte.
    if len(turns) >= view.camera.pacing_turns and view.at - turns[-1] <= 20:
        seconds = round(turns[-1] - turns[0])
        details = {"turns": len(turns), "limit": view.camera.pacing_turns, "seconds": seconds}
        yield _anywhere(subject, view, "pacing", turns[0], details)


def approaches(subject: Subject, view: View) -> Iterator[Finding]:
    """Chegou perto do mesmo lugar e se afastou várias vezes."""
    for zone, presence, _ in _stays(subject, view, "access", "protected"):
        limit = max(2, view.camera.approaches + zone.tuning.repeats)
        times = [moment for moment in presence.visits if view.at - moment <= _APPROACH_WINDOW]
        if len(times) >= limit:
            details = {"count": len(times), "limit": limit, "seconds": round(times[-1] - times[0])}
            yield _in(zone, "approaches", times[0], presence.seen, "suspicion", details)


def repeated(subject: Subject, view: View) -> Iterator[Finding]:
    """Passou de novo por onde alguém de roupa parecida já passou há pouco. Pode não ser a mesma pessoa."""
    if subject.group != "person" or "repeated" in view.camera.off:
        return
    for zone, presence, entered in _stays(subject, view, "watch", "access"):
        recent = [
            item
            for item in view.passages.get(zone.id, ())
            if entered - item.entered <= view.camera.repeated_seconds
        ]
        before: list[Passage] = []
        for item in recent:
            # Quem está na zona ao mesmo tempo é outra pessoa, por mais parecida que seja a roupa.
            apart = item.entered - before[-1].left >= _BETWEEN_PASSES if before else True
            if apart and entered - item.left >= _BETWEEN_PASSES and _returned(item, subject, zone):
                before.append(item)
        limit = max(2, view.camera.repeated + zone.tuning.repeats)
        sure = sum(item.subject == subject.id for item in before)
        strangers = len(recent) - len(before)
        luck = by_chance(_commonness(subject, before, recent, view) * strangers, len(before) - sure)
        doubtful = luck > _LUCK / max(1, strangers / _QUIET_STREET)
        if len(before) + 1 < limit or (sure + 1 < limit and doubtful):
            continue
        times = [*(item.entered for item in before), entered]
        ways = [item.way for item in before] + [subject.passage(zone.id, view.measure).way]
        details = {
            "count": len(times), "limit": limit, "seconds": round(entered - times[0]),
            "interval": round((entered - times[0]) / (len(times) - 1)), "way": _pattern(ways),
            "in_sight": sure == len(before),
            "passes": [[item.subject, round(item.entered * 1000)] for item in before[-_SHOWN_PASSES:]],
        }  # fmt: skip
        yield _in(zone, "repeated", times[0], presence.seen, "suspicion", details)


def _returned(item: Passage, subject: Subject, zone: ZonePlan) -> bool:
    if item.subject == subject.id:
        # Quem não saiu de vista e volta a uma zona de acesso é assunto da regra de aproximações.
        return zone.kind == "watch"
    return item.look is not None and subject.look is not None and alike(item.look, subject.look) >= SAME


def _commonness(subject: Subject, before: Sequence[Passage], recent: Sequence[Passage], view: View) -> float:
    """Parte das pessoas daqui com roupa igual à desta. Em um lugar onde todos usam preto, preto não diz nada.

    A medida vem de quem certamente é outra pessoa: os que estavam em cena junto com ela ou com as passagens dela.
    """
    others = [
        item.look for item in recent
        if item not in before and any(item.entered < own.left and own.entered < item.left for own in before)
    ]  # fmt: skip
    known = [look for look in (*others, *view.company) if look is not None]
    if subject.look is None:
        return view.chance
    twins = sum(alike(look, subject.look) >= SAME for look in known)
    # Roupa lisa em preto, cinza ou branco é mais comum do que a média, e a colorida, bem menos.
    chance = view.chance * (0.3 + 2.9 * max(0.0, plain(subject.look) - 0.25))
    return (twins + chance * _TRUST) / (len(known) + _TRUST)


def _turned(a: float, b: float) -> float:
    """Diferença entre duas direções, de 0 a 180 graus."""
    return abs((a - b + 180) % 360 - 180)


def _pattern(ways: Sequence[float | None]) -> str | None:
    """``same`` quando passa sempre para o mesmo lado, ``back`` quando vai e volta."""
    known = [way for way in ways if way is not None]
    turns = [_turned(a, b) for a, b in pairwise(known)]
    if len(known) < len(ways) or not turns:
        return None
    return "same" if max(turns) <= 60 else "back" if min(turns) >= 120 else None


def roaming(subject: Subject, view: View) -> Iterator[Finding]:
    """Andou por várias zonas e voltou a alguma. Só atravessar o lugar, uma zona depois da outra, não conta."""
    if subject.group != "person" or not view.open or "roaming" in view.camera.off:
        return
    visits = sorted(
        (moment, zone.name)
        for zone in view.zones
        if zone.kind in _ROAMING_KINDS and zone.id in subject.zones
        for moment in subject.zones[zone.id].visits
        if view.at - moment <= _ROAMING_WINDOW
    )
    areas = [*dict.fromkeys(name for _, name in visits)]
    if len(areas) >= view.camera.areas and len(visits) > len(areas):
        first, last = visits[0][0], visits[-1][0]
        details = {"areas": areas, "limit": view.camera.areas, "seconds": round(last - first)}
        yield _anywhere(subject, view, "roaming", first, details)


def climbing(subject: Subject, view: View) -> Iterator[Finding]:
    """Subiu ou desceu no mesmo lugar, como quem passa por cima de um muro. Experimental: ver ``Behavior``."""
    climb = subject.climb
    if subject.group != "person" or not view.open or "climbing" in view.camera.off:
        return
    if climb.at is not None and view.at - climb.at <= _CLIMBED_SECONDS:
        details = {"meters": round(climb.meters, 1), "way": climb.way}
        level = LEVELS[min(LEVELS.index("suspect"), LEVELS.index(view.camera.level) + 1)]
        yield Finding("climbing", climb.since, climb.at, details, "suspicion", level, view.camera.notify)


def vehicle(subject: Subject, view: View) -> Iterator[Finding]:
    """Veículo que chegou e parou. O que já estava estacionado quando a câmera ligou não chegou a lugar nenhum."""
    if subject.group not in WHEELS or not subject.moved:
        return
    for zone, _, entered in _stays(subject, view, "access", "watch", "dwell"):
        if subject.still >= _PARKED_SECONDS:
            yield _in(zone, "vehicle", entered, subject.spot.at, "detection", {"seconds": round(subject.still)})


def _anywhere(subject: Subject, view: View, rule: str, since: float, details: dict[str, Any]) -> Finding:
    return Finding(rule, since, subject.spot.at, details, "suspicion", view.camera.level, view.camera.notify)


RULES: tuple[Rule, ...] = (
    intrusion, crossing, wrong_way, running, dwelling, standing, pacing, approaches, repeated, roaming, vehicle,
    climbing,
)  # fmt: skip


def group_of(kind: str) -> str | None:
    known = KINDS.get(kind)
    return known.group if known else None
