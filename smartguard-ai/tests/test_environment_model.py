"""O modelo de fogo, fumaça e água, com os pesos de verdade e fotos de verdade (``data/ambiente/CREDITOS.md``)."""

import json
import uuid
from pathlib import Path

import cv2
import numpy as np
import pytest

from backend.detection.frames import Frame
from backend.detection.models import available
from backend.detection.motion import MotionDetector
from backend.detection.runtime import OnnxRuntime, OpenVinoRuntime
from backend.detection.yolo import analysis_shape
from backend.environmental.catalog import HAZARDS
from backend.environmental.lookout import Lookout, Sighting
from backend.environmental.model import HazardModel
from backend.environmental.policy import PlacePlan
from backend.environmental.surroundings import Surroundings
from tests.test_detection import Direct

HERE = Path(__file__).parent
MODEL = available(HERE.parent / "models", family="environment")["ambiente-v1"]
pytestmark = pytest.mark.model
CAMERA = uuid.UUID(int=5)
FRAMES_PER_SECOND = 5


def photo(name: str) -> np.ndarray:
    image = cv2.imread(str(HERE / "data" / "ambiente" / f"{name}.jpg"))
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


@pytest.fixture(params=[OpenVinoRuntime, OnnxRuntime], ids=["openvino", "onnxruntime"])
def hazards(request) -> HazardModel:
    MODEL.verify()
    return HazardModel(MODEL, request.param(MODEL.path, 1))


def look(model: HazardModel, name: str, longest: int) -> dict[str, np.ndarray]:
    image = photo(name)
    shape = analysis_shape(image.shape[1] / image.shape[0], longest)
    image = cv2.resize(image, (shape.width, shape.height), interpolation=cv2.INTER_AREA)
    return dict(zip(HAZARDS, model.examine(image), strict=True))


@pytest.mark.parametrize("longest", [640, 416])
@pytest.mark.parametrize(("name", "hazard"), [("fogo", "fire"), ("fumaca", "smoke"), ("alagamento", "water")])
def test_each_hazard_is_seen_where_it_is(hazards, name, hazard, longest):
    found = look(hazards, name, longest)[hazard]
    assert found.max() > 0.75
    rows, columns = found.shape
    row, column = (int(i) for i in np.unravel_index(found.argmax(), found.shape))
    x, y = (column + 0.5) / columns, (row + 0.5) / rows
    # Nas fotos: a chama fica ao centro, a fumaça no alto e a água embaixo.
    left, top, right, bottom = {
        "fire": (0.25, 0.3, 0.7, 0.9), "smoke": (0.1, 0, 0.9, 0.6), "water": (0, 0.4, 1, 1),
    }[hazard]  # fmt: skip
    assert left <= x <= right and top <= y <= bottom, (x, y)


@pytest.mark.parametrize("longest", [640, 416])
def test_an_ordinary_place_shows_no_hazard(hazards, longest):
    found = look(hazards, "garagem", longest)
    assert {hazard: round(float(scores.max()), 2) for hazard, scores in found.items() if scores.max() > 0.35} == {}


class Filmed:
    """Uma câmera parada que filma uma das fotos, com o chuvisco de uma câmera de verdade."""

    def __init__(self, model: HazardModel, name: str) -> None:
        self.picture = photo(name)
        height, width = self.picture.shape[:2]
        self.shape = analysis_shape(width / height, 416)
        self.motion, self.random = MotionDetector(), np.random.default_rng(3)
        self.around, self.events, self.at = Surroundings(), [], 1_800_000_000.0
        watch = dict.fromkeys(HAZARDS, "normal")
        list(self.around.replace([PlacePlan(str(CAMERA), "Garagem", None, watch)], []))  # type: ignore[arg-type]
        self.lookout = Lookout(CAMERA, self.shape, Direct(), model.examine, self._hear)  # type: ignore[arg-type]
        self.lookout.hazards = frozenset(HAZARDS)

    def _hear(self, sighting: Sighting) -> None:
        message = json.dumps(sighting.message(), default=str)
        for notice in self.around.hear({"c": str(CAMERA), "d": message}):
            if notice.change.news == "new":
                self.events.append(notice.change.occurrence.rule)

    def play(self, seconds: float, sway: bool = False) -> list[str]:
        """``sway``: as partes claras e quentes da foto balançam e mudam de brilho, como uma chama."""
        flame = (self.picture[:, :, 0] > 190) & (self.picture[:, :, 2] < 130)
        flame = cv2.dilate(flame.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
        for _ in range(round(seconds * FRAMES_PER_SECOND)):
            self.at += 1 / FRAMES_PER_SECOND
            image = self.picture.astype(np.float32)
            if sway:
                moved = np.roll(image, self.random.integers(-4, 5, 2), axis=(0, 1)) * self.random.uniform(0.75, 1.2)
                image[flame] = moved[flame]
            image = cv2.resize(image, (self.shape.width, self.shape.height), interpolation=cv2.INTER_AREA)
            image += self.random.normal(0, 2, image.shape)
            picture = cv2.cvtColor(image.clip(0, 255).astype(np.uint8), cv2.COLOR_RGB2YUV_I420)
            frame = Frame(picture.ravel(), self.at)
            self.motion.look(frame.luma(self.shape), frame.at)
            self.lookout.receive(frame, self.motion.change)
        return self.events


def test_from_the_image_to_the_alert(hazards):
    """O caminho inteiro: imagem, modelo, movimento, persistência e acontecimento."""
    assert "fire" in Filmed(hazards, "fogo").play(20, sway=True)


def test_a_picture_of_fire_on_the_wall_is_not_fire(hazards):
    """Uma chama se mexe. Um cartaz, não."""
    assert "fire" not in Filmed(hazards, "fogo").play(30)


def test_an_ordinary_place_gives_no_alert(hazards):
    assert Filmed(hazards, "garagem").play(30) == []
