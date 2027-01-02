"""Observação do ambiente em uma câmera, com o modelo trocado por uma resposta combinada.

O modelo de verdade é conferido em ``test_model.py``.
"""

import json
import uuid
from pathlib import Path

import numpy as np
import pytest

from backend.cameras import options
from backend.cameras.sources import Source
from backend.database.models import Camera
from backend.detection import policy
from backend.detection.frames import Frame
from backend.detection.models import Model, ModelCard, available
from backend.detection.policy import lookout_plan, plan_for
from backend.detection.watch import Watch
from backend.detection.yolo import analysis_shape
from backend.environmental.catalog import HAZARDS
from backend.environmental.lookout import Lookout, Sighting
from backend.environmental.model import HazardModel
from backend.environmental.policy import CameraEnvironment, watched
from backend.zones.ignored import Area, Ignored
from tests.test_detection import Direct

CAMERA = uuid.UUID(int=9)
SHAPE = analysis_shape(16 / 9, 320)
# A grade do modelo para uma imagem de 320 x 192: um pedaço a cada 16 pontos.
GRID = (12, 20)
START = 1_000_000.0


def image(level: int = 90) -> np.ndarray:
    return np.full((SHAPE.height, SHAPE.width), level, np.uint8)


def frame(luma: np.ndarray, at: float) -> Frame:
    colour = np.full(SHAPE.width * SHAPE.height // 2, 128, np.uint8)
    return Frame(np.concatenate([luma.ravel(), colour]), at)


class Scene:
    """Uma câmera observada. ``now`` é o que o modelo responde."""

    def __init__(self, *hazards: str) -> None:
        self.now = np.zeros((len(HAZARDS), *GRID), np.float32)
        self.calls: list[float] = []
        self.told: list[Sighting] = []
        self.at = START
        self.item = Lookout(CAMERA, SHAPE, Direct(), self._examine, self.told.append)  # type: ignore[arg-type]
        self.item.hazards = frozenset(hazards or HAZARDS)  # type: ignore[arg-type]

    def _examine(self, _: np.ndarray) -> np.ndarray:
        self.calls.append(self.at)
        return self.now

    def sees(self, hazard: str, rows: slice, columns: slice, score: float) -> None:
        self.now[HAZARDS.index(hazard), rows, columns] = score  # type: ignore[arg-type]

    def nothing(self) -> None:
        self.now[:] = 0

    def play(self, seconds: float, change: np.ndarray | None = None) -> None:
        for _ in range(round(seconds * 5)):
            self.at += 0.2
            self.item.receive(frame(image(), self.at), change)

    def pace(self, since: float) -> float:
        """Segundos entre uma imagem avaliada e a seguinte."""
        calls = [at for at in self.calls if at >= since]
        return (calls[-1] - calls[0]) / (len(calls) - 1)


# ---------------------------------------------------------------- ritmo e mensagens


def test_looks_more_often_while_there_is_something():
    scene = Scene()
    scene.play(30)
    assert scene.pace(START) == pytest.approx(3, abs=0.25)
    scene.sees("fire", slice(5, 7), slice(3, 5), 0.8)
    began = scene.at
    scene.play(20)
    assert scene.pace(began + 3.2) == pytest.approx(1, abs=0.1)
    # Continua atento por um tempo depois que some, e volta ao ritmo de descanso.
    scene.nothing()
    gone = scene.at
    scene.play(18)
    assert scene.pace(gone) == pytest.approx(1, abs=0.1)
    scene.play(30)
    assert scene.pace(gone + 25) == pytest.approx(3, abs=0.25)


def test_tells_what_it_saw_and_that_it_is_still_looking():
    scene = Scene()
    scene.play(60)
    # Nada para contar: só um sinal de vida a cada dez segundos, mais ou menos.
    assert 5 <= len(scene.told) <= 7
    assert all(not sighting.seen for sighting in scene.told)

    scene.told.clear()
    scene.sees("fire", slice(5, 7), slice(3, 5), 0.81)
    scene.sees("smoke", slice(0, 1), slice(0, 1), 0.14)  # pouco demais para contar
    scene.play(5)
    message = scene.told[-1].message()
    cells = [5 * 20 + 3, 5 * 20 + 4, 6 * 20 + 3, 6 * 20 + 4]
    assert message["fire"] == [[cell, 81, 0.0] for cell in cells]
    assert (message["size"], message["camera"]) == ((20, 12), CAMERA)
    assert "smoke" not in message and message["at"] == round(scene.calls[-1] * 1000)
    assert scene.item.peaks == {"fire": 0.81, "smoke": 0.14, "water": 0.0}

    # Quem decide precisa saber que sumiu, sem esperar o sinal de vida.
    scene.nothing()
    scene.told.clear()
    scene.play(3)
    assert len(scene.told) >= 2 and not any(sighting.seen for sighting in scene.told)


def test_only_what_was_asked_is_looked_for():
    scene = Scene("smoke")
    scene.now[:] = 0.9
    scene.play(3)
    assert [*scene.told[-1].seen] == ["smoke"] and [*scene.item.peaks] == ["smoke"]
    scene.item.hazards = frozenset()
    calls = len(scene.calls)
    scene.play(20)
    assert len(scene.calls) == calls


def test_ignored_areas_hide_only_the_chosen_hazards():
    """Uma churrasqueira à esquerda: o fogo dela não conta, mas a fumaça sim."""
    scene = Scene()
    left = ((0.0, 0.0), (0.5, 0.0), (0.5, 1.0), (0.0, 1.0))
    scene.item.ignored = Ignored((Area(left, frozenset({"fire"})),))
    scene.sees("fire", slice(6, 7), slice(0, 20), 0.9)
    scene.sees("smoke", slice(2, 3), slice(0, 20), 0.9)
    scene.play(3)
    seen = scene.told[-1].seen
    assert [cell % 20 for cell, *_ in seen["fire"]] == [*range(10, 20)]
    assert len(seen["smoke"]) == 20
    # O que foi ignorado também não aparece como a maior certeza da câmera.
    scene.sees("fire", slice(6, 7), slice(10, 20), 0.0)
    scene.play(3)
    assert "fire" not in scene.told[-1].seen
    assert scene.item.peaks["fire"] == 0.15


def test_measures_how_much_each_piece_moves():
    """Uma chama treme. A lâmpada ao lado, não. O chuvisco da câmera não conta como movimento."""
    scene = Scene()
    scene.sees("fire", slice(4, 5), slice(2, 3), 0.9)
    scene.sees("fire", slice(4, 5), slice(15, 16), 0.9)
    change = np.full((90, 160), 4.0, np.float32)
    change[30:38, 16:24] = 34
    scene.play(8, change)
    (flame, lamp) = scene.told[-1].seen["fire"]
    assert flame[0] % 20 == 2 and 20 <= flame[2] <= 31
    assert lamp[0] % 20 == 15 and lamp[2] == 0


def test_a_clock_set_backwards_and_a_lost_video():
    scene = Scene()
    scene.sees("fire", slice(0, 1), slice(0, 1), 0.9)
    scene.play(10)
    scene.at -= 3600
    calls = len(scene.calls)
    scene.play(5)
    assert len(scene.calls) - calls >= 4
    scene.item.forget()
    assert scene.item.peaks == {}
    calls = len(scene.calls)
    scene.play(0.2)
    assert len(scene.calls) == calls + 1


def test_a_failure_is_noticed_and_forgotten():
    scene = Scene()
    scene.item.examine = lambda _: 1 / 0  # type: ignore[assignment,return-value]
    with pytest.raises(ZeroDivisionError):
        scene.play(1)
    assert scene.item.broken
    scene.item.examine = scene._examine
    scene.play(4)
    assert not scene.item.broken


# ---------------------------------------------------------------- modelo


def card(name: str, family: str, labels: list[str], **more) -> ModelCard:
    values = {"title": name, "file": f"{name}.onnx", "sha256": "", "license": "", "source": "", **more}
    return ModelCard(name=name, family=family, labels=labels, **values)  # type: ignore[arg-type]


class Answers:
    device, library = "cpu", "teste"

    def __init__(self) -> None:
        self.images: list[np.ndarray] = []

    def prepare(self, height: int, width: int) -> None: ...

    def run(self, images: np.ndarray) -> np.ndarray:
        self.images.append(images)
        _, _, height, width = images.shape
        return np.stack([np.full((height // 16, width // 16), value, np.float32) for value in (0.1, 0.7)])[None]


def test_the_model_answers_in_the_order_the_system_uses():
    runtime = Answers()
    model = HazardModel(Model(card("a", "environment", ["smoke", "fire"], stride=16), Path("a.onnx")), runtime)
    found = model.examine(np.zeros((190, 321, 3), np.uint8))
    # A imagem é ajustada à medida que o modelo aceita, e o que ele não conhece fica em zero.
    assert runtime.images[0].shape == (1, 3, 192, 320)
    assert found.shape == (3, 12, 20)
    assert [round(float(layer.max()), 2) for layer in found] == [0.7, 0.1, 0.0]
    bright = np.full((192, 320, 3), 255, np.uint8)
    bright[..., 1:] = 0
    model.examine(bright)
    assert runtime.images[1][0, 0].min() == 1 and runtime.images[1][0, 1].max() == 0
    with pytest.raises(ValueError, match="não conhece"):
        HazardModel(Model(card("b", "environment", ["gato"]), Path("b.onnx")), runtime)


def test_models_of_each_family_are_listed_apart(tmp_path):
    for name, family in (("pessoas", "yolo"), ("fogo", "environment")):
        (tmp_path / f"{name}.onnx").write_bytes(b"x")
        (tmp_path / f"{name}.json").write_text(json.dumps(card(name, family, ["x"]).model_dump()))
    assert [*available(tmp_path)] == ["pessoas"]
    assert [*available(tmp_path, family="environment")] == ["fogo"]


# ---------------------------------------------------------------- câmera


@pytest.fixture
def sources(monkeypatch):
    both = {"main": Source("p", "rtsp://x"), "sub": Source("s", "rtsp://y")}
    monkeypatch.setattr(policy, "camera_sources", lambda _: both)


def camera(**changes) -> Camera:
    streams = {"main": {"width": 1920, "height": 1080, "fps": 20}, "sub": {"width": 640, "height": 360, "fps": 10}}
    values = {"enabled": True, "options": {}, "streams": streams}
    return Camera(id=CAMERA, name="Cozinha", **{**values, **changes})


def test_what_each_camera_looks_for():
    assert watched(camera()) == {"fire": "normal", "smoke": "normal"}
    chosen = camera()
    options.write(chosen, "environment", CameraEnvironment(fire="off", smoke="high", water="low"))
    assert watched(chosen) == {"smoke": "high", "water": "low"}
    assert watched(camera(enabled=False)) == {}


async def test_the_environment_uses_the_images_of_the_detection(sources):
    """Com a detecção ligada, a mesma imagem serve aos dois. Sem ela, a câmera é aberta com menos imagens."""
    alone = lookout_plan(camera(), "rtsp://central")
    assert (alone.fps, alone.longest, alone.kinds) == (2, 640, frozenset())
    assert alone.address == plan_for(camera(), "rtsp://central").address  # type: ignore[union-attr]
    assert alone.step == 2  # de 10 imagens por segundo para 5: o FFmpeg já descarta metade

    seen: list[float] = []
    calls: list[str] = []

    def detect(*_):
        calls.append("detecção")
        return []

    watch = Watch(alone, "Cozinha", SHAPE, Direct(), detect, lambda _: None)  # type: ignore[arg-type]
    watch._receive(frame(image(), START))  # ainda sem o modelo do ambiente
    watch.lookout = Lookout(
        CAMERA, SHAPE, Direct(), lambda _: seen.append(1) or np.zeros((3, *GRID)), lambda _: None  # type: ignore
    )  # fmt: skip
    watch.lookout.hazards = frozenset({"fire"})
    rng = np.random.default_rng(1)
    for number in range(40):
        noisy = image() + rng.integers(0, 120, (SHAPE.height, SHAPE.width), np.uint8)
        watch._receive(frame(noisy, START + 1 + number / 2))
    assert calls == []  # nem com muito movimento
    assert 6 <= len(seen) <= 8
    assert watch.lookout._stir is not None
    await watch.stop()
    assert watch.lookout._stir is None
