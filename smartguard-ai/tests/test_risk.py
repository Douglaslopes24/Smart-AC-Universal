"""A nota de risco: cada regra da conta, sem banco. A explicação precisa sempre somar a nota."""

import random
import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from backend.behavior.catalog import BEHAVIORS
from backend.behavior.registry import OCCURRENCES
from backend.risk_engine.assessment import Assessment, Fact, assess, theme_of
from backend.risk_engine.levels import LEVELS, level_of
from backend.risk_engine.policy import WEIGHTS, RiskPeriod, RiskPlan, RiskSettings
from backend.risk_engine.text import explain, heading

NOON = datetime(2027, 3, 10, 15, 0, tzinfo=UTC)
ANA, BIA = uuid.UUID(int=1), uuid.UUID(int=2)
GATE, YARD = uuid.UUID(int=11), uuid.UUID(int=12)
CALM = RiskPlan(RiskSettings(periods=()))


def fact(rule: str, seconds: float = 0, person: uuid.UUID | None = ANA, **changes) -> Fact:
    at = NOON + timedelta(seconds=seconds)
    values = {
        "id": uuid.uuid4(), "rule": rule, "stage": "confirmed", "level": "info", "at": at, "started": at,
        "ended": at + timedelta(seconds=10), "person": person, "camera_id": GATE, "camera": "Portão",
    }  # fmt: skip
    return Fact(**{**values, **changes})


def inside(rule: str, seconds: float = 0, person: uuid.UUID | None = ANA, **changes) -> Fact:
    return fact(rule, seconds, person, **{"zone": "Jardim", "zone_kind": "protected", **changes})


def lines(found: Assessment) -> dict[str, int]:
    return {reason.key: reason.points for reason in found.reasons}


def plan(**changes) -> RiskPlan:
    return RiskPlan(RiskSettings(**{"periods": (), **changes}))


def test_every_kind_of_event_has_a_weight_and_belongs_to_a_theme():
    assert set(WEIGHTS) == set(OCCURRENCES)
    # Os pesos pedidos para começar.
    assert WEIGHTS["dwell"] == 15
    assert WEIGHTS["repeated"] == 20
    assert WEIGHTS["approaches"] == 15
    assert WEIGHTS["crossing"] == 35
    assert WEIGHTS["climbing"] == 40
    assert {rule for rule in OCCURRENCES if theme_of(rule) == "people"} == set(BEHAVIORS)
    assert {theme_of(rule) for rule in ("water", "leak_sensor", "flood_sensor")} == {"water"}
    assert {theme_of(rule) for rule in ("fire", "smoke", "co_sensor", "temperature_sensor")} == {"fire"}


@pytest.mark.parametrize(
    ("score", "level"),
    [(0, "info"), (24, "info"), (25, "attention"), (49, "attention"), (50, "suspect"), (74, "suspect"),
     (75, "critical"), (100, "critical")],
)  # fmt: skip
def test_the_four_levels_start_where_they_were_asked_to(score, level):
    assert level_of(score) == level


def test_different_facts_add_up_and_the_same_one_counts_once():
    found = assess([inside("crossing"), inside("running", 5), inside("crossing", 20), inside("crossing", 40)], CALM)
    assert found.score == 55
    assert lines(found) == {"crossing": 35, "running": 20}
    crossing = next(reason for reason in found.reasons if reason.key == "crossing")
    assert crossing.details["times"] == 3
    assert explain(crossing.dump()) == "Cruzamento de perímetro em “Jardim”, 3 vezes. Conta uma só"


def test_two_names_for_the_same_fact_count_as_one():
    still = assess([fact("standing"), fact("dwell", 30), fact("access_dwell", 60)], CALM)
    assert (still.score, lines(still)) == (15, {"standing": 15})
    heavier = assess([fact("standing"), fact("dwell", 30)], plan(weights={"dwell": 30}))
    assert lines(heavier) == {"dwell": 30}
    assert lines(assess([fact("pacing"), fact("approaches", 9)], CALM)) == {"pacing": 15}


def test_a_glimpse_is_worth_half_until_it_lasts():
    glimpse = assess([inside("intrusion", stage="detection")], CALM)
    assert (glimpse.score, glimpse.stage) == (18, "detection")
    assert explain(glimpse.reasons[0].dump()).endswith("Vale metade, porque durou pouco")
    # Uma das vezes foi confirmada: vale inteiro.
    assert assess([inside("intrusion", stage="detection"), inside("intrusion", 60)], CALM).score == 35
    # Um veículo que chega nunca passa de detecção. Não há o que esperar.
    assert assess([fact("vehicle", stage="detection", kind="car")], CALM).score == WEIGHTS["vehicle"]


def test_the_level_chosen_for_the_zone_is_the_least_the_score_can_be():
    found = assess([inside("intrusion", level="suspect")], CALM)
    assert (found.score, lines(found)) == (50, {"intrusion": 35, "level": 15})
    assert explain(found.reasons[1].dump()) == "Completa o mínimo do nível Suspeito, escolhido para “Jardim”"
    # O que vem depois soma em cima do mínimo.
    more = assess([inside("intrusion", level="suspect"), inside("running", 5, level="suspect")], CALM)
    assert (more.score, lines(more)) == (70, {"intrusion": 35, "level": 15, "running": 20})
    assert assess([inside("intrusion", level="critical")], CALM).score == 75


def test_what_different_people_do_in_an_open_place_does_not_add_up():
    people = [uuid.UUID(int=100 + number) for number in range(10)]
    crowd = [fact("standing", number, person) for number, person in enumerate(people)]
    settings = plan(people=0)
    found = assess(crowd, settings)
    assert (found.score, lines(found)) == (15, {"standing": 15, "others": 0})
    assert explain(found.reasons[-1].dump()) == "Mais 9 acontecimentos, de outras pessoas, não somam pontos"
    # Conta quem somou mais, e não quem chegou primeiro.
    worst = assess([*crowd, fact("roaming", 30, people[4]), fact("repeated", 40, people[4])], settings)
    assert lines(worst) == {"repeated": 20, "standing": 15, "roaming": 15, "others": 0}


def test_where_nobody_should_be_everything_adds_up():
    found = assess([inside("crossing", person=ANA), inside("running", 200, person=BIA)], CALM)
    assert lines(found) == {"crossing": 35, "running": 20}


def test_more_cameras_and_more_people_weigh_more():
    other = {"camera_id": YARD, "camera": "Quintal"}
    found = assess([inside("crossing"), inside("running", 30, **other)], CALM)
    assert lines(found) == {"crossing": 35, "running": 20, "cameras": 10}
    assert explain(found.reasons[-1].dump()) == "Percebido por 2 câmeras: Portão e Quintal"
    together = assess([inside("crossing", person=ANA), inside("running", 5, person=BIA)], CALM)
    assert lines(together) == {"crossing": 35, "running": 20, "people": 10}
    assert explain(together.reasons[-1].dump()) == "2 pessoas ao mesmo tempo"
    # Uma depois da outra não é um grupo.
    assert "people" not in lines(assess([inside("crossing", person=ANA), inside("running", 60, person=BIA)], CALM))


def test_the_hour_weighs_once_and_follows_the_local_clock():
    night = RiskPlan(RiskSettings(), zone=ZoneInfo("America/Sao_Paulo"))
    # 2h34 em São Paulo.
    dawn = datetime(2027, 3, 10, 5, 34, tzinfo=UTC)
    times = {"at": dawn, "started": dawn, "ended": dawn}
    found = assess([inside("crossing", **times), inside("running", **times)], night)
    assert lines(found) == {"crossing": 35, "running": 20, "period": 15}
    assert explain(found.reasons[-1].dump()) == "Horário “Madrugada”, das 22:00 às 06:00"
    assert "period" not in lines(assess([inside("crossing")], night))
    # Fogo é grave a qualquer hora.
    assert "period" not in lines(assess([fact("smoke", person=None, **times)], night))


def test_a_calm_hour_lowers_the_score_only_if_everything_happened_in_it():
    working = plan(periods=(RiskPeriod(name="Expediente", start="08:00", end="16:00", points=-10),))
    assert lines(assess([fact("dwell")], working)) == {"dwell": 15, "period": -10}
    late = fact("roaming", 3600)
    assert lines(assess([fact("dwell"), late], working)) == {"dwell": 15, "roaming": 15}


def test_the_camera_that_worries_most_adjusts_the_score():
    adjusted = RiskPlan(RiskSettings(periods=(), cameras=0), {str(GATE): -10, str(YARD): 20})
    assert lines(assess([inside("crossing")], adjusted)) == {"crossing": 35, "camera": -10}
    both = [inside("crossing"), inside("running", 9, camera_id=YARD, camera="Quintal")]
    found = assess(both, adjusted)
    assert lines(found) == {"crossing": 35, "running": 20, "camera": 20}
    assert explain(found.reasons[-1].dump()) == "Ajuste da câmera “Quintal”"


def test_the_score_stays_between_zero_and_a_hundred_and_says_so():
    everything = [
        inside(rule, number) for number, rule in enumerate(("climbing", "crossing", "intrusion", "running"))
    ]
    found = assess(everything, CALM)
    assert (found.score, lines(found)["most"]) == (100, -30)
    calm = RiskPlan(RiskSettings(periods=()), {str(GATE): -50})
    lowest = assess([fact("dwell")], calm)
    assert (lowest.score, lines(lowest)) == (0, {"dwell": 15, "camera": -50, "least": 35})


def test_an_experimental_reading_never_makes_an_incident_critical_alone():
    alarming = plan(weights={"climbing": 90})
    alone = assess([fact("climbing", stage="suspicion")], alarming)
    assert (alone.score, alone.level, lines(alone)) == (74, "suspect", {"climbing": 90, "experimental": -16})
    # Com uma permanência de 15 pontos ainda é quase só ele.
    weak = assess([fact("climbing", stage="suspicion"), fact("dwell", 9)], alarming)
    assert (weak.score, weak.level) == (74, "suspect")
    # Alguém também passou da linha, e isso foi medido: pode ser crítico.
    strong = assess([inside("climbing"), inside("crossing", 5, level="suspect")], alarming)
    assert (strong.score, strong.level) == (100, "critical")


def test_a_rule_without_points_is_left_out():
    quiet = plan(weights={"vehicle": 0})
    silent = assess([fact("vehicle", kind="car")], quiet)
    assert (silent.score, silent.reasons, silent.level) == (0, (), "info")
    assert lines(assess([fact("vehicle", kind="car"), fact("dwell", 5)], quiet)) == {"dwell": 15}


def test_what_the_camera_sees_follows_the_weight_and_a_sensor_follows_its_level():
    by_eye = {"person": None, "kind": "smoke", "stage": "suspicion", "level": "suspect"}
    assert assess([fact("smoke", **by_eye)], CALM).score == 50
    # Quem confia menos na câmera baixa o peso, e o nível acompanha.
    assert assess([fact("smoke", **by_eye)], plan(weights={"smoke": 30})).score == 30
    sensor = {"person": None, "camera": None, "camera_id": None, "sensor": "Cozinha", "level": "suspect"}
    found = assess([fact("leak_sensor", **sensor)], plan(weights={"leak_sensor": 10}))
    assert lines(found) == {"leak_sensor": 10, "level": 40}
    both = assess([fact("smoke", **by_eye), fact("smoke_sensor", 60, **{**sensor, "level": "critical"})], CALM)
    assert (both.score, both.level, both.stage) == (100, "critical", "confirmed")
    # Um sensor não é uma câmera.
    assert "cameras" not in lines(both)


def test_the_name_speaks_of_invasion_only_when_someone_crossed_and_more_happened():
    def name(*facts: Fact, settings: RiskPlan = CALM) -> str:
        return heading(assess(facts, settings), "Nome do principal")

    assert name(inside("crossing", level="suspect"), inside("running", 9), inside("dwell", 20)) == (
        "Possível tentativa de invasão"
    )
    assert name(inside("crossing", level="suspect")) == "Nome do principal"
    assert name(fact("repeated"), fact("roaming", 9), fact("dwell", 20)) == "Comportamento suspeito"
    assert name(fact("dwell")) == "Nome do principal"
    assert name(fact("fire", person=None), fact("smoke", 9, person=None)) == "Nome do principal"


def test_the_first_of_the_most_serious_gives_its_name_to_the_incident():
    first, second = inside("crossing", 10, level="suspect"), inside("crossing", 20, level="suspect")
    found = assess([fact("dwell"), first, second], CALM)
    assert found.lead is first


def test_an_explanation_written_by_another_version_still_reads():
    assert explain({"key": "levitation", "points": 99}) == "Critério de outra versão do sistema"
    assert explain({"key": "cameras", "points": 10}) == "Critério de outra versão do sistema"


def test_the_lines_always_add_up_to_the_score():
    """Milhares de incidentes sorteados, com todo tipo de ajuste."""
    draw = random.Random(7)
    people = [None, ANA, BIA, uuid.UUID(int=3)]
    kinds = ["protected", "access", "line", "watch", "dwell", None]
    for _ in range(3000):
        theme = draw.choice(["people", "fire", "water"])
        rules = [rule for rule in OCCURRENCES if theme_of(rule) == theme]
        facts = [
            fact(
                draw.choice(rules), draw.uniform(0, 7200), draw.choice(people) if theme == "people" else None,
                stage=draw.choice(["detection", "suspicion", "confirmed"]), level=draw.choice(LEVELS),
                zone=draw.choice(["Jardim", "Portão", None]), zone_kind=draw.choice(kinds),
                camera_id=draw.choice([GATE, YARD]), sensor=draw.choice([None, "Cozinha"]),
            )
            for _ in range(draw.randint(1, 12))
        ]  # fmt: skip
        settings = RiskSettings(
            weights={rule: draw.randint(0, 100) for rule in draw.sample(rules, k=min(3, len(rules)))},
            cameras=draw.randint(0, 50), people=draw.randint(0, 50),
            periods=(RiskPeriod(name="Tarde", start="15:30", end="23:00", points=draw.randint(-50, 50)),),
        )  # fmt: skip
        cameras = {str(GATE): draw.randint(-50, 50), str(YARD): draw.randint(-50, 50)}
        found = assess(facts, RiskPlan(settings, cameras))
        assert 0 <= found.score <= 100
        assert sum(reason.points for reason in found.reasons) == found.score
        assert all(explain(reason.dump()) != "Critério de outra versão do sistema" for reason in found.reasons)
        # A ordem em que chegaram não muda nada.
        shuffled = draw.sample(facts, k=len(facts))
        assert assess(shuffled, RiskPlan(settings, cameras)).score == found.score
