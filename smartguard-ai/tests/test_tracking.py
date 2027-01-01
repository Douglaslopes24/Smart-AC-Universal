"""Rastreamento, trajetória e consultas puras: objetos desenhados com números, sem modelo nem vídeo."""

import math
import random

import pytest

from backend.detection.yolo import Detection
from backend.tracking.bytetrack import ByteTracker
from backend.tracking.ground import Ground
from backend.tracking.kalman import BoxFilter
from backend.tracking.trail import Trail

SIZE = (640, 360)


def person(x: float, y: float = 100, height: float = 120, score: float = 0.9, kind: str = "person") -> Detection:
    """``x`` e ``y`` são o centro da caixa."""
    return Detection(kind, score, (x - height * 0.2, y - height / 2, height * 0.4, height))


def play(tracker: ByteTracker, scenes, fps: float = 5, start: float = 1000):
    return [tracker.update(scene, start + index / fps, SIZE) for index, scene in enumerate(scenes)]


def test_one_person_keeps_the_same_number_while_walking():
    tracker = ByteTracker()
    steps = play(tracker, [[person(50 + 15 * i)] for i in range(30)])
    assert {track.number for step in steps for track in step.tracks} == {1}
    assert sum(len(step.started) for step in steps) == 1
    assert steps[0].tracks == []  # uma imagem só ainda não prova nada
    assert len(steps[1].tracks) == 1


def test_a_single_false_detection_never_becomes_an_object():
    tracker = ByteTracker()
    steps = play(tracker, [[person(300)], *[[] for _ in range(20)], [person(500)], *[[] for _ in range(20)]])
    assert not any(step.tracks or step.ended for step in steps)
    assert not tracker.undecided


def test_weak_detections_need_more_proof():
    tracker = ByteTracker()
    steps = play(tracker, [[person(300, score=0.47)] for _ in range(4)])
    assert [len(step.tracks) for step in steps] == [0, 0, 1, 1]


def test_two_people_crossing_keep_their_numbers():
    tracker = ByteTracker()
    numbers = []
    for i in range(41):
        left, right = person(100 + 10 * i, 180), person(500 - 10 * i, 200)
        # No cruzamento, quem está atrás fica encoberto por três imagens.
        seen = [right] if 19 <= i <= 21 else [left, right]
        step = tracker.update(seen, i / 5, SIZE)
        numbers.append({round(track.box[0]): track.number for track in step.tracks})
    first, last = numbers[5], numbers[-1]
    assert first[min(first)] == last[max(last)]
    assert first[max(first)] == last[min(last)]
    assert tracker.next_number == 3


def test_someone_running_is_followed_at_a_low_frame_rate():
    """A 5 imagens por segundo, quem corre atravessa mais do que a própria largura entre uma e outra."""
    tracker = ByteTracker()
    steps = play(tracker, [[person(20 + 55 * i, height=100)] for i in range(11)])
    assert {track.number for step in steps for track in step.tracks} == {1}


def test_someone_hidden_for_two_seconds_comes_back_with_the_same_number():
    tracker = ByteTracker()
    walking = [[person(100 + 8 * i)] for i in range(15)]
    hidden = [[] for _ in range(10)]
    back = [[person(100 + 8 * i)] for i in range(25, 35)]
    play(tracker, walking + hidden)
    # Enquanto não é visto, continua na conta, marcado como encoberto.
    assert [(track.number, track.visible) for track in tracker.tracks] == [(1, False)]
    steps = play(tracker, back, start=1000 + 25 / 5)
    assert {(track.number, track.visible) for step in steps for track in step.tracks} == {(1, True)}


def test_low_scores_keep_a_known_person_but_never_start_a_new_one():
    tracker = ByteTracker()
    steps = play(tracker, [[person(200)]] * 5 + [[person(200, score=0.2), person(450, score=0.2)]] * 10)
    assert {track.number for step in steps for track in step.tracks} == {1}
    assert steps[-1].tracks[0].visible


def test_a_person_is_never_matched_to_a_vehicle():
    tracker = ByteTracker()
    play(tracker, [[person(200)]] * 5)
    step = play(tracker, [[person(200, kind="car")]] * 5, start=1001)[-1]
    assert sorted((track.number, track.kind) for track in step.tracks) == [(1, "person"), (2, "car")]


def test_the_kind_is_decided_by_vote():
    tracker = ByteTracker()
    step = play(tracker, [[person(200, kind="car")]] * 8 + [[person(200, kind="truck")]] * 3)[-1]
    assert [(track.number, track.kind) for track in step.tracks] == [(1, "car")]


def test_irregular_timing_does_not_lose_anyone():
    """A análise acontece quando há processador livre: o intervalo entre as imagens muda o tempo todo."""
    source = random.Random(7)
    tracker, at, numbers = ByteTracker(), 0.0, set()
    for _ in range(80):
        at += source.choice([0.1, 0.2, 0.3, 0.6])
        step = tracker.update([person(40 + 30 * at, 150 + 3 * math.sin(at))], at, SIZE)
        numbers |= {track.number for track in step.tracks}
    assert numbers == {1}


def test_leaving_and_ending():
    tracker = ByteTracker()
    steps = play(tracker, [[person(560 + 16 * i)] for i in range(6)] + [[] for _ in range(20)])
    ended = [(index, track.number) for index, step in enumerate(steps) for track in step.ended]
    # Saiu andando pela borda: termina logo, sem esperar os segundos de quem foi só encoberto.
    assert ended and ended[0][0] <= 10
    assert len(ended) == 1
    play(tracker, [[person(100)]] * 3, start=2000)
    assert [track.number for track in tracker.finish()] == [2]
    assert tracker.tracks == []


def test_numbers_continue_after_a_restart():
    assert play(ByteTracker(first_number=41), [[person(100)]] * 3)[-1].tracks[0].number == 41


def test_the_filter_learns_the_speed_and_slows_down_when_blind():
    box = BoxFilter((100, 100, 40, 100))
    for i in range(1, 11):
        box.advance(0.2)
        box.correct((100 + 10 * i, 100, 40, 100))
    assert box.velocity[0] == pytest.approx(50, rel=0.15)
    before = box.box[0]
    box.advance(1)
    assert 25 < box.box[0] - before < 50
    box.advance(60)
    assert box.box[0] - before < 90  # não atravessa a imagem sozinho
    assert box.doubt() > 1


# ---------------------------------------------------------------- trajetória


def walk(
    trail: Trail, seconds: float, speed: tuple[float, float], *, fps: float = 5, start: float = 0, at=(0.1, 0.5)
):
    """Anda na imagem. ``speed`` em larguras e alturas da imagem por segundo. Pessoa com 0,3 da altura."""
    for i in range(round(seconds * fps) + 1):
        x, y = at[0] + speed[0] * i / fps, at[1] + speed[1] * i / fps
        trail.add(start + i / fps, (x, y, 0.06, 0.3))
    return x, y


def test_walking_speed_distance_and_direction():
    trail = Trail(16 / 9, 1.7)
    # 1,4 m/s com uma pessoa de 1,7 m ocupando 0,3 da altura: 0,247 alturas por segundo, 0,139 larguras.
    walk(trail, 5, (0.139, 0))
    assert trail.speed == pytest.approx(1.4, rel=0.05)
    assert trail.top_speed == pytest.approx(1.4, rel=0.05)
    assert trail.distance == pytest.approx(7, rel=0.1)
    assert trail.moved == pytest.approx(7, rel=0.05)
    assert trail.heading == 0
    assert trail.still < 1


def test_running_is_told_apart_from_walking():
    trail = Trail(16 / 9, 1.7)
    walk(trail, 2, (-0.4, 0), at=(0.95, 0.5))
    assert trail.top_speed == pytest.approx(4, rel=0.1)
    assert trail.heading == 180


class Camera:
    """Câmera de verdade no papel: presa a ``height`` metros, inclinada para baixo, com lente comum."""

    def __init__(self, height: float, tilt: float, focal: float = 1.0) -> None:
        self.height, self.focal = height, focal
        self.cos, self.sin = math.cos(math.radians(tilt)), math.sin(math.radians(tilt))

    def _pixel(self, side: float, up: float, far: float) -> tuple[float, float]:
        drop = self.height - up
        depth = far * self.cos + drop * self.sin
        return self.focal * side / depth, 0.5 + self.focal * (drop * self.cos - far * self.sin) / depth

    def see(self, side: float, far: float, tall: float = 1.7) -> tuple[float, float, float, float]:
        """Caixa de uma pessoa parada em um ponto do chão, em metros. Imagem de 16:9."""
        x, foot = self._pixel(side, 0, far)
        _, top = self._pixel(side, tall, far)
        height = foot - top
        return x * 9 / 16 + 0.5 - height * 0.1, top, height * 0.2, height


def taught(camera: Camera, near: float, far: float, seed: int = 1) -> Ground:
    source, ground = random.Random(seed), Ground()
    for _ in range(150):
        _, top, _, height = camera.see(0, source.uniform(near, far), source.gauss(1.7, 0.08))
        ground.learn(top, height * source.gauss(1, 0.03))
    return ground


CAMERAS = [(Camera(3, 20), 5, 15), (Camera(2.5, 15), 4, 12), (Camera(6, 30), 9, 25), (Camera(4, 25, 1.3), 7, 18)]


@pytest.mark.parametrize(("camera", "near", "far"), CAMERAS)
@pytest.mark.parametrize("speed", [1.4, 4.0])
@pytest.mark.parametrize("direction", [0, 45, 90, 135, 180, 270])
def test_speed_is_right_in_every_direction_once_the_camera_learned_the_ground(camera, near, far, speed, direction):
    """Não basta andar de lado: quem corre em direção à câmera também precisa ser reconhecido."""
    source, trail = random.Random(direction), Trail(16 / 9, 1.7, taught(camera, near, far))
    middle, angle = (near + far) / 2, math.radians(direction)
    for i in range(round(0.7 * (far - near) / speed * 5)):
        away = speed * (i / 5) - 0.35 * (far - near)
        box = camera.see(away * math.cos(angle), middle - away * math.sin(angle))
        trail.add(i / 5, tuple(value * source.gauss(1, 0.006) for value in box))
    assert trail.top_speed == pytest.approx(speed, rel=0.45)
    assert (trail.top_speed > 2.2) == (speed > 2.2)
    assert trail.heading is not None
    assert abs((trail.heading - direction + 180) % 360 - 180) < 30


def test_the_ground_is_learned_from_few_people_and_survives_a_restart():
    camera = Camera(3, 20)
    ground = taught(camera, 5, 15)
    assert ground.ready
    for far in (6, 10, 14):
        _, top, _, height = camera.see(0, far)
        assert ground.expected(top + height) == pytest.approx(height, rel=0.1)
    assert ground.expected(ground.horizon + 0.001) is None  # no horizonte não há medida
    again = Ground(ground.dump())
    assert (again.slope, again.horizon) == pytest.approx((ground.slope, ground.horizon), rel=0.02)
    assert len(ground.dump()) <= 16 * 40


def test_the_ground_is_not_guessed():
    """Todos no mesmo lugar, ou alturas sem relação com a posição: melhor não saber do que errar."""
    source, same, chaos = random.Random(2), Ground(), Ground()
    for _ in range(300):
        same.learn(0.5 + source.gauss(0, 0.01), 0.2)
        chaos.learn(source.uniform(0, 0.4), source.choice([0.05, 0.5]))
    assert not same.ready
    assert not chaos.ready


def test_a_camera_pointed_elsewhere_learns_again():
    before, after = Camera(3, 20), Camera(7, 35)
    ground = taught(before, 5, 15)
    source = random.Random(4)
    for _ in range(900):
        _, top, _, height = after.see(0, source.uniform(7, 25))
        ground.learn(top, height)
    _, top, _, height = after.see(0, 15)
    assert ground.expected(top + height) == pytest.approx(height, rel=0.12)


def test_someone_cut_by_the_bottom_edge_is_placed_by_the_head():
    camera = Camera(3, 20)
    ground = taught(camera, 4, 15)
    _, top, _, height = camera.see(0, 2.4)
    assert top + height > 1.05
    assert ground.foot_of(top, 1 - top) == pytest.approx(top + height, rel=0.1)


def test_entering_cut_by_the_border_is_not_running():
    """Quem entra pela borda cresce depressa na imagem. Antes desta proteção, isso virava alguém a 11 m/s."""
    for ground in (Ground(), taught(Camera(3, 20), 5, 15)):
        trail = Trail(16 / 9, 1.7, ground)
        for i in range(25):
            top = 0.98 - 0.02 * i
            trail.add(i / 5, (0.5, top, 0.08, min(0.45, 1 - top)))
        assert trail.top_speed < 2.5


def test_standing_still_counts_time_and_has_no_direction():
    source, trail = random.Random(3), Trail(16 / 9, 1.7)
    for i in range(150):
        trail.add(i / 5, (0.5 + source.gauss(0, 0.002), 0.5 + source.gauss(0, 0.004), 0.06, 0.3))
    assert trail.still > 29
    assert trail.still_total == pytest.approx(29.8, abs=0.3)
    assert trail.heading is None
    assert trail.moved < 0.5
    assert trail.distance < 1.5
    assert trail.top_speed < 0.3


def test_one_wrong_box_does_not_change_the_speed():
    trail = Trail(16 / 9, 1.7)
    for i in range(30):
        wrong = i == 15
        trail.add(i / 5, (0.1 + 0.02 * i + 0.1 * wrong, 0.5, 0.06, 0.3 - 0.15 * wrong))
    assert trail.top_speed == pytest.approx(0.1 * 16 / 9 / 0.3 * 1.7, rel=0.15)


def test_stopping_and_leaving_again():
    trail = Trail(16 / 9, 1.7)
    x, y = walk(trail, 4, (0.1, 0))
    for i in range(1, 51):
        trail.add(4 + i / 5, (x, y, 0.06, 0.3))
    assert 9.5 < trail.still < 12
    walk(trail, 2, (0.1, 0), start=14.2, at=(x, y))
    assert trail.still < 2
    assert 9 < trail.still_total < 12.5


def test_a_long_stay_keeps_the_whole_path_with_less_detail():
    trail = Trail(16 / 9, 1.7)
    for i in range(2 * 3600):
        trail.add(i, (0.5 + 0.3 * math.sin(i / 300), 0.5, 0.06, 0.3))
    assert len(trail.path) <= 160
    assert trail.path[0][0] == 0
    assert trail.path[-1][0] == (2 * 3600 - 1) * 1000
    gaps = [b[0] - a[0] for a, b in zip(trail.path, trail.path[1:], strict=False)]
    assert max(gaps) <= 4 * min(gaps[:-1])
