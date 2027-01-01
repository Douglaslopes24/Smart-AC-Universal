"""O motor de comportamento diante de gente que faz o que cada regra procura, e de gente que só se parece."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from itertools import pairwise

import pytest
from pydantic import TypeAdapter

from backend.behavior.policy import HourProfile
from backend.behavior.scene import Memory
from backend.zones.schedule import Schedule
from tests.test_climbing import over_the_wall
from tests.walkers import START, Stage, Walker, area, square, walk

GARDEN = square("protected", 0, 12, level="suspect", name="Jardim")
WIDE_GARDEN = square("protected", 0, 12, size=12, level="suspect", name="Jardim")
GATE = square("access", 0, 12, size=3, max_seconds=30, name="Portão")
WALL = area("line", (-8, 12), (8, 12), level="suspect", name="Muro")
# A seta aponta para a direita da imagem.
LANE = square("watch", 0, 12, size=6, heading=0, name="Rampa")
AREAS = tuple(
    square("watch", side, 12, size=3, name=name) for side, name in ((-5, "Lado"), (0, "Frente"), (5, "Fundos"))
)
GARAGE = square("access", 0, 12, groups=frozenset({"vehicle"}), name="Garagem")
DOORSTEP = replace(
    square("access", 0, 10, name="Porta", max_seconds=30), points=((0.2, 0.7), (0.8, 0.7), (0.8, 1.0), (0.2, 1.0))
)
SIDEWALK = square("watch", 0, 12, size=6, name="Calçada")
NIGHT = (Schedule(start="22:00", end="06:00"),)
RED, BLUE, GREEN = "vermelho e jeans", "azul e branco", "verde e preto"
FAST = 4.0


def car(*stops, **options) -> Walker:
    return walk(*stops, kind="car", tall=1.5, **options)


@dataclass
class Play:
    name: str
    stage: Callable[[], Stage]
    people: list[Walker]
    # Regras dos acontecimentos novos. Vazio: nada pode ser dito.
    expected: list[str]


def passes(*clothes: str | None, way: int = 1, after: float = 0) -> list[Walker]:
    """Uma pessoa por minuto atravessa a calçada."""
    return [
        walk((-7 * way, 12), (7 * way, 12), start=after + 60 * minute, wears=wears)
        for minute, wears in enumerate(clothes)
    ]


def play(name: str, *zones, people, expected=(), **options) -> Play:
    return Play(name, lambda: Stage(*zones, **options), people, list(expected))


PLAYS = [
    # Entrada em área protegida.
    play("entra no jardim e fica", GARDEN, people=[walk((-7, 12), (0, 12), 10)], expected=["intrusion"]),
    play("passa na frente do jardim", GARDEN, people=[walk((-7, 8.5), (7, 8.5))]),
    play("passa atrás do jardim", GARDEN, people=[walk((-7, 16), (7, 16))]),
    play("pisa na borda por um instante", GARDEN, people=[walk((-7, 9), (0, 10.1), (7, 9))]),
    play("animal no jardim", GARDEN, people=[walk((-7, 12), (0, 12), 10, kind="dog", tall=0.55)]),
    play("jardim fora do horário", replace(GARDEN, schedules=NIGHT), people=[walk((-7, 12), (0, 12), 10)]),
    # Com a câmera em cima da porta, quem para diante dela fica com os pés fora da imagem.
    play(
        "para na porta, colado na câmera", DOORSTEP, people=[walk((0, 9), (0, 2.6), 40, (0, 9))],
        expected=["access_dwell"],
    ),
    play("passa colado na câmera", DOORSTEP, people=[walk((0, 9), (0, 2.6), 3, (0, 9))]),
    # Só metade do corpo aparece atrás de um carro ou de uma mureta: a caixa termina onde as pernas somem.
    play(
        "passa em frente ao jardim, atrás de um carro", GARDEN,
        people=[walk((-7, 8.5), (7, 8.5), legless=[(3, 8, 0.45)])],
    ),
    play(
        "para no jardim, atrás de um carro", GARDEN,
        people=[walk((-7, 12), (0, 12), 75, legless=[(10, 80, 0.5)])], expected=["intrusion"],
    ),
    play("anda junto do muro, atrás de um carro", WALL, people=[walk((-7, 10), (7, 10), legless=[(3, 8, 0.5)])]),
    play(
        "se abaixa diante do portão", GATE,
        people=[walk((-7, 12), (0, 12), 45, legless=(), crouched=[(8, 45, 0.45)])], expected=["access_dwell"],
    ),
    play(
        "duas pessoas no jardim", GARDEN, people=[walk((-7, 12), (0, 12), 9), walk((7, 13), (1, 13), 12)],
        expected=["intrusion", "intrusion"],
    ),
    # Linha virtual.
    play("cruza o muro", WALL, people=[walk((0, 17), (0, 8))], expected=["crossing"]),
    play("vai até o muro e volta", WALL, people=[walk((0, 17), (0, 12.6), 5, (0, 17))]),
    play("fica parado em cima da linha", WALL, people=[walk((-4, 12), (-3.9, 12), 60)]),
    play("anda ao lado do muro", WALL, people=[walk((-7, 13), (7, 13))]),
    play("cruza para o lado permitido", replace(WALL, side="ab"), people=[walk((0, 17), (0, 8))]),
    play("pula o muro e fica colado nele", WALL, people=[walk((0, 17), (0, 11.4), 20)], expected=["crossing"]),
    play("cruza e volta", WALL, people=[walk((0, 17), (0, 8), 3, (0, 17))], expected=["crossing", "crossing"]),
    # Direção permitida.
    play("anda contra a seta", LANE, people=[walk((7, 12), (-7, 12))], expected=["wrong_way"]),
    play("anda a favor da seta", LANE, people=[walk((-7, 12), (7, 12))]),
    play("atravessa a seta de lado", LANE, people=[walk((0, 18), (0, 7))]),
    play("entra pela saída", square("exit", -6, 12), people=[walk((-6, 12), (4, 12))], expected=["wrong_way"]),
    play("sai pela saída", square("exit", -6, 12), people=[walk((4, 12), (-6, 12))]),
    # Corrida.
    play(
        "corre no jardim", WIDE_GARDEN, people=[walk((-7, 12), (7, 12), speed=FAST)],
        expected=["intrusion", "running"],
    ),
    play("anda depressa", WIDE_GARDEN, people=[walk((-7, 12), (7, 12), speed=1.9)], expected=["intrusion"]),
    play("corre fora do jardim", GARDEN, people=[walk((-7, 7), (7, 7), speed=FAST)]),
    # Permanência.
    play("fica diante do portão", GATE, people=[walk((-7, 12), (0, 12), 40)], expected=["access_dwell"]),
    play("para um pouco no portão", GATE, people=[walk((-7, 12), (0, 12), 20, (7, 12))]),
    play(
        "fica demais no jardim", replace(GARDEN, max_seconds=60), people=[walk((-7, 12), (0, 12), 75)],
        expected=["intrusion", "restricted_dwell"],
    ),
    play(
        "fica demais na varanda", square("dwell", 0, 12, max_seconds=30), people=[walk((-7, 12), (0, 12), 40)],
        expected=["dwell"],
    ),
    play(
        "passeia dentro da zona além do limite", square("watch", 0, 12, 8, max_seconds=15),
        people=[walk((-7, 12), (-2, 12), (3, 14), (2, 10), (-3, 11), (9, 12))], expected=["dwell"],
    ),
    play(
        "parado muito tempo", people=[walk((-7, 12), (0, 12), 80)], expected=["standing"], standing_seconds=60
    ),
    play("duas paradas curtas", people=[walk((-7, 12), (0, 12), 40, (5, 12), 40)], standing_seconds=60),
    play(
        "parado, mas a zona tem limite próprio", replace(GATE, max_seconds=300), standing_seconds=60,
        people=[walk((-7, 12), (0, 12), 120)],
    ),
    play("parado fora do horário", people=[walk((0, 12), 120)], standing_seconds=60, schedules=NIGHT),
    play("carro parado", people=[car((0, 12), 200)], standing_seconds=60),
    # Movimento repetitivo.
    play("anda de um lado para o outro", people=[walk(*[(-3, 12), (3, 12)] * 4)], expected=["pacing"]),
    play("atravessa andando", people=[walk((-7, 12), (7, 12))]),
    play("vai até a porta e volta", people=[walk((-7, 12), (0, 12), 10, (-7, 12))]),
    play("vai, volta e segue", people=[walk((-7, 12), (5, 12), (-5, 12), (7, 12))]),
    play(
        "chega perto do portão três vezes", GATE, expected=["approaches"], pacing_turns=6,
        people=[walk((-7, 12), (0, 12), 3, (-6, 12), 8, (0, 12), 3, (-6, 12), 8, (0, 12), 3, (7, 12))],
    ),
    play(
        "chega perto do portão duas vezes", GATE,
        people=[walk((-7, 12), (0, 12), 3, (-6, 12), 8, (0, 12), 3, (7, 12))],
    ),
    play("para na beira do portão", GATE, people=[walk((-7, 12), (-1.5, 12), 25, (-7, 12))]),
    # Passagens de quem sai de vista e volta.
    play("passa três vezes", SIDEWALK, people=passes(RED, RED, RED), expected=["repeated"]),
    play("passa duas vezes", SIDEWALK, people=passes(RED, RED)),
    play("três pessoas diferentes", SIDEWALK, people=passes(RED, BLUE, GREEN)),
    play("passa três vezes entre outras pessoas", SIDEWALK, people=passes(RED, BLUE, RED, GREEN, RED),
         expected=["repeated"]),
    play("três vezes sem ninguém ver a roupa", SIDEWALK, people=passes(None, None, None)),
    play("três vezes, mas muito espaçadas", SIDEWALK, people=passes(RED, RED, RED), repeated_seconds=100),
    play("todos de uniforme", SIDEWALK,
         people=[*passes(RED, RED, RED), *passes(RED, RED, RED, after=1)]),
    play("passa três vezes sem sair de vista", SIDEWALK, expected=["repeated"],
         people=[walk((-7, 12), (7, 12), 10, (-7, 12), 10, (7, 12))]),
    # Mais casos em test_climbing.
    play("sobe no muro e some do outro lado", people=[over_the_wall()], expected=["climbing"]),
    play("passagens repetidas desligadas", SIDEWALK, people=passes(RED, RED, RED), off=frozenset({"repeated"})),
    play("circula pelas áreas", *AREAS, people=[walk((-7, 12), (7, 12), (-7, 12))], expected=["roaming"]),
    play("só atravessa as áreas", *AREAS, people=[walk((-7, 12), (7, 12))]),
    # Veículos.
    play("carro chega e para", GARAGE, people=[car((-8, 12), (0, 12), 20, speed=3)], expected=["vehicle"]),
    play("carro passa direto", GARAGE, people=[car((-8, 12), (8, 12), speed=5)]),
    play("carro que já estava lá", GARAGE, people=[car((0, 12), 60)]),
]  # fmt: skip


@pytest.mark.parametrize("play", PLAYS, ids=lambda play: play.name)
def test_each_rule_sees_what_it_should_and_nothing_else(play):
    log = play.stage().play(*play.people)
    assert sorted(log.rules) == sorted(play.expected)
    # Nada fica em aberto depois que todos saíram.
    assert not any(change.occurrence.active for change in log.changes)


@pytest.mark.parametrize("play", PLAYS, ids=lambda play: play.name)
def test_before_the_camera_learns_the_ground_the_answers_are_the_same(play):
    """Uma câmera recém-instalada ainda não conhece o chão, e já precisa servir."""
    stage = play.stage()
    fresh = Stage(learned=False)
    stage.ground = fresh.ground
    # A escalada é a única que só existe com a medida do chão.
    expected = sorted(rule for rule in play.expected if rule != "climbing")
    assert sorted(stage.play(*play.people).rules) == expected


MEMORY: TypeAdapter[Memory] = TypeAdapter(Memory)


@pytest.mark.parametrize("play", PLAYS, ids=lambda play: play.name)
def test_a_restart_at_any_moment_changes_nothing(play):
    """O serviço guarda a memória e a lê de volta. O que ele diz precisa ser exatamente igual."""
    whole, broken = play.stage(), play.stage()
    broken.camera, hear, count = whole.camera, broken.scene.hear, 0

    def forgetful(message, looks):
        nonlocal count
        count += 1
        yield from hear(message, looks)
        if count % 13 == 0:
            broken.scene.memory = MEMORY.validate_json(MEMORY.dump_json(broken.scene.memory))

    broken.scene.hear = forgetful
    first, second = whole.play(*play.people), broken.play(*play.people)

    def told(log):
        # Os identificadores mudam de uma execução para a outra: ficam só os instantes das passagens.
        details = [{**s.details, "passes": [at for _, at in s.details.get("passes", ())]} for s in log.states]
        states = [
            (s.rule, s.stage, s.number, s.started, s.seen, known)
            for s, known in zip(log.states, details, strict=True)
        ]
        visits = [(visit.entered, visit.left, visit.active) for visit in log.visits]
        return states, [change.news for change in log.changes], visits

    assert told(first) == told(second)


def test_detection_comes_first_and_the_confirmation_needs_time():
    log = Stage(GARDEN).play(walk((-7, 12), (0, 12), 10))
    assert [(state.stage, change.news) for state, change in zip(log.states, log.changes, strict=True)] == [
        ("detection", "new"), ("confirmed", "stage"), ("confirmed", "end"),
    ]  # fmt: skip
    event = log.one("intrusion")
    # Pisou no jardim aos 3,8 s e ficou 11,5 s.
    assert event.started - START == pytest.approx(3.9, abs=0.3)
    assert event.occurred - event.started == pytest.approx(1, abs=0.25)
    assert event.confirmed - event.started == pytest.approx(3, abs=0.25)
    assert event.seen - START == pytest.approx(15.4, abs=0.3)
    assert event.details == {"seconds": round(event.seen - event.started)}
    assert (event.level, event.zone_name, event.zone_kind) == ("suspect", "Jardim", "protected")


def test_a_quick_passage_is_told_but_not_confirmed():
    log = Stage(GARDEN).play(walk((-7, 12), (7, 12), speed=1.9))
    assert log.one("intrusion").stage == "detection"


def test_who_came_by_the_entrance_worries_less():
    path = square("entry", -5, 12, size=3, name="Portão social")
    came = Stage(path, GARDEN).play(walk((-7, 12), (0, 12), 10)).one("intrusion")
    jumped = Stage(path, GARDEN).play(walk((7, 12), (0, 12), 10)).one("intrusion")
    assert (came.level, came.details["entry"]) == ("attention", "Portão social")
    assert (jumped.level, jumped.details["entry"]) == ("suspect", None)


def test_the_side_of_the_crossing_is_told():
    log = Stage(WALL).play(walk((0, 17), (0, 8), 6, (0, 17)))
    assert [state.details["side"] for state in log.states if state.stage == "detection"] == ["ab", "ba"]
    assert {(visit.side, visit.entered == visit.left) for visit in log.visits} == {("ab", True), ("ba", True)}
    # Ir e voltar antes do tempo de confirmação não confirma nada.
    hesitant = Stage(WALL).play(walk((0, 17), (0, 10), (0, 17), speed=2))
    assert {state.stage for state in hesitant.states} == {"detection"}


def test_coming_back_soon_is_the_same_event_and_coming_back_late_is_another():
    out = [(0, 12), 5, (6, 12)]
    soon = Stage(GARDEN).play(walk((-7, 12), *out, 10, *out))
    assert soon.rules == ["intrusion"]
    assert "back" in [change.news for change in soon.changes]
    late = Stage(GARDEN).play(walk((-7, 12), *out, 90, *out))
    assert late.rules == ["intrusion", "intrusion"]
    assert [change.occurrence.number for change in late.changes if change.news == "new"] == [1, 2]


def test_a_long_event_is_saved_while_it_lasts():
    log = Stage(GARDEN).play(walk((-7, 12), (0, 12), 100))
    updates = [state.seen for state, change in zip(log.states, log.changes, strict=True) if change.news == "update"]
    assert len(updates) == 6
    assert all(later - earlier == pytest.approx(15, abs=0.5) for earlier, later in pairwise(updates))


def test_the_turns_told_are_the_ones_measured():
    """Quem continua no vai e vem soma voltas e tempo juntos: 6 voltas não cabem no tempo das 4 primeiras."""
    log = Stage().play(walk(*[(-3, 12), (3, 12)] * 5))
    first, last = log.states[0].details, log.states[-1].details
    each = 6 / 1.3
    assert first["turns"] == 4 and first["seconds"] == pytest.approx(3 * each, abs=2)
    assert last["turns"] > 6 and last["seconds"] == pytest.approx((last["turns"] - 1) * each, abs=3)


def test_someone_lost_for_a_moment_is_still_the_same():
    """Passou atrás de um carro andando, ou ficou parado atrás de um poste: a contagem não recomeça."""
    walking = Stage(*AREAS).play(walk((-7, 12), (7, 12), (-7, 12), hidden=[(4, 7.2)]))
    assert walking.rules == ["roaming"]
    assert len({visit.since for visit in walking.visits}) == 1
    # Cada zona fica no histórico de quem estava à vista ao entrar nela: o rastreador deu dois números à pessoa.
    assert len({visit.track for visit in walking.visits}) == 2
    standing = Stage(GATE).play(walk((-7, 12), (0, 12), 45, hidden=[(15, 27)]))
    assert standing.rules == ["access_dwell"]
    assert standing.one("access_dwell").details["seconds"] >= 45


@pytest.mark.parametrize(("wears", "people"), [(RED, 1), (BLUE, 2)])
def test_the_clothes_tell_who_came_back(wears, people):
    """Com outra pessoa em cena, só quem volta com a mesma roupa é o mesmo."""
    first = walk((-7, 12), (0, 12), 6, wears=RED)
    later = walk((0.2, 12), 12, (7, 12), start=14.5, wears=wears)
    log = Stage(GATE).play(first, later, walk((-6, 18), 60, wears=GREEN))
    assert len({visit.track for visit in log.visits}) == people


def test_without_seeing_the_clothes_a_crowd_is_not_trusted():
    first, later = walk((-7, 12), (0, 12), 6), walk((0.2, 12), 12, (7, 12), start=14.5)
    assert len({visit.track for visit in Stage(GATE).play(first, later).visits}) == 1
    log = Stage(GATE).play(first, later, walk((-6, 18), 60))
    assert len({visit.track for visit in log.visits}) == 2


def test_repeated_passes_come_with_what_is_needed_to_check_them():
    stage = Stage(SIDEWALK)
    event = stage.play(*passes(RED, BLUE, RED, GREEN, RED)).one("repeated")
    first, second, third = [visit for visit in stage.log.visits if not visit.active][::2]
    assert event.details == {
        "count": 3, "limit": 3, "seconds": 240, "interval": 120, "way": "same", "in_sight": False,
        "passes": [[first.track, round(first.entered * 1000)], [second.track, round(second.entered * 1000)]],
    }  # fmt: skip
    assert event.started == first.entered
    assert event.who.track == third.track
    assert event.stage == "suspicion"
    # Indo em um sentido e voltando no outro.
    there, back = passes(RED), passes(None, RED, way=-1)[1:]
    again = Stage(SIDEWALK).play(*there, *back, *passes(None, None, RED)[2:]).one("repeated")
    assert again.details["way"] == "back"


def test_clothes_are_forgotten_after_the_configured_time():
    stage = Stage(SIDEWALK, repeated_seconds=300)
    stage.play(*passes(RED, BLUE), walk((-6, 18), 20, wears=GREEN), tail=5)
    kept = lambda: MEMORY.dump_json(stage.scene.memory).decode()  # noqa: E731
    assert '"look":"' in kept()
    stage.scene.forget(START + stage.now + 200)
    assert len(stage.scene.memory.passages[SIDEWALK.id]) == 2
    stage.scene.forget(START + stage.now + 301)
    assert '"look":"' not in kept()
    assert not stage.scene.memory.passages


def test_a_place_where_everyone_dresses_alike_learns_it():
    """Gente vista ao mesmo tempo é gente diferente. Se as roupas são iguais, roupa igual não quer dizer nada."""
    alike, different = Stage(SIDEWALK), Stage(SIDEWALK)
    for stage, second in ((alike, RED), (different, BLUE)):
        for _ in range(30):
            stage.play(walk((-7, 12), (7, 12), wears=RED), walk((-7, 13), (7, 13), wears=second), tail=3)
    assert alike.scene._chance() > 0.4
    assert different.scene._chance() < 0.04


def test_two_candidates_are_not_mixed():
    """Dois sumiram juntos e um voltou: não dá para saber qual, então é tratado como alguém novo."""
    log = Stage(GATE).play(
        walk((-7, 12), (-0.3, 12), 25, hidden=[(15, 21)]), walk((-7, 12.3), (0.3, 12.3), 9.5), tail=5
    )
    assert len({visit.track for visit in log.visits}) == 3


def test_someone_else_in_the_same_place_later_is_not_the_same():
    first, second = walk((0, 12), 20), walk((0, 12), 20, start=45)
    log = Stage(GATE).play(first, second)
    assert log.rules == []
    assert len({visit.track for visit in log.visits}) == 2


def test_a_silent_camera_closes_what_was_open():
    stage = Stage(GARDEN)
    stage.play(walk((-7, 12), (0, 12), 10), tail=-1)
    event = stage.log.one("intrusion")
    assert event.active
    stage.log.add(stage.scene.silence())
    assert not event.active
    assert event.seen - START == pytest.approx(14.2, abs=0.5)
    assert not stage.scene.memory.subjects


def test_editing_a_zone_restarts_the_count():
    stage = Stage(GATE)
    stage.play(walk((0, 12), 25), tail=-0.2)
    stage.scene.replace(replace(stage.plan, zones=(replace(GATE, max_seconds=20, version="2"),)))
    person = walk((0, 12), 15)
    stage.play(person, tail=0)
    assert stage.log.rules == []
    stage.play(person, tail=0)
    assert stage.log.rules == ["access_dwell"]


def test_turning_everything_off_silences_the_camera_but_not_the_zones():
    people = [walk((-7, 12), (0, 12), 80)]
    assert Stage(GARDEN, standing_seconds=60, enabled=False).play(*people).rules == ["intrusion"]
    off = frozenset({"standing"})
    assert Stage(standing_seconds=60, off=off).play(*people).rules == []


@pytest.mark.parametrize(("days", "active", "expected"), [(30, 1, ["unusual"]), (30, 12, []), (9, 0, [])])
def test_an_unusual_hour_needs_history(days, active, expected):
    """Duas pessoas na mesma hora são um aviso só: o que é fora do comum é a hora."""
    stage = Stage()
    hours = [active if hour == 15 else 20 for hour in range(24)]
    stage.scene.profile = HourProfile(days, tuple(hours))
    log = stage.play(walk((-7, 12), (7, 12)), walk((7, 14), (-7, 14), start=100))
    assert log.rules == expected
    if expected:
        assert log.states[0].details == {"hour": 15, "busy": 1, "days": 30}


def test_schedules_follow_the_clock_of_the_place():
    """São 15h em UTC e meio-dia em Brasília."""
    noon = (Schedule(start="12:00", end="13:00"),)
    people = [walk((-7, 12), (0, 12), 10)]
    brasilia = lambda at: datetime.fromtimestamp(at - 3 * 3600, UTC)  # noqa: E731
    assert Stage(replace(GARDEN, schedules=noon), clock=brasilia).play(*people).rules == ["intrusion"]
    assert Stage(replace(GARDEN, schedules=noon)).play(*people).rules == []


@pytest.mark.parametrize(("sensitivity", "expected"), [("low", []), ("normal", []), ("high", ["approaches"])])
def test_sensitivity_changes_how_soon_something_is_said(sensitivity, expected):
    gate = replace(GATE, sensitivity=sensitivity)
    log = Stage(gate).play(walk((-7, 12), (0, 12), 3, (-6, 12), 8, (0, 12), 3, (7, 12)))
    assert log.rules == expected
