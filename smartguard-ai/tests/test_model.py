"""O modelo de verdade, com os pesos de verdade: abre, acha pessoas e põe as caixas no lugar certo.

Os pesos não ficam no repositório. Para rodar: ``TEST_MODELS_DIR=<pasta> pytest -m model``. A pasta é a que
``models/export.py`` gera, a mesma que vai dentro da imagem do serviço de análise.

A cena é desenhada aqui mesmo. Assim o teste não depende de foto de ninguém nem de licença de imagem.
"""

import os
from pathlib import Path

import cv2
import numpy as np
import pytest

from backend.detection.catalog import KINDS
from backend.detection.models import available
from backend.detection.runtime import OnnxRuntime, OpenVinoRuntime, open_runtime
from backend.detection.yolo import YoloDetector, iou_matrix

MODELS = available(Path(os.environ.get("TEST_MODELS_DIR", "/models")))
pytestmark = [
    pytest.mark.model,
    pytest.mark.skipif(not MODELS, reason="sem os pesos: defina TEST_MODELS_DIR"),
]

WIDTH, HEIGHT = 640, 384
# Posição, pé e altura de cada pessoa desenhada, em pixels, e as cores da roupa.
PEOPLE = [(150, 330, 200, (60, 90, 160), (40, 45, 60)), (420, 300, 150, (170, 60, 50), (60, 60, 65))]


def draw_person(image: np.ndarray, x: int, foot: int, height: int, shirt: tuple, trousers: tuple) -> None:
    unit, skin = height / 8, (205, 160, 130)

    def at(side: float, up: float) -> tuple[int, int]:
        return round(x + side * unit), round(foot - up * unit)

    def limb(start: tuple, end: tuple, color: tuple, width: float) -> None:
        cv2.line(image, at(*start), at(*end), color, max(1, round(width * unit)), cv2.LINE_AA)

    def oval(up: float, wide: float, tall: float, color: tuple, first: int = 0, last: int = 360) -> None:
        cv2.ellipse(
            image, at(0, up), (round(wide * unit), round(tall * unit)), 0, first, last, color, -1, cv2.LINE_AA
        )

    oval(0.05, 1.4, 0.3, (70, 70, 72))  # sombra
    for side in (-1, 1):
        limb((side * 0.42, 3.9), (side * 0.55, 0.35), trousers, 0.85)
        limb((side * 0.5, 0.2), (side * 0.85, 0.15), (30, 30, 30), 0.42)
        limb((side * 1.0, 6.3), (side * 1.25, 4.9), shirt, 0.55)
        limb((side * 1.25, 4.8), (side * 1.2, 3.8), skin, 0.38)
    body = np.array([at(-1.15, 6.6), at(1.15, 6.6), at(0.9, 3.7), at(-0.9, 3.7)])
    cv2.fillConvexPoly(image, body, shirt, cv2.LINE_AA)
    limb((0, 6.9), (0, 6.5), skin, 0.5)
    oval(7.35, 0.45, 0.6, skin)
    oval(7.55, 0.5, 0.48, (50, 35, 25), 180, 360)  # cabelo


def scene(people: list[tuple]) -> np.ndarray:
    """Céu, chão, ruído de câmera e as pessoas pedidas, em RGB."""
    image = np.zeros((HEIGHT, WIDTH, 3), np.uint8)
    image[:170] = np.linspace((150, 180, 215), (200, 215, 228), 170)[:, None]
    image[170:] = np.linspace((120, 120, 118), (150, 150, 146), HEIGHT - 170)[:, None]
    for person in people:
        draw_person(image, *person)
    noise = np.random.default_rng(1).normal(0, 5, image.shape)
    return cv2.GaussianBlur((image + noise).clip(0, 255).astype(np.uint8), (3, 3), 0)


@pytest.fixture(params=[OpenVinoRuntime, OnnxRuntime], ids=["openvino", "onnxruntime"])
def detector(request) -> YoloDetector:
    model = next(iter(MODELS.values()))
    model.verify()
    return YoloDetector(model, request.param(model.path, 1))


@pytest.mark.parametrize("longest", [640, 416])
def test_people_are_found_in_the_right_place(detector, longest):
    shape = detector.shape(WIDTH / HEIGHT, longest)
    image = cv2.resize(scene(PEOPLE), (shape.width, shape.height), interpolation=cv2.INTER_AREA)
    found = [item for item in detector.detect(image, shape, KINDS) if item.score > 0.2]
    assert [item.kind for item in found] == ["person", "person"]
    scale = longest / WIDTH
    expected = [(x - 0.19 * tall, foot - tall, x + 0.19 * tall, foot + 0.03 * tall) for x, foot, tall, *_ in PEOPLE]
    boxes = [(x, y, x + width, y + height) for x, y, width, height in (item.box for item in found)]
    overlap = iou_matrix(np.array(expected) * scale, np.array(boxes))
    assert overlap.max(axis=1).min() > 0.8
    assert set(overlap.argmax(axis=1)) == {0, 1}


def test_an_empty_scene_has_nobody(detector):
    shape = detector.shape(WIDTH / HEIGHT, 640)
    assert [item for item in detector.detect(scene([]), shape, KINDS) if item.score > 0.2] == []


def test_only_what_was_asked_is_returned(detector):
    shape = detector.shape(WIDTH / HEIGHT, 640)
    assert detector.detect(scene(PEOPLE), shape, {"car", "dog"}) == []


def test_without_a_video_card_the_processor_takes_over():
    """Pedir uma placa que não existe não pode derrubar a análise: ela segue no processador, com aviso."""
    runtime, warning = open_runtime(next(iter(MODELS.values())).path, 1, "nvidia")
    assert runtime.device == "cpu"
    assert warning
