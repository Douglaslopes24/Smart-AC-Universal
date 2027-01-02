"""Análise de imagens sem modelo de verdade: quando analisar, o que fazer com o resultado e o que mostrar.

O modelo real é conferido em ``test_model.py``, e o caminho completo, com vídeo de verdade, nos testes de navegador.
"""

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import threading
import time
import uuid
from dataclasses import replace

import cv2
import numpy as np
import pytest

from backend.cameras import options
from backend.database.models import Camera
from backend.detection import frames, runtime, watch
from backend.detection.catalog import KINDS, kinds_of
from backend.detection.frames import LATE, Frame, FrameSource, LagMeter, Pace, explain
from backend.detection.models import Model, ModelCard, available
from backend.detection.motion import MotionDetector
from backend.detection.policy import CameraDetection, WatchPlan, choose_stream, plan_for
from backend.detection.pool import AnalysisPool
from backend.detection.visits import Scene
from backend.detection.watch import Watch
from backend.detection.worker import workers_for
from backend.detection.yolo import Detection, YoloDetector, analysis_shape, suppress
from backend.zones.ignored import Area, Ignored

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="Precisa do FFmpeg")
CAMERA = uuid.UUID(int=7)
PLAN = WatchPlan(CAMERA, "rtsp://central/x", kinds_of(["person", "vehicle"]), 0.45, 320, 16 / 9, 5, 1, 1)
SHAPE = analysis_shape(PLAN.aspect, PLAN.longest)


# ---------------------------------------------------------------- imagem e modelo


@pytest.mark.parametrize(
    ("aspect", "longest", "expected"),
    [
        (16 / 9, 640, (640, 360, 640, 384)),
        (4 / 3, 640, (640, 480, 640, 480)),
        (9 / 16, 640, (360, 640, 384, 640)),  # câmera em pé
        (16 / 9, 416, (416, 234, 416, 256)),
        (100, 640, (640, 160, 640, 160)),  # medida absurda não vira imagem de uma linha
    ],
)
def test_the_image_keeps_the_shape_of_the_camera(aspect, longest, expected):
    shape = analysis_shape(aspect, longest)
    assert (shape.width, shape.height, shape.input_width, shape.input_height) == expected


def test_repeated_boxes_are_removed_and_neighbours_stay():
    boxes = np.array([[0, 0, 10, 20], [1, 0, 11, 20], [8, 0, 18, 20]], np.float32)
    assert suppress(boxes, np.array([0.8, 0.9, 0.7]), 0.6) == [1, 2]


LABELS = ["person", "kite", "car", "truck"]


class FakeRuntime:
    """Devolve a saída combinada, no formato do modelo."""

    device, library = "cpu", "teste"

    def __init__(self, output: np.ndarray) -> None:
        self.output, self.images = output, []

    def prepare(self, height, width): ...

    def run(self, images):
        self.images.append(images)
        return self.output[None]


def detector(output: np.ndarray, tmp_path) -> YoloDetector:
    card = ModelCard(
        name="teste",
        title="Teste",
        family="yolo",
        file="teste.onnx",
        sha256="",
        license="",
        source="",
        labels=LABELS,
    )
    return YoloDetector(Model(card, tmp_path / "teste.onnx"), FakeRuntime(output))


def raw(*rows: tuple[float, float, float, float, str, float]) -> np.ndarray:
    """Centro, tamanho, tipo e certeza de cada posição, na saída completa do modelo."""
    table = np.zeros((4 + len(LABELS), len(rows) + 20), np.float32)
    for column, (x, y, width, height, label, score) in enumerate(rows):
        table[:4, column] = x, y, width, height
        table[4 + LABELS.index(label), column] = score
    return table


def test_reads_the_output_and_takes_the_border_off(tmp_path):
    # Imagem de 320x180 dentro de uma entrada de 320x192: seis linhas de borda em cima.
    found = detector(raw((100, 96, 40, 100, "person", 0.9), (102, 97, 40, 100, "person", 0.8)), tmp_path).detect(
        np.zeros((180, 320, 3), np.uint8), SHAPE, PLAN.kinds
    )
    assert [(item.kind, round(item.score, 2), item.box) for item in found] == [("person", 0.9, (80, 40, 40, 100))]


def test_one_vehicle_is_never_two_objects_and_unwanted_kinds_are_ignored(tmp_path):
    output = raw(
        (100, 96, 80, 50, "car", 0.7), (101, 96, 80, 50, "truck", 0.6),
        (200, 60, 20, 20, "kite", 0.95), (250, 96, 30, 80, "person", 0.05),
    )  # fmt: skip
    found = detector(output, tmp_path).detect(np.zeros((180, 320, 3), np.uint8), SHAPE, PLAN.kinds)
    assert [item.kind for item in found] == ["car"]
    only_people = detector(output, tmp_path).detect(np.zeros((180, 320, 3), np.uint8), SHAPE, {"person"})
    assert only_people == []


def test_reads_models_that_already_remove_repetitions(tmp_path):
    rows = np.array([[80, 46, 120, 146, 0.9, 0], [10, 10, 30, 30, 0.8, 1], [0, 0, 0, 0, 0, 0]], np.float32)
    found = detector(rows, tmp_path).detect(np.zeros((180, 320, 3), np.uint8), SHAPE, PLAN.kinds)
    assert [(item.kind, item.box) for item in found] == [("person", (80, 40, 40, 100))]


def test_boxes_never_leave_the_image(tmp_path):
    found = detector(raw((310, 180, 60, 80, "person", 0.9)), tmp_path).detect(
        np.zeros((180, 320, 3), np.uint8), SHAPE, PLAN.kinds
    )
    x, y, width, height = found[0].box
    assert x + width <= 320
    assert y + height <= 180


def test_model_files_are_checked_before_use(tmp_path, caplog):
    file = tmp_path / "leve.onnx"
    file.write_bytes(b"pesos")
    card = {
        "name": "leve", "title": "Leve", "family": "yolo", "file": file.name, "license": "x", "source": "y",
        "labels": LABELS, "size": 1, "sha256": hashlib.sha256(b"pesos").hexdigest(),
    }  # fmt: skip
    (tmp_path / "leve.json").write_text(json.dumps(card))
    (tmp_path / "pesado.json").write_text(json.dumps({**card, "name": "pesado", "size": 9}))
    (tmp_path / "fora.json").write_text(json.dumps({**card, "name": "fora", "file": "../fora.onnx"}))
    (tmp_path / "quebrado.json").write_text("{")
    found = available(tmp_path, tmp_path / "nao-existe")
    assert [*found] == ["leve", "pesado"]
    assert found["leve"].known == {0: "person", 2: "car", 3: "truck"}
    found["leve"].verify()
    file.write_bytes(b"peso")
    with pytest.raises(ValueError, match="não confere"):
        found["leve"].verify()


def test_falls_back_to_the_processor_and_says_so(tmp_path, monkeypatch):
    class Works(FakeRuntime):
        def __init__(self, path, workers, target="CPU"):
            self.device = "cpu"

    def breaks(path, workers, target="cpu"):
        raise RuntimeError("sem placa")

    monkeypatch.setattr(runtime, "_candidates", lambda device: ["nvidia", "openvino"])
    monkeypatch.setattr(runtime, "OnnxRuntime", breaks)
    monkeypatch.setattr(runtime, "OpenVinoRuntime", Works)
    opened, warning = runtime.open_runtime(tmp_path / "x.onnx", 2, "nvidia")
    assert opened.device == "cpu"
    assert "NVIDIA não está disponível" in warning
    assert runtime.open_runtime(tmp_path / "x.onnx", 2, "auto")[1] is None
    monkeypatch.setattr(runtime, "OpenVinoRuntime", breaks)
    with pytest.raises(RuntimeError, match="Nenhuma biblioteca"):
        runtime.open_runtime(tmp_path / "x.onnx", 2)


# ---------------------------------------------------------------- movimento


class Scenery:
    """Cena parada com chuvisco, como a de uma câmera barata à noite."""

    def __init__(self, noise: float = 2, seed: int = 1) -> None:
        self.source = np.random.default_rng(seed)
        self.base = cv2.GaussianBlur(self.source.integers(30, 120, (360, 640)).astype(np.float32), (0, 0), 12)
        self.noise = noise

    def image(self, *things: tuple[int, int, int, int, int], light: float = 0) -> np.ndarray:
        picture = self.base + light
        for x, y, width, height, tone in things:
            picture[y : y + height, x : x + width] = tone
        return np.clip(picture + self.source.normal(0, self.noise, picture.shape), 0, 255).astype(np.uint8)


def settled(scene: Scenery, *things: tuple[int, int, int, int, int]) -> MotionDetector:
    detector = MotionDetector()
    for i in range(50):
        detector.look(scene.image(*things), i / 5)
    return detector


@pytest.mark.parametrize("noise", [1, 4, 8])
def test_motion_ignores_noise_and_changes_of_light(noise):
    scene = Scenery(noise)
    detector = settled(scene)
    assert {detector.look(scene.image(light=0.4 * i), 10 + i / 5) for i in range(60)} == {"none"}


def test_the_clock_of_the_camera_becomes_usual():
    """Quase toda câmera escreve a hora na imagem. Isso não pode manter a IA ocupada o dia inteiro."""
    scene, source = Scenery(2), np.random.default_rng(5)
    detector = settled(scene)
    found = []
    for i in range(5 * 180):
        if i % 5 == 0:
            digit = [(600 + 4 * int(x), 8 + 4 * int(y), 4, 4, 235) for x, y in source.integers(0, 4, (6, 2))]
        found.append(detector.look(scene.image(*digit), 10 + i / 5))
    assert found[:150].count("new") > 75  # no começo ainda é novidade
    assert found[-300:].count("new") <= 15
    assert found[-300:].count("usual") > 150
    # E alguém passando continua sendo novidade.
    walk = [detector.look(scene.image(*digit, (100 + 8 * i, 150, 20, 60, 200)), 190 + i / 5) for i in range(20)]
    assert walk.count("new") >= 18


@pytest.mark.parametrize("noise", [1, 4])
def test_motion_sees_someone_walking_even_far_and_dark(noise):
    scene = Scenery(noise)
    detector = settled(scene)
    # 12 x 36 pixels em 640 x 360: uma pessoa longe, pouco mais escura que o fundo.
    tone = int(scene.base[150:190].mean()) - 25
    seen = [detector.look(scene.image((100 + 6 * i, 150, 12, 36, tone)), 10 + i / 5) for i in range(30)]
    assert seen[1:].count("new") >= 26


def test_motion_stops_calling_once_someone_stands_still():
    scene = Scenery(2)
    detector = settled(scene)
    seen = [detector.look(scene.image((300, 120, 40, 120, 200)), 10 + i / 5) for i in range(40)]
    assert set(seen[:5]) == {"new"}
    assert set(seen[7:]) == {"none"}


def test_motion_starts_again_when_the_image_changes_size_or_the_clock_goes_back():
    detector = MotionDetector()
    assert detector.look(np.zeros((360, 640), np.uint8), 100) == "new"
    assert detector.look(np.zeros((360, 640), np.uint8), 101) == "none"
    assert detector.look(np.zeros((480, 640), np.uint8), 102) == "new"
    assert detector.look(np.zeros((480, 640), np.uint8), 103) == "none"
    assert detector.look(np.zeros((480, 640), np.uint8), 50) == "new"


# ---------------------------------------------------------------- cadência, atraso e leitura do vídeo


@pytest.mark.parametrize(("camera", "wanted"), [(25, 5), (15, 5), (10, 5), (12, 5), (5, 5), (3, 5), (30, 15)])
def test_pace_uses_evenly_spaced_images(camera, wanted):
    pace = Pace(wanted)
    times = [i / camera for i in range(camera * 20)]
    taken = [at for at in times if pace.take(at)]
    assert len(taken) / 20 == pytest.approx(min(camera, wanted), rel=0.08)
    gaps = np.diff(taken)
    assert gaps.max() <= 2 / min(camera, wanted)


def test_pace_survives_a_clock_set_backwards():
    pace = Pace(5)
    assert all(pace.take(5000 + i / 5) for i in range(10))
    assert pace.take(1000)
    assert sum(pace.take(1000 + i / 10) for i in range(1, 51)) in range(23, 28)


def test_lag_is_measured_and_recovered():
    lag = LagMeter()
    for second in range(10):
        lag.update(second * 1.01, second)  # relógio da câmera 1 % adiantado
    assert lag.seconds == 0
    for second in range(10):
        lag.update(10 + 0.5 * second, 10 + second)  # metade da velocidade
    assert lag.seconds == pytest.approx(4.4, abs=0.3)
    for second in range(20):
        lag.update(15 + 1.4 * second, 20 + second)  # recuperou
    assert lag.seconds == 0
    lag.update(15, 41)  # horário do vídeo saltou: não é atraso
    assert lag.seconds == 0


def test_the_command_reads_little_and_never_touches_the_recording():
    plan = replace(PLAN, step=2)
    line = " ".join(frames.command(plan, SHAPE))
    assert "framestep=2,scale=320:180" in line
    assert "-rtsp_transport tcp" in line
    assert line.count("rtsp://") == 1
    assert "-hwaccel" not in line
    assert "-hwaccel vaapi -hwaccel_device /dev/dri/renderD128" in " ".join(frames.command(plan, SHAPE, "vaapi"))


@pytest.mark.parametrize(
    ("error", "message"),
    [
        ("Connection to tcp://go2rtc:8554 failed: Connection refused", "A central de vídeo não está respondendo."),
        ("method DESCRIBE failed: 404 Not Found", "A câmera não entregou vídeo."),
        ("timed out", "A câmera parou de enviar vídeo."),
        ("coisa estranha", "A análise foi interrompida e vai recomeçar."),
    ],
)
def test_the_reason_is_told_in_plain_words(error, message):
    assert explain(error) == message


@pytest.fixture
def from_file(tmp_path, monkeypatch):
    """Lê de um arquivo no lugar da câmera, no ritmo de um vídeo ao vivo."""
    video = tmp_path / "camera.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=10:d=4", "-pix_fmt", "yuv420p",
         "-c:v", "libx264", "-preset", "ultrafast", "-g", "10", str(video)],
        check=True,
    )  # fmt: skip
    original = frames.command

    def local(plan, shape, decoder=""):
        line = original(plan, shape, decoder)
        start = line.index("-rtsp_transport")
        del line[start : start + 4]
        line.insert(line.index("-i"), "-re")
        return line

    monkeypatch.setattr(frames, "command", local)
    return replace(PLAN, address=str(video))


@needs_ffmpeg
async def test_images_arrive_at_the_asked_rate_and_the_end_is_reported(from_file):
    got: list[Frame] = []
    source = FrameSource(from_file, SHAPE, got.append)
    began = time.monotonic()
    reason = await source.run()
    assert 3 < time.monotonic() - began < 8
    assert explain(reason) == "A câmera parou de enviar vídeo."
    assert source.received == 40
    assert 18 <= len(got) <= 22
    assert got[0].planes(SHAPE).shape == (270, 320)
    assert got[0].luma(SHAPE).shape == (180, 320)
    assert len({id(frame.data) for frame in got}) == len(got)  # nenhuma imagem é reaproveitada
    assert source.lag.seconds < 1


@needs_ffmpeg
async def test_no_image_is_held_back(tmp_path, monkeypatch):
    """Cada imagem sai assim que a seguinte chega. Segurar mais do que isso atrasaria todos os alertas."""
    film = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=10:d=6", "-pix_fmt", "yuv420p",
         "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency", "-x264-params", "aud=1:keyint=10",
         "-f", "h264", "-"],
        check=True, capture_output=True,
    ).stdout  # fmt: skip
    mark = b"\0\0\0\1\x09"  # começo de cada imagem
    images = [mark + part for part in film.split(mark)[1:]]
    assert len(images) == 60
    wire = tmp_path / "ao-vivo"
    os.mkfifo(wire)
    original = frames.command

    def local(plan, shape, decoder=""):
        line = original(plan, shape, decoder)
        start = line.index("-rtsp_transport")
        line[start : start + 4] = ["-f", "h264"]
        return line

    monkeypatch.setattr(frames, "command", local)
    source = FrameSource(replace(PLAN, address=str(wire)), SHAPE, lambda frame: None)
    hang_up = threading.Event()

    def send() -> None:
        with wire.open("wb", buffering=0) as line:
            for image in images:
                line.write(image)
                time.sleep(0.01)
            hang_up.wait(10)

    sender = threading.Thread(target=send, daemon=True)
    sender.start()
    task = asyncio.create_task(source.run())
    try:
        async with asyncio.timeout(6):
            while source.received < len(images) - 1:
                await asyncio.sleep(0.02)
    except TimeoutError:
        pytest.fail(f"{len(images) - 1 - source.received} imagens ficaram presas")
    finally:
        hang_up.set()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@needs_ffmpeg
async def test_the_moment_is_when_the_image_arrived(from_file):
    got: list[Frame] = []
    began = time.time()
    await FrameSource(replace(from_file, held=5.0), SHAPE, got.append).run()
    assert -5 < got[0].at - began < -3


@needs_ffmpeg
async def test_a_stalled_or_late_video_is_dropped(from_file, monkeypatch):
    monkeypatch.setattr(frames, "STALL_SECONDS", 0)
    blocked = threading.Event()
    source = FrameSource(from_file, SHAPE, lambda frame: blocked.wait(3))
    assert await source.run() == "timed out"
    monkeypatch.setattr(frames, "STALL_SECONDS", 20)
    source = FrameSource(from_file, SHAPE, lambda frame: None)
    source.lag.seconds = 9
    source.lag.update = lambda *_: 0  # type: ignore[method-assign]
    assert await source.run() == LATE


@needs_ffmpeg
async def test_cancelling_leaves_no_program_behind(from_file):
    source = FrameSource(from_file, SHAPE, lambda frame: None)
    task = asyncio.create_task(source.run())
    while not source.received:
        await asyncio.sleep(0.05)
    process = source._process
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert process.returncode is not None


# ---------------------------------------------------------------- fila


def test_each_camera_has_one_image_waiting_and_none_is_starved():
    pool, done, gate = AnalysisPool(1), [], threading.Event()
    pool.submit("trava", gate.wait)
    time.sleep(0.05)
    assert pool.submit("a", lambda: done.append("a1"))
    assert pool.submit("b", lambda: done.append("b1"))
    assert not pool.submit("a", lambda: done.append("a2"))  # a1 foi trocada, sem perder o lugar na fila
    gate.set()
    pool.run_alone("fim", lambda: None)
    deadline = time.monotonic() + 2
    while len(done) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert done == ["a2", "b1"]
    pool.close()


def test_one_camera_is_never_analysed_twice_at_the_same_time():
    pool, running, most, lock = AnalysisPool(4), 0, 0, threading.Lock()

    def job():
        nonlocal running, most
        with lock:
            running += 1
            most = max(most, running)
        time.sleep(0.005)
        with lock:
            running -= 1

    for _ in range(60):
        pool.submit("a", job)
        time.sleep(0.002)
    assert pool.run_alone("a", job)
    assert most == 1
    assert 0 < pool.load() <= 1
    pool.close()


def test_an_error_does_not_stop_the_queue(caplog):
    pool, done = AnalysisPool(1), threading.Event()
    pool.submit("a", lambda: 1 / 0)
    time.sleep(0.05)
    pool.submit("b", done.set)
    assert done.wait(2)
    assert "Falha na análise" in caplog.text
    pool.close()


def test_one_core_is_left_for_the_rest():
    assert [workers_for(cores) for cores in (1, 2, 4, 8, 32)] == [1, 1, 3, 7, 8]


# ---------------------------------------------------------------- ajustes por câmera


def camera(**changes) -> Camera:
    values = {
        "id": CAMERA, "name": "Entrada", "enabled": True, "options": {},
        "streams": {
            "main": {"width": 1920, "height": 1080, "fps": 20},
            "sub": {"width": 704, "height": 480, "fps": 20},
        },
    }  # fmt: skip
    return Camera(**{**values, **changes})


def test_detail_chooses_the_stream():
    streams = {"main": {"width": 2560}, "sub": {"width": 640}}
    assert [choose_stream(streams, detail) for detail in ("light", "normal", "high")] == ["sub", "sub", "main"]
    assert choose_stream({"sub": {"width": 1280}}, "high") == "sub"


def test_objects_are_stored_in_one_order():
    given = CameraDetection(objects=["animal", "person", "person"])
    assert given.objects == ["person", "animal"]
    with pytest.raises(ValueError, match="at least 1"):
        CameraDetection(objects=[])
    everything = CameraDetection()
    assert CameraDetection(objects=[*reversed(everything.objects)]) == everything


def test_plan_follows_the_options_of_the_camera(monkeypatch):
    from backend.cameras.sources import Source
    from backend.detection import policy

    monkeypatch.setattr(
        policy, "camera_sources", lambda camera: {"main": Source("p", "rtsp://x"), "sub": Source("s", "rtsp://y")}
    )
    plan = plan_for(camera(), "rtsp://go2rtc:8554")
    assert plan is not None
    assert plan.address == "rtsp://go2rtc:8554/s?video"
    # A imagem secundária é 704x480, mas a cena de verdade é 16:9.
    assert plan.aspect == pytest.approx(16 / 9, abs=0.001)
    assert (plan.longest, plan.fps, plan.step, plan.start_score, plan.threads) == (640, 5, 2, 0.45, 1)
    assert {"person", "car", "dog"} <= plan.kinds
    assert "backpack" not in plan.kinds
    assert plan.held == 0.05  # uma imagem, a 20 por segundo

    chosen = camera()
    options.write(
        chosen, "detection", CameraDetection(objects=["person"], sensitivity="high", detail="high", fps=10)
    )
    plan = plan_for(chosen, "rtsp://go2rtc:8554")
    assert plan is not None
    assert plan.address.endswith("/p?video")
    assert (plan.longest, plan.fps, plan.step, plan.start_score, plan.threads) == (960, 10, 1, 0.3, 2)
    assert plan.kinds == {"person"}

    assert plan_for(camera(enabled=False), "") is None
    options.write(chosen, "detection", CameraDetection(enabled=False))
    assert plan_for(chosen, "") is None
    # Com imagens fora de ordem, a espera é maior. Uma medida um pouco diferente não recomeça a análise.
    disordered = {"sub": {"width": 640, "height": 360, "fps": 10, "reorder": 2}}
    assert plan_for(camera(streams=disordered), "").held == 0.3
    disordered["sub"]["fps"] = 10.1
    assert plan_for(camera(streams=disordered), "").held == 0.3
    # Câmera ainda não medida.
    assert plan_for(camera(streams={}), "").aspect == pytest.approx(16 / 9, abs=0.001)


# ---------------------------------------------------------------- acompanhamento de uma câmera


class Direct:
    """Analisa na hora, sem linhas de execução."""

    workers = 1

    def submit(self, key, job):
        job()
        return True

    def run_alone(self, key, job, seconds=0):
        job()
        return True


@pytest.fixture
async def watching():
    """Câmera com a IA trocada por uma lista de detecções. ``show`` faz chegar uma imagem."""
    scenes: list[Scene] = []
    now: dict = {"found": [], "calls": 0, "image": np.full((180, 320), 90, np.uint8)}

    def detect(image, shape, wanted):
        now["calls"] += 1
        return now["found"]

    item = Watch(PLAN, "Entrada", SHAPE, Direct(), detect, scenes.append)  # type: ignore[arg-type]

    def show(at: float, *places: float, motion: str = "new", kind: str = "person", height: float = 60):
        now["found"] = [Detection(kind, 0.9, (x, 60, 24, height)) for x in places]
        item._motion.look = lambda *_: motion  # type: ignore[method-assign]
        colour = np.full(SHAPE.width * SHAPE.height // 2, 128, np.uint8)
        item._receive(Frame(np.concatenate([now["image"].ravel(), colour]), at))

    yield item, show, scenes, now
    await item.stop()


async def test_the_model_rests_while_nothing_happens(watching):
    _, show, scenes, now = watching
    for i in range(50):
        show(1000 + i / 5, motion="none")
    # Dez segundos de cena vazia e parada: só a conferência de tempos em tempos.
    assert now["calls"] == 2
    for i in range(50, 55):
        show(1000 + i / 5, motion="new")
    assert now["calls"] == 7
    for i in range(55, 105):
        show(1000 + i / 5, motion="usual")
    assert 16 <= now["calls"] <= 18
    assert scenes == []


async def test_ignored_areas_hide_who_steps_on_them(watching):
    """Metade direita ignorada para pessoas. Muda com a análise andando, sem recomeçar nada."""
    item, show, scenes, _ = watching
    right = ((0.5, 0.0), (1.0, 0.0), (1.0, 1.0), (0.5, 1.0))
    item.ignored = Ignored((Area(right, frozenset({"person"})),))
    for i in range(5):
        show(1000 + i / 5, 250)
    assert not any(scene.tracks or scene.rows for scene in scenes)
    for i in range(5, 10):
        show(1000 + i / 5, 250, kind="car")
    assert [track["kind"] for track in scenes[-1].tracks] == ["car"]
    item._finish()
    # Da rua para o quintal: a pessoa só existe a partir do portão.
    for i in range(50):
        show(1010 + i / 5, 260 - 5 * i)
    (person,) = scenes[-1].tracks
    begin = next(row for scene in scenes for row in scene.rows if str(row.id) == person["id"])
    assert all(x + width / 2 < 0.5 for _, x, _, width, _ in begin.path)
    assert begin.started_at >= 1010 + (260 + 12 - 160) / 5 / 5
    # A zona passa a cobrir tudo: quem estava em cena some, e a passagem termina.
    item.ignored = Ignored((Area(((0, 0), (1, 0), (1, 1), (0, 1)), frozenset({"person"})),))
    for i in range(50, 65):
        show(1010 + i / 5, 10)
    assert scenes[-1].tracks == []
    assert scenes[-1].ended == [person["id"]]


async def test_hiding_the_legs_does_not_put_anyone_on_the_ignored_street(watching):
    """No quintal, atrás de um carro, só metade do corpo aparece, e a caixa termina em cima da rua."""
    item, show, scenes, _ = watching
    street = ((0.0, 0.0), (1.0, 0.0), (1.0, 0.55), (0.0, 0.55))
    item.ignored = Ignored((Area(street, frozenset({"person"})),))
    for i in range(20):
        show(1000 + i / 5, 100 + 2 * i)
    for i in range(20, 60):
        show(1000 + i / 5, 100 + 2 * i, height=32)
    (person,) = scenes[-1].tracks
    assert (person["n"], person["seen"]) == (1, True)
    assert person["foot"] == pytest.approx(120 / 180, abs=0.02)
    assert not any(scene.ended for scene in scenes)
    # Quem está mesmo na rua continua de fora.
    item._finish()
    for i in range(10):
        show(1020 + i / 5, 100 + 2 * i, height=32)
    assert scenes[-1].tracks == []


async def test_people_standing_still_are_checked_every_second(watching):
    item, show, scenes, now = watching
    for i in range(3):
        show(1000 + i / 5, 100)
    calls = now["calls"]
    for i in range(3, 53):
        show(1000 + i / 5, 100, motion="none")
    assert 9 <= now["calls"] - calls <= 11
    assert item.counts == {"person": 1}
    assert scenes[-1].tracks[0]["still"] >= 9


async def test_a_suspicion_is_confirmed_at_once(watching):
    item, show, scenes, now = watching
    show(1000, 100)
    assert scenes == []
    show(1000.2, 100, motion="none")  # sem esperar o próximo movimento
    assert now["calls"] == 2
    assert item.counts == {"person": 1}


async def test_what_is_told_about_each_person(watching):
    _, show, scenes, _ = watching
    for i in range(20):
        show(1000 + i / 5, 20 + 10 * i)
    last = scenes[-1]
    assert last.camera_id == CAMERA
    assert last.at == pytest.approx(1003.8)
    person = last.tracks[0]
    assert (person["n"], person["kind"], person["seen"], person["since"]) == (1, "person", True, 1_000_000)
    assert person["box"] == pytest.approx([210 / 320, 60 / 180, 24 / 320, 60 / 180], abs=0.02)
    assert person["speed"] == pytest.approx(50 / 60 * 1.7, rel=0.15)
    assert uuid.UUID(person["id"])

    for i in range(20, 60):
        show(1000 + i / 5)
    assert scenes[-1].tracks == []
    assert scenes[-1].ended == [person["id"]]
    rows = [row for scene in scenes for row in scene.rows]
    assert {row.id for row in rows} == {uuid.UUID(person["id"])}
    # Salva ao confirmar e ao terminar. Uma queda no meio perde no máximo 15 segundos.
    assert [row.active for row in rows] == [True, False]
    final = rows[-1]
    assert (final.started_at, final.ended_at) == (1000, pytest.approx(1003.8))
    assert final.heading == 0
    assert final.path[0][0] == 0
    assert final.moved == pytest.approx(190 / 60 * 1.7, rel=0.1)
    # Cena vazia não gera mais mensagens.
    count = len(scenes)
    show(1020)
    assert len(scenes) == count


async def test_an_animal_only_counts_once_it_moves(watching):
    """Um saco na grama passa por pássaro, e um arbusto por cachorro. Eles não saem do lugar."""
    item, show, scenes, _ = watching
    for i in range(50):
        show(1000 + i / 5, 100 + i % 3, kind="dog")
    assert item.counts == {}
    assert scenes == []
    for i in range(10):
        show(1010 + i / 5, 102 + 12 * i, kind="dog")
    assert item.counts == {"dog": 1}
    assert [row.kind for scene in scenes for row in scene.rows] == ["dog"]
    assert scenes[0].rows[0].started_at == 1000  # a visita começa quando ele apareceu, e não quando se mexeu
    for i in range(40):
        show(1012 + i / 5)
    assert item.counts == {}
    assert scenes[-1].ended and not scenes[-1].rows[0].active


async def test_a_bag_taken_for_an_animal_leaves_no_trace(watching):
    item, show, scenes, _ = watching
    for i in range(50):
        show(1000 + i / 5, 100, kind="bird")
    for i in range(40):
        show(1010 + i / 5)
    await item.stop()
    assert scenes == []


async def test_long_visits_are_saved_now_and_then(watching):
    _, show, scenes, _ = watching
    for i in range(5 * 40):
        show(1000 + i / 5, 100)
    saved = [row.ended_at - 1000 for scene in scenes for row in scene.rows]
    assert saved == pytest.approx([0.2, 15.2, 30.2], abs=0.21)


async def test_the_best_picture_is_kept(watching):
    _, show, scenes, now = watching
    now["image"] = np.tile(np.linspace(110, 150, 320).astype(np.uint8), (180, 1))
    show(1000, 297)  # encostado na borda: aparece cortado
    show(1000.2, 297)
    for i in range(2, 30):
        show(1000 + i / 5, 297 - 8 * i)
    show(1040)
    photos = [row.photo for scene in scenes for row in scene.rows if row.photo]
    assert len(photos) == 2
    first, best = (cv2.imdecode(np.frombuffer(photo, np.uint8), cv2.IMREAD_GRAYSCALE) for photo in photos)
    assert best.shape == (76, 40)
    assert best.mean() < first.mean()  # foi trocada pela foto em que aparece por inteiro


async def test_a_lost_camera_ends_everyone(watching):
    item, show, scenes, _ = watching
    for i in range(10):
        show(1000 + i / 5, 100, 220)
    item._finish()
    assert scenes[-1].tracks == []
    assert len(scenes[-1].ended) == 2
    assert all(not row.active for row in scenes[-1].rows)
    assert item.counts == {}
    for i in range(3):
        show(1100 + i / 5, 100)
    assert scenes[-1].tracks[0]["n"] == 3  # números não se repetem


async def test_a_clock_set_backwards_starts_over(watching):
    _, show, scenes, _ = watching
    for i in range(10):
        show(5000 + i / 5, 100)
    for i in range(10):
        show(1000 + i / 5, 100)
    rows = [row for scene in scenes for row in scene.rows]
    assert all(row.ended_at >= row.started_at for row in rows)
    assert {round(row.started_at) for row in rows} == {5000, 1000}
    assert scenes[-1].tracks[0]["n"] == 2


async def test_state_shows_overload_and_failures(watching, monkeypatch):
    item, _, _, _ = watching
    clock = [100.0]
    monkeypatch.setattr(watch.time, "monotonic", lambda: clock[0])
    item._source, item.state = FrameSource(PLAN, SHAPE, print), "starting"
    item._source.received = 1
    item.refresh()
    for _ in range(6):
        clock[0] += 2
        item._taken += 10
        item._analysed += 10
        item.refresh()
    assert item.public()["state"] == "active"
    assert item.public()["fps"] == 5
    for _ in range(8):
        clock[0] += 2
        item._taken += 10
        item._dropped += 6
        item._analysed += 4
        item.refresh()
    state = item.public()
    assert state["state"] == "late"
    assert state["detail"] == "O computador está no limite: 2 análises por segundo, e não 5."
    item._broken = True
    clock[0] += 2
    item.refresh()
    assert item.public()["state"] == "error"
    item._broken = False
    item._source = None
    item._change("waiting")
    assert item.public()["detail"] == "A câmera está sem conexão."


def test_every_kind_has_a_group_and_a_height():
    assert {"person", "car", "motorcycle", "bicycle", "dog"} <= set(KINDS)
    assert all(kind.height > 0 for kind in KINDS.values())
