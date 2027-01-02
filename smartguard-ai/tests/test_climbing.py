"""Escalada, método experimental: quem sobe ou desce no mesmo lugar, e tudo o que se parece com isso e não é."""

import pytest

from tests.walkers import Camera, Stage, Walker, walk

LOW = Camera(3, 20)
YARD = Camera(4, 25)
TALL = Camera(5, 30)
# Alta e inclinada demais: a altura de alguém acima do chão quase não muda a imagem.
MAST = Camera(8, 40)
WALL = (0.0, 9.0)


def over_the_wall(top: float = 2.2, *, leaves: bool = True) -> Walker:
    """Chega andando ao pé do muro, sobe, fica um instante em cima e some do outro lado."""
    arrive = walk((-5, 9), WALL, 8.0)
    foot = arrive.path[1][0]
    ends = [(foot + 4.5, top)] if leaves else [(foot + 4.5, top), (foot + 5.5, 0)]
    climbs = [(foot + 1, 0), (foot + 3, top), *ends]
    end = climbs[-1][0] if leaves else arrive.path[-1][0]
    return Walker([*arrive.path[:2], (end, WALL)], climbs=climbs)


@pytest.mark.parametrize("camera", [LOW, YARD, TALL])
def test_someone_climbing_a_wall_is_noticed(camera):
    log = Stage(camera=camera).play(over_the_wall())
    event = log.one("climbing")
    assert (event.stage, event.level, event.details["way"]) == ("suspicion", "suspect", "up")
    assert event.details["meters"] == pytest.approx(2.2, abs=0.3)
    assert "intrusion" not in log.rules


def test_someone_dropping_into_the_yard_is_noticed():
    """Aparece em cima do muro, vindo de fora, pula e sai andando."""
    path = [(0.0, WALL), (3.5, WALL), (8.0, (5.0, 9.0))]
    log = Stage().play(Walker(path, climbs=[(0, 2), (2, 2), (2.6, 0)]))
    event = log.one("climbing")
    assert (event.details["way"], event.stage) == ("down", "suspicion")
    assert event.details["meters"] == pytest.approx(2, abs=0.3)


def test_up_and_down_is_a_single_event():
    event = Stage().play(over_the_wall(leaves=False)).one("climbing")
    assert event.details["way"] == "over"


def test_it_can_be_turned_off_and_follows_the_camera():
    assert Stage(off=frozenset({"climbing"})).play(over_the_wall()).rules == []
    assert Stage(enabled=False).play(over_the_wall()).rules == []
    event = Stage(level="info", notify=False).play(over_the_wall()).one("climbing")
    assert (event.level, event.notify) == ("attention", False)
    # Um método experimental não gera alerta crítico sozinho.
    assert Stage(level="critical").play(over_the_wall()).one("climbing").level == "suspect"


def raises(tall: float, start: float, end: float) -> list[tuple[float, float, float]]:
    """A caixa cresce para cima, sem tirar os pés do chão."""
    return [(start, end, 1 - tall)]


@pytest.mark.parametrize(
    ("what", "walker"),
    [
        ("anda para longe", walk((0, 6), (0, 20))),
        ("anda em direção à câmera", walk((1, 20), (1, 6))),
        ("atravessa", walk((-8, 9), (8, 9))),
        ("corre para longe", walk((0, 6), (2, 18), speed=4)),
        ("agacha e levanta", walk((-3, 9), WALL, 12.0, (3, 9), crouched=[(5, 9, 0.4)])),
        ("levanta os braços", walk((-3, 9), WALL, 12.0, (3, 9), crouched=raises(1.3, 5, 9))),
        ("some da cintura para baixo", walk((-3, 9), WALL, 12.0, (3, 9), legless=[(5, 9, 0.5)])),
        ("é criança", walk((-6, 9), (6, 9), tall=1.15)),
        ("é alto", walk((-6, 9), (6, 9), tall=1.98)),
        ("salta", walk((-3, 9), WALL, 6.0, climbs=[(5, 0), (5.3, 0.6), (5.6, 0)])),
        ("sobe em um degrau alto", walk((-3, 9), WALL, 9.0, climbs=[(5, 0), (5.5, 0.5), (11, 0.5)])),
        ("sobe uma escada para o lado", walk((-4, 9), (0, 9), (4.5, 9), 4.0, climbs=[(3.1, 0), (6.6, 3), (11, 3)])),
        ("desce uma escada", walk((4.5, 9), (0, 9), (-4, 9), climbs=[(0, 3), (3.5, 0)])),
        ("fica em uma sacada", walk((0, 9), (3, 9), 20.0, climbs=[(0, 2.8), (30, 2.8)])),
        ("duas pessoas vistas como uma", walk((0, 8), 20.0, crouched=raises(1.7, 4, 14))),
        ("a caixa pula de quem está perto para quem está longe", Walker(
            [(0, (0, 8)), (5, (0, 8)), (5.1, (0.2, 12)), (10, (0.2, 12)), (10.1, (0, 8)), (15, (0, 8))]
        )),
    ],
)  # fmt: skip
@pytest.mark.parametrize("camera", [LOW, YARD, TALL, MAST])
def test_everyday_movement_is_not_climbing(what, walker, camera):
    assert "climbing" not in Stage(camera=camera).play(walker).rules, what


def test_without_a_measure_of_the_ground_nothing_is_said():
    assert Stage(learned=False).play(over_the_wall()).rules == []
    assert Stage(camera=MAST).play(over_the_wall()).rules == []
