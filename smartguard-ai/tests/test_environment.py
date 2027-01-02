"""Fogo, fumaça, água e sensores: o que vira alerta, o que é costume e quem confirma quem."""

import json
import math
from collections.abc import Callable
from dataclasses import replace

import pytest

from backend.behavior.registry import OCCURRENCES
from backend.behavior.text import describe, title
from backend.environmental.catalog import EVENTS, HAZARDS, SENSOR_KINDS
from backend.environmental.policy import PlacePlan, SensorPlan
from backend.environmental.surroundings import Notice, Surroundings

WIDE, HIGH = 40, 24
MORNING = 1_800_000_000.0
Score = float | Callable[[float], float]


def patch(x: float, y: float, width: float, height: float) -> list[int]:
    """Os pedaços da imagem dentro deste retângulo, de 0 a 1."""
    return [
        row * WIDE + column
        for row in range(HIGH) for column in range(WIDE)
        if x <= (column + 0.5) / WIDE < x + width and y <= (row + 0.5) / HIGH < y + height
    ]  # fmt: skip


def flame(at: float) -> float:
    """Uma chama de verdade nunca tem sempre a mesma cara para o modelo."""
    return 0.8 + 0.2 * math.sin(at * 2.1)


def say(event) -> str:
    return describe(event.rule, event.who.kind, event.details, None, active=event.active)


class Play:
    """Conta a passagem do tempo em uma ou mais câmeras e guarda tudo o que o motor avisou."""

    def __init__(self, cameras: list[PlacePlan], sensors: list[SensorPlan] | None = None) -> None:
        self.cameras, self.sensors = cameras, sensors or []
        self.around = Surroundings()
        self.now = MORNING
        self.notices: list[Notice] = []
        self.arrange(cameras, self.sensors)

    def arrange(self, cameras: list[PlacePlan], sensors: list[SensorPlan]) -> None:
        self.notices += self.around.replace(cameras, sensors)

    def see(
        self, seconds: float, camera: str = "a", every: float = 1.0, **seen: list[tuple[list[int], Score, float]]
    ):
        """A câmera mostra a mesma coisa por ``seconds``."""
        for _ in range(round(seconds / every)):
            self.now += every
            message = {"camera": camera, "at": round(self.now * 1000), "size": [WIDE, HIGH]}
            for hazard, areas in seen.items():
                message[hazard] = [
                    [index, round(100 * (score(self.now) if callable(score) else score)), stir]
                    for places, score, stir in areas for index in places
                ]  # fmt: skip
            self.notices += self.around.hear({"c": camera, "d": json.dumps(message)})
        return self

    def feel(self, sensor: str, state: str = "", value: float | None = None):
        message = {"at": round(self.now * 1000), "state": state, "value": value}
        self.notices += self.around.hear({"s": sensor, "d": json.dumps(message)})
        return self

    def wait(self, seconds: float, every: float = 5.0):
        for _ in range(round(seconds / every)):
            self.now += every
            self.notices += self.around.tick(self.now)
        return self

    def told(self) -> list[tuple[str, str]]:
        """O que o painel ficaria sabendo: a notícia e a regra."""
        return [
            (item.change.news, item.change.occurrence.rule) for item in self.notices if item.change.news != "update"
        ]

    @property
    def last(self):
        return self.notices[-1].change.occurrence


def camera(name: str = "a", place: str | None = "cozinha", **watch: str) -> PlacePlan:
    return PlacePlan(name, name.upper(), place, watch or {"fire": "normal", "smoke": "normal"})


def sensor(kind: str, name: str = "s", place: str | None = "cozinha", **more) -> SensorPlan:
    known = SENSOR_KINDS[kind]
    return SensorPlan(name, f"Sensor {name}", kind, place, **{"level": known.level, **more})


STOVE = patch(0.4, 0.5, 0.1, 0.1)


# ------------------------------------------------------------------ fogo


def test_a_flame_that_stays_is_one_alert_and_ends_when_it_goes_out():
    play = Play([camera()]).see(30).see(40, fire=[(STOVE, flame, 6)]).see(20)
    assert play.told() == [("new", "fire"), ("end", "fire")]
    fire = play.last
    assert (fire.stage, fire.level, fire.who.track, fire.who.kind) == ("suspicion", "critical", None, "fire")
    # O alerta sai poucos segundos depois, mas o começo é quando a chama apareceu.
    assert 31 <= fire.started - MORNING <= 34
    assert 4 <= fire.occurred - fire.started <= 8
    assert 36 <= fire.details["seconds"] <= 44
    assert fire.details["where"] == "no centro"
    assert fire.who.box == pytest.approx([0.4, 0.5, 0.1, 0.0833], abs=0.02)


@pytest.mark.parametrize(
    "what",
    [
        pytest.param({"fire": [(STOVE, 0.9, 0.2)]}, id="lampada-parada"),
        pytest.param({"fire": [(STOVE, lambda at: 0.9 * (at % 20 < 1), 9)]}, id="um-erro-de-vez-em-quando"),
        pytest.param({"fire": [(STOVE, 0.3, 9)]}, id="indicio-fraco"),
        pytest.param({"smoke": [(patch(0, 0, 0.05, 0.05), 0.9, 2)]}, id="fumaca-de-um-cigarro"),
    ],
)
def test_what_only_looks_like_danger_is_not_an_alert(what):
    assert Play([camera()]).see(300, **what).told() == []


def test_headlights_crossing_the_image_are_not_fire():
    play = Play([camera()])
    for step in range(60):
        play.see(1, fire=[(patch(step / 60, 0.6, 0.06, 0.08), 0.95, 20)])
    assert play.told() == []


def test_a_slow_light_in_the_distance_is_not_fire_either():
    play = Play([camera()])
    for step in range(60):
        play.see(1, fire=[(patch(0.2 + step / 60, 0.4, 0.025, 0.05), 0.95, 20)])
    assert play.told() == []


def test_a_flame_swaying_from_one_piece_to_the_next_is_the_same_fire():
    """O modelo a vê ora em um pedaço, ora no do lado. Nenhum dos dois continua aceso o tempo todo."""
    play = Play([camera()])
    left, right = patch(0.5, 0.5, 0.025, 0.1), patch(0.525, 0.5, 0.025, 0.1)
    for second in range(20):
        play.see(1, fire=[(left if second % 2 else right, 0.95, 9)])
    assert play.told() == [("new", "fire")]


def test_a_fire_that_spreads_is_told_at_once():
    """O centro do fogo anda enquanto ele cresce, e isso não pode atrasar o alerta."""
    play = Play([camera()])
    for step in range(12):
        play.see(1, fire=[(patch(0.1, 0.4, 0.06 + step * 0.05, 0.15), 0.9, 9)])
        if play.told():
            break
    assert play.told() == [("new", "fire")] and step < 8


def test_someone_passing_in_front_of_something_orange_is_not_fire():
    """Um cone laranja lembra fogo, mas não se mexe. Quem passa na frente agita a imagem só por um instante."""
    play = Play([camera()])
    for _ in range(6):
        play.see(13, fire=[(STOVE, 0.85, 0.2)]).see(2, fire=[(STOVE, 0.85, 25)])
    assert play.told() == []


def test_something_yellow_left_on_the_ground_is_not_fire_when_people_walk_by():
    """Visto em vídeo de verdade: um colete amarelo na grama, com pessoas passando na frente por vários segundos."""
    play = Play([camera()])
    for _ in range(12):
        play.see(45, fire=[(STOVE, 0.55, 0.2)]).see(25, fire=[(STOVE, lambda at: 0.7 + 0.25 * math.sin(at), 30)])
    assert play.told() == []


@pytest.mark.parametrize(
    ("before", "place", "longest"),
    [
        pytest.param([], STOVE, 12, id="onde-nao-havia-nada"),
        # Cresceu para o lado: o que é novo conta na hora.
        pytest.param([(STOVE, 0.5, 0.1)], patch(0.4, 0.4, 0.15, 0.2), 12, id="e-cresce"),
        pytest.param([(STOVE, 0.5, 0.1)], STOVE, 130, id="bem-em-cima"),
    ],
)
def test_a_fire_where_something_yellow_stood_is_still_a_fire(before, place, longest):
    play = Play([camera()]).see(600, fire=before)
    play.see(longest, fire=[(place, flame, 9)])
    assert play.told() == [("new", "fire")]


def test_what_was_taken_away_no_longer_holds_back_a_fire():
    play = Play([camera()]).see(600, fire=[(STOVE, 0.5, 0.1)]).see(1200).see(12, fire=[(STOVE, flame, 9)])
    assert play.told() == [("new", "fire")]


def test_the_outline_is_of_what_appears_without_the_margin():
    play = Play([camera()]).see(20, fire=[(STOVE, flame, 9)])
    columns, rows = {i % WIDE for i in STOVE}, {i // WIDE for i in STOVE}
    assert play.last.details["box"] == pytest.approx(
        [min(columns) / WIDE, min(rows) / HIGH, len(columns) / WIDE, len(rows) / HIGH], abs=1e-3
    )
    assert play.last.details["area"] == pytest.approx(len(STOVE) / (WIDE * HIGH), abs=1e-4)


def test_a_flickering_flame_is_a_single_event():
    play = Play([camera()]).see(120, fire=[(STOVE, lambda at: 0.95 if int(at) % 3 else 0.15, 8)])
    assert play.told() == [("new", "fire")]


def test_hidden_for_a_moment_it_is_the_same_fire_and_later_it_is_another():
    play = Play([camera()]).see(30, fire=[(STOVE, flame, 6)]).see(20).see(20, fire=[(STOVE, flame, 6)])
    assert play.told() == [("new", "fire"), ("end", "fire"), ("back", "fire")]
    # O tempo conta desde o começo, e não desde que voltou.
    assert play.last.details["seconds"] >= 60
    play.see(120).see(20, fire=[(STOVE, flame, 6)])
    assert play.told()[3:] == [("end", "fire"), ("new", "fire")]
    assert play.last.number == 2 and play.last.details["seconds"] <= 20


def test_the_fireplace_becomes_part_of_the_scene_but_a_bigger_fire_does_not():
    play = Play([camera()]).see(45 * 60, every=2, fire=[(STOVE, flame, 6)])
    assert play.told() == [("new", "fire"), ("end", "fire")]
    assert play.last.details["usual"]
    assert "passou a ser tratado como parte da cena" in describe(
        "fire", "fire", {**play.last.details, "active": False}, None
    )
    # No dia seguinte, no mesmo lugar e um pouco maior, continua sendo a lareira.
    play.now += 86_400
    play.see(60).see(300, fire=[(patch(0.39, 0.49, 0.12, 0.12), flame, 6)])
    assert len(play.told()) == 2
    play.see(60, fire=[(patch(0.3, 0.3, 0.35, 0.35), flame, 6)])
    assert play.told()[2:] == [("new", "fire")]


@pytest.mark.parametrize(("sensitivity", "alerts"), [("low", 0), ("normal", 1), ("high", 1)])
def test_sensitivity_changes_what_is_needed(sensitivity, alerts):
    play = Play([camera(fire=sensitivity)]).see(6, fire=[(STOVE, 0.95, 4)]).see(10)
    assert len([item for item in play.told() if item[0] == "new"]) == alerts


# ------------------------------------------------------------------ fumaça


PLUME = patch(0.5, 0.1, 0.3, 0.4)


def test_smoke_alone_is_suspicious_and_with_fire_it_is_critical():
    play = Play([camera()]).see(20, smoke=[(PLUME, 0.9, 1)])
    assert play.told() == [("new", "smoke")]
    assert (play.last.level, play.last.stage) == ("suspect", "suspicion")
    play.see(20, smoke=[(PLUME, 0.9, 1)], fire=[(patch(0.5, 0.5, 0.1, 0.1), flame, 6)])
    assert play.told()[1:] == [("new", "fire"), ("stage", "smoke")]
    smoke = next(item.change.occurrence for item in play.notices if item.change.occurrence.rule == "smoke")
    assert (smoke.level, smoke.stage) == ("critical", "suspicion")


def test_the_whole_image_turning_white_says_it_may_be_fog():
    play = Play([camera()]).see(60, smoke=[(patch(0, 0, 1, 1), 0.9, 0.5)])
    assert play.told() == [("new", "smoke")]
    assert play.last.level == "attention"
    assert "em quase toda a imagem" in say(play.last) and "neblina" in say(play.last)


# ------------------------------------------------------------------ água


FLOOR = patch(0.2, 0.7, 0.4, 0.25)


def test_the_pool_is_scenery_and_a_new_puddle_is_not():
    pool = (patch(0.6, 0.5, 0.35, 0.2), 0.95, 0.0)
    play = Play([camera(water="normal")]).see(1200, every=5, water=[pool])
    assert play.told() == []
    play.see(100, every=5, water=[pool, (FLOOR, 0.8, 0.0)])
    assert play.told() == []
    play.see(120, every=5, water=[pool, (FLOOR, 0.8, 0.0)])
    assert play.told() == [("new", "water")]
    assert play.last.level == "attention" and play.last.details["where"] == "embaixo"
    # Espalhou: não é mais uma poça.
    play.see(300, every=5, water=[pool, (patch(0.0, 0.55, 0.55, 0.45), 0.85, 0.0)])
    assert play.told()[1:] == [("stage", "water")]
    assert play.last.level == "suspect"


def test_what_is_switched_off_is_not_watched():
    play = Play([camera(fire="normal")]).see(60, smoke=[(PLUME, 1, 3)], water=[(FLOOR, 1, 0)])
    assert play.told() == []
    play.arrange([replace(play.cameras[0], watch={"smoke": "normal"})], [])
    assert play.see(60, smoke=[(PLUME, 1, 3)], fire=[(STOVE, flame, 6)]).told() == [("new", "smoke")]


def test_switching_off_or_losing_the_camera_ends_what_was_happening():
    play = Play([camera()]).see(20, fire=[(STOVE, flame, 6)])
    play.arrange([replace(play.cameras[0], watch={})], [])
    assert play.told() == [("new", "fire"), ("end", "fire")]
    play = Play([camera()]).see(20, fire=[(STOVE, flame, 6)]).wait(40)
    assert play.told() == [("new", "fire"), ("end", "fire")]


# ------------------------------------------------------------------ sensores e confirmação


def test_a_sensor_alone_is_a_confirmed_event():
    play = Play([], [sensor("smoke")]).feel("s", "off").wait(60).feel("s", "on").wait(90).feel("s", "off")
    assert play.told() == [("new", "smoke_sensor"), ("end", "smoke_sensor")]
    event = play.last
    assert (event.stage, event.level, event.who.box) == ("confirmed", "critical", None)
    assert event.details["seconds"] == 90
    assert play.notices[-1].sensor_id == "s" and play.notices[-1].camera_id is None
    assert say(event) == "O sensor “Sensor s” ficou acionado por 1 min 30 s."


def test_an_alarm_that_has_just_gone_off_has_no_duration_to_tell():
    play = Play([], [sensor("smoke")]).feel("s", "off").wait(5).feel("s", "on")
    assert say(play.last) == "O sensor “Sensor s” acabou de acionar."


def test_a_measure_hovering_around_the_limit_is_one_event():
    play = Play([], [sensor("temperature", limit=60.0, unit="°C")])
    for value in (25, 48, 61, 59.5, 60.4, 59, 61.2, 40):
        play.feel("s", value=value).wait(10)
    assert play.told() == [("new", "temperature_sensor"), ("end", "temperature_sensor")]
    assert say(play.last) == "O sensor “Sensor s” marcou 61,2 °C. O limite é 60 °C."


def test_a_sensor_that_does_not_answer_keeps_its_state_for_a_while():
    play = Play([], [sensor("smoke")]).feel("s", "on").wait(60).feel("s", "").wait(60)
    assert play.told() == [("new", "smoke_sensor")]
    play.wait(600)
    assert play.told() == [("new", "smoke_sensor"), ("end", "smoke_sensor")]


def test_a_sensor_confirms_what_the_camera_of_the_same_place_sees():
    play = Play([camera(), camera("b", "garagem")], [sensor("smoke", camera_id="a")])
    play.see(20, smoke=[(PLUME, 0.9, 1)]).feel("s", "on").see(5, smoke=[(PLUME, 0.9, 1)])
    assert play.told() == [("new", "smoke"), ("new", "smoke_sensor"), ("stage", "smoke")]
    smoke, alarm = play.last, play.notices[-2].change.occurrence
    assert (smoke.stage, smoke.level) == ("confirmed", "critical")
    assert "O sensor “Sensor s” também acionou." in describe(
        "smoke", "smoke", {**smoke.details, "active": True}, None
    )
    assert alarm.details["witnesses"] == [{"kind": "camera", "name": "A"}]
    # A câmera da garagem não tem nada com isso.
    play.see(20, camera="b", smoke=[(PLUME, 0.9, 1)])
    assert play.last.stage == "suspicion" and "witnesses" not in play.last.details


@pytest.mark.parametrize(
    ("kind", "place", "linked", "hazard", "stage"),
    [
        ("heat", "cozinha", None, "fire", "confirmed"),
        ("co", "cozinha", None, "fire", "confirmed"),
        ("leak", "cozinha", None, "fire", "suspicion"),
        ("gas", "cozinha", None, "fire", "suspicion"),
        ("smoke", "garagem", None, "fire", "suspicion"),
        ("smoke", None, None, "fire", "suspicion"),
        ("smoke", None, "a", "fire", "confirmed"),
    ],
)
def test_only_a_sensor_of_the_same_place_and_subject_confirms(kind, place, linked, hazard, stage):
    play = Play([camera()], [sensor(kind, place=place, linked_id=linked)]).feel("s", "on").wait(30)
    play.see(20, **{hazard: [(STOVE, flame, 6)]})
    assert play.last.rule == hazard and play.last.stage == stage


def test_an_old_alarm_confirms_nothing():
    play = Play([camera()], [sensor("smoke")]).feel("s", "on").wait(30).feel("s", "off")
    play.now += 1200
    assert play.see(20, fire=[(STOVE, flame, 6)]).last.stage == "suspicion"


def test_another_camera_supports_but_does_not_confirm():
    play = Play([camera(), camera("b")]).see(20, camera="b", smoke=[(PLUME, 0.9, 1)])
    play.see(20, fire=[(STOVE, flame, 6)])
    assert play.last.stage == "suspicion"
    assert "A câmera “B” também percebe." in say(play.last)


def test_a_sensor_removed_or_of_another_kind_ends_its_event():
    play = Play([], [sensor("smoke")]).feel("s", "on")
    play.arrange([], [sensor("heat")])
    assert play.told() == [("new", "smoke_sensor"), ("end", "smoke_sensor")]
    play.feel("s", "on").arrange([], [])
    assert play.told()[2:] == [("new", "heat_sensor"), ("end", "heat_sensor")]


# ------------------------------------------------------------------ parada do serviço


def test_a_restart_in_the_middle_changes_nothing():
    def story(stop: int | None) -> list[tuple]:
        play = Play([camera(water="normal", fire="normal")], [sensor("smoke")])
        scenes = [
            lambda: play.see(30),
            lambda: play.see(12, fire=[(STOVE, flame, 6)]),
            lambda: play.feel("s", "on"),
            lambda: play.see(20, fire=[(STOVE, flame, 6)]),
            lambda: play.wait(20),
            lambda: play.feel("s", "off"),
            lambda: play.see(30),
        ]
        for number, scene in enumerate(scenes):
            if number == stop:
                saved = play.around.dump(play.around.changed)
                play.around = Surroundings()
                list(play.around.replace(play.cameras, play.sensors))
                for name, raw in saved.items():
                    assert play.around.owns(name)
                    play.around.restore(name, raw)
            scene()
        return [
            (item.change.news, item.change.key, item.change.occurrence.started, item.change.occurrence.number)
            for item in play.notices
            if item.change.news != "update"
        ]

    whole = story(None)
    assert [item[0] for item in whole].count("new") == 2
    for stop in range(1, 7):
        assert story(stop) == whole, stop


def test_a_memory_of_another_version_and_a_broken_message_are_set_aside():
    play = Play([camera()])
    play.around.restore("e:a", '{"hazards": 3}')
    play.notices += play.around.hear({"c": "a", "d": "{"})
    play.notices += play.around.hear({"c": "outra", "d": "{}"})
    assert play.see(20, fire=[(STOVE, flame, 6)]).told() == [("new", "fire")]


# ------------------------------------------------------------------ textos


def test_every_environmental_event_has_a_text_and_says_it_is_only_possible_when_seen():
    details = {"seconds": 65, "area": 0.03, "where": "no alto", "sensor": "Cozinha", "value": 61.5, "limit": 60.0}
    for rule, known in EVENTS.items():
        assert OCCURRENCES[rule] is known and known.family == "environment"
        for active in (True, False):
            text = describe(rule, "fire", {**details, "active": active}, None)
            assert text != known.description and "None" not in text
        seen_by_camera = rule in HAZARDS
        assert title(rule, None, "suspicion").startswith("Possível") == seen_by_camera
        assert not title(rule, None, "confirmed").startswith("Possível")
