"""Cores da roupa: o que medem, quando são confiáveis e como evitam que o rastreador troque uma pessoa por outra."""

import random

import numpy as np
import pytest

from backend.detection.watch import dressed
from backend.detection.yolo import Detection
from backend.tracking import look
from backend.tracking.bytetrack import ByteTracker
from backend.tracking.likeness import COMPATIBLE, SAME, alike, by_chance, plain

SIZE = (640, 360)
RED, BLUE, BLACK, GREY, WHITE = (190, 40, 40), (40, 70, 180), (20, 20, 22), (110, 110, 112), (235, 235, 235)
JEANS = (60, 80, 130)
GRASS, WALL = (90, 120, 60), (190, 185, 170)


def scene(*people, background=GRASS, light: float = 1.0, seed: int = 3) -> np.ndarray:
    """Imagem em RGB. Cada pessoa é (caixa, cor do tronco, cor das pernas)."""
    image = np.zeros((SIZE[1], SIZE[0], 3), np.float32) + background
    for (x, y, width, height), torso, legs in people:
        left, right = int(x + width * 0.22), int(x + width * 0.78)
        rows = [int(y + height * part) for part in (0, 0.14, 0.5, 1)]
        image[rows[0] : rows[1], int(x + width * 0.35) : int(x + width * 0.65)] = (200, 160, 130)
        image[rows[1] : rows[2], left:right] = torso
        image[rows[2] : rows[3], left:right] = legs
    noise = np.random.default_rng(seed).normal(0, 6, image.shape)
    return (image * light + noise).clip(0, 255).astype(np.uint8)


def colors(box, torso, legs, **options) -> np.ndarray:
    return look.measure(scene((box, torso, legs), **options), [box])


def likeness(a: np.ndarray, b: np.ndarray) -> float:
    return float(look.similarity(a, b)[0, 0])


def test_the_same_clothes_look_the_same_elsewhere():
    here = colors((100, 80, 50, 130), RED, JEANS)
    for box, options in (
        ((400, 150, 60, 160), {}),
        ((400, 200, 26, 70), {"background": WALL}),
        ((300, 100, 50, 130), {"light": 0.75}),
    ):
        assert likeness(here, colors(box, RED, JEANS, seed=9, **options)) >= 0.9
    assert here.shape == (1, look.SIZE)
    assert here.sum() == pytest.approx(2)


@pytest.mark.parametrize("other", [(BLUE, JEANS), (RED, WHITE), (BLACK, BLACK), (GREY, JEANS)])
def test_other_clothes_look_different(other):
    box = (100, 80, 50, 130)
    assert likeness(colors(box, RED, JEANS), colors(box, *other)) < 0.75


def test_clothes_of_the_color_of_the_background_are_not_erased():
    box = (100, 80, 50, 130)
    hidden = colors(box, WALL, WALL, background=WALL)
    assert hidden.sum() == pytest.approx(2, abs=0.01)
    assert likeness(hidden, colors(box, WALL, WALL, background=GRASS)) > 0.8


def test_the_text_between_services_keeps_the_answer():
    box = (100, 80, 50, 130)
    people = [colors(box, *wears) for wears in ((RED, JEANS), (BLUE, WHITE), (BLACK, BLACK), (RED, BLACK))]
    for a in people:
        for b in people:
            assert alike(look.encode(a[0]), look.encode(b[0])) == pytest.approx(likeness(a, b), abs=0.005)
    # Preto da cabeça aos pés é mais comum do que vermelho com jeans.
    assert plain(look.encode(people[2][0])) > plain(look.encode(people[0][0])) + 0.3


def test_coincidences_are_expected_in_a_crowd():
    assert by_chance(0, 1) == 0
    assert by_chance(0.5, 0) == 1
    assert by_chance(0.1, 2) == pytest.approx(0.00468, abs=1e-4)
    assert by_chance(3, 2) > 0.8


def test_only_who_is_seen_whole_is_measured():
    """Cortado pela borda, longe demais ou encoberto por alguém: a cor poderia ser a do vizinho."""
    whole, cut, far = (200.0, 80.0, 50.0, 130.0), (0.0, 80.0, 40.0, 130.0), (500.0, 60.0, 8.0, 20.0)
    front, behind = (300.0, 90.0, 50.0, 130.0), (320.0, 85.0, 50.0, 125.0)
    found = [Detection("person", 0.9, box) for box in (whole, cut, far, front, behind)]
    found += [Detection("car", 0.9, (400, 200, 150, 90)), Detection("person", 0.15, (205, 85, 48, 120))]
    result = dressed(found, scene())
    assert [item.look is not None for item in result] == [True, *[False] * 6]
    assert [item.box for item in result] == [item.box for item in found]
    assert dressed([], scene()) == []


def person(x: float, wears: np.ndarray | None, noise: random.Random, height: float = 120) -> Detection:
    seen = None if wears is None else np.abs(wears[0] * [noise.gauss(1, 0.1) for _ in wears[0]])
    return Detection("person", 0.9, (x - height * 0.2, 100, height * 0.4, height), look=seen)


@pytest.mark.parametrize("dress", [True, False])
def test_two_people_who_meet_and_turn_back_keep_their_numbers(dress):
    """Eles se aproximam, um encobre o outro e cada um volta para o seu lado. Pela posição, teriam se cruzado."""
    box, noise, tracker = (100, 80, 50, 130), random.Random(2), ByteTracker()
    red, blue = (colors(box, RED, JEANS), colors(box, BLUE, WHITE)) if dress else (None, None)
    owners: dict[int, set[str]] = {}
    for i in range(50):
        gap = 200 - 10 * i if i < 20 else 10 * (i - 28) if i >= 28 else 0
        pair = [("red", 320 - gap, red), ("blue", 320 + gap, blue)]
        if gap <= 10:
            pair = pair[:1]
        overlapped = gap < 40
        step = tracker.update(
            [person(x, None if overlapped else wears, noise) for _, x, wears in pair], i / 5, SIZE
        )
        for track in step.tracks:
            if gap >= 60 and track.visible:
                name = min(pair, key=lambda item: abs(item[1] - track.box[0] - track.box[2] / 2))[0]
                owners.setdefault(track.number, set()).add(name)
    mixed = any(len(names) > 1 for names in owners.values())
    # Sem a roupa, este é o caso em que os números se trocam. É isso que a cor resolve.
    assert mixed is not dress


def test_a_stranger_in_the_same_place_gets_a_new_number():
    box, noise, tracker = (100, 80, 50, 130), random.Random(2), ByteTracker()
    red, blue = colors(box, RED, JEANS), colors(box, BLUE, WHITE)
    for i in range(20):
        tracker.update([person(300, red, noise)], i / 5, SIZE)
    for i in range(22, 40):
        step = tracker.update([person(302, blue, noise)], i / 5, SIZE)
    assert [(track.number, track.visible) for track in step.tracks] == [(2, True)]


def test_walking_into_the_shade_is_not_becoming_someone_else():
    box, noise, tracker = (100, 80, 50, 130), random.Random(2), ByteTracker()
    for i in range(60):
        light = 1.0 if i < 25 else max(0.4, 1 - 0.1 * (i - 24))
        step = tracker.update([person(40 + 9 * i, colors(box, RED, JEANS, light=light), noise)], i / 5, SIZE)
    assert [track.number for track in step.tracks] == [1]


def test_the_limits_are_in_order():
    """Semelhança que junta quem sumiu por instantes é mais tolerante do que a que conta quem volta depois."""
    assert 0.65 < COMPATIBLE < SAME < 1
