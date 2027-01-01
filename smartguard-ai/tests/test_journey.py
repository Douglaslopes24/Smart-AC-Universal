"""Seguir por exclusão quem anda sozinho de uma câmera para outra. Caminhos calculados, sem vídeo."""

from collections.abc import Iterator
from dataclasses import dataclass

from pydantic import TypeAdapter

from backend.behavior.journey import Journeys, Memory, Place, Seen
from backend.behavior.ledger import Change
from backend.behavior.text import describe

CAMERAS = ("portao", "garagem", "quintal", "fundos")
# O rastreador continua esperando quem sumiu por este tempo.
LINGER = 3.0


@dataclass(frozen=True)
class Visit:
    """Alguém à vista em uma câmera, do começo ao fim."""

    camera: str
    person: str
    start: float
    end: float
    still: bool = False


def images(visits: list[Visit], until: float) -> Iterator[tuple[str, float, list[Seen]]]:
    """O que cada câmera conta, cinco vezes por segundo, cada uma no seu instante."""
    for step in range(round(until * 5)):
        for number, camera in enumerate(CAMERAS):
            at = step / 5 + number * 0.04
            people = [
                Seen(visit.person, visit.start, min(at, visit.end), at - visit.start if visit.still else 0.0)
                for visit in visits
                if visit.camera == camera and visit.start <= at <= visit.end + LINGER
            ]
            yield camera, at, people


def follow(journeys: Journeys, visits: list[Visit], until: float) -> list[Change]:
    return [change for image in images(visits, until) for change in journeys.see(*image)]


def site(**changes: Place) -> Journeys:
    places = {name: Place(name.capitalize()) for name in CAMERAS} | changes
    return Journeys(lambda camera, _: places.get(camera))


ROUND = [
    Visit("portao", "a", 0, 10), Visit("garagem", "b", 14, 24), Visit("quintal", "c", 30, 40),
    Visit("portao", "d", 48, 55),
]  # fmt: skip


def test_someone_alone_is_followed_from_camera_to_camera():
    journeys = site()
    changes = follow(journeys, ROUND, 70)
    assert [journeys.of(person) for person in "abcd"] == ["a"] * 4
    assert [change.news for change in changes] == ["new", "end"]
    found = changes[0].occurrence
    assert (found.rule, found.stage, found.started) == ("touring", "suspicion", 0)
    assert found.occurred == 48
    assert found.details == {"cameras": ["Portao", "Garagem", "Quintal"], "limit": 3, "seconds": 48}
    # O registro fica na câmera em que o caminho se fechou.
    assert (found.who.track, found.who.camera) == ("d", "portao")
    assert describe("touring", "person", found.details, None) == (
        "Uma pessoa andou por 3 câmeras em 48 s e voltou a uma delas: Portao, Garagem e Quintal. "
        "Não havia mais ninguém à vista, e por isso deve ser a mesma."
    )


def test_crossing_the_place_once_is_not_wandering():
    journeys = site()
    assert follow(journeys, [*ROUND[:3], Visit("fundos", "d", 48, 55)], 70) == []
    assert journeys.of("d") == "a"


def test_with_two_people_around_nobody_knows_who_is_who():
    journeys = site()
    # Alguém passou pelos fundos enquanto a primeira pessoa estava no portão. Qual das duas aparece na garagem?
    changes = follow(journeys, [*ROUND, Visit("fundos", "x", 6, 9)], 70)
    assert changes == []
    assert [journeys.of(person) for person in "abcx"] == ["a", "b", "c", "x"]


def test_a_minute_after_the_other_one_left_there_is_no_more_doubt():
    journeys = site()
    visits = [
        Visit("fundos", "x", 0, 5), Visit("portao", "a", 0, 50), Visit("garagem", "b", 70, 80),
        Visit("quintal", "c", 85, 90),
    ]  # fmt: skip
    follow(journeys, visits, 100)
    assert [journeys.of(person) for person in "abcx"] == ["a", "a", "a", "x"]


def test_someone_known_is_never_taken_for_another():
    journeys = site()
    # As duas estiveram à vista ao mesmo tempo. Quando a primeira volta, não pode ser a segunda.
    visits = [
        Visit("portao", "a", 0, 10), Visit("fundos", "x", 5, 20), Visit("garagem", "b", 75, 90),
        Visit("fundos", "x", 95, 99),
    ]  # fmt: skip
    follow(journeys, visits, 110)
    assert [journeys.of(person) for person in "abx"] == ["a", "x", "x"]
    other = site()
    follow(other, [Visit("portao", "a", 0, 10), Visit("fundos", "x", 5, 90), Visit("portao", "a", 91, 99)], 110)
    assert [other.of(person) for person in "ax"] == ["a", "x"]


def test_who_never_moves_does_not_hide_the_one_who_does():
    journeys = site()
    guard = Visit("fundos", "porteiro", -600, 200, still=True)
    assert [change.news for change in follow(journeys, [*ROUND, guard], 70)] == ["new", "end"]
    # Ele se levanta logo depois que o outro foi embora: continua sendo ele.
    for step in range(50):
        at = 71 + step / 5
        journeys.see("fundos", at, [Seen("porteiro", -600, at)])
    assert journeys.of("porteiro") == "porteiro"


def test_leaving_one_camera_and_appearing_in_the_next_can_overlap_a_little():
    journeys = site()
    visits = [Visit("portao", "a", 0, 10), Visit("garagem", "b", 9.8, 20), Visit("quintal", "c", 20.1, 30)]
    follow(journeys, visits, 40)
    assert [journeys.of(person) for person in "abc"] == ["a"] * 3
    # Visto nas duas ao mesmo tempo por alguns segundos: são dois.
    other = site()
    follow(other, [Visit("portao", "a", 0, 10), Visit("garagem", "b", 7, 20)], 40)
    assert other.of("b") == "b"


def test_a_long_absence_ends_the_path():
    journeys = site()
    follow(journeys, [Visit("portao", "a", 0, 10), Visit("garagem", "b", 75, 80)], 90)
    assert journeys.of("b") == "b"


def test_a_camera_left_out_or_closed_does_not_count():
    assert follow(site(quintal=Place("Quintal", counts=False)), ROUND, 70) == []
    assert follow(site(portao=Place("Portão", counts=False)), ROUND, 70) == []


def test_the_camera_where_it_happens_gives_the_level_and_the_notice():
    changes = follow(site(portao=Place("Portão", "suspect", notify=False)), ROUND, 70)
    assert (changes[0].occurrence.level, changes[0].occurrence.notify) == ("suspect", False)


def test_going_around_all_night_is_a_single_event():
    journeys = site()
    visits = [
        Visit(CAMERAS[number % 3], f"p{number}", number * 15, number * 15 + 10) for number in range(40)
    ]  # fmt: skip
    changes = follow(journeys, visits, 620)
    assert {change.occurrence.number for change in changes} == {1}
    assert sum(change.news == "new" for change in changes) == 1


def test_the_path_survives_a_restart():
    saved: TypeAdapter[Memory] = TypeAdapter(Memory)
    first = site()
    follow(first, ROUND[:3], 42)
    second = site()
    second.memory = saved.validate_json(saved.dump_json(first.memory))
    changes = [
        change for camera, at, people in images(ROUND, 70) if at >= 42 for change in second.see(camera, at, people)
    ]
    assert [change.news for change in changes] == ["new", "end"]
    assert second.of("d") == "a"


def test_the_path_is_forgotten():
    journeys = site()
    follow(journeys, ROUND, 70)
    journeys.forget(70 + 3601)
    assert journeys.memory.owners == {}
    assert journeys.memory.traces == {}
    assert journeys.memory.journey is None
