"""Frigate como motor de análise. As mensagens em ``data/frigate-0.11.1.jsonl`` saíram de um Frigate de verdade."""

import asyncio
import json
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import aiomqtt
import httpx
import pytest
import yaml
from pydantic import SecretStr

from backend.core import mqtt
from backend.detection.catalog import kinds_of
from backend.detection.frigate import Frigate, FrigateWatch, configuration, frame_size, track_id
from backend.detection.policy import WatchPlan

CAMERA = UUID("00000000-0000-7000-8000-000000000001")
PLAN = WatchPlan(
    CAMERA, "rtsp://go2rtc:8554/abc_sub_1?video", kinds_of(("person", "vehicle", "animal")),
    0.45, 640, 4 / 3, 5, 1, 1, engine="frigate",
)  # fmt: skip
SAMPLE = [json.loads(line) for line in Path("tests/data/frigate-0.11.1.jsonl").read_text().splitlines()]


@pytest.fixture
def engine(tmp_path, monkeypatch):
    base = tmp_path / "base.yml"
    base.write_text("version: 0.18-0\ndetectors: { ov: { type: openvino, device: CPU } }\n")
    settings = SimpleNamespace(
        mqtt_host="mqtt", mqtt_port=1883, mqtt_user="smartguard", mqtt_password=SecretStr("segredo"),
        frigate_url="http://frigate:5000", frigate_dir=tmp_path, frigate_base=base,
    )  # fmt: skip
    asked: list[str] = []

    def photo(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        return httpx.Response(200, content=b"\xff\xd8foto")

    http = httpx.AsyncClient(base_url="http://frigate:5000", transport=httpx.MockTransport(photo))
    found = Frigate(settings, http)  # type: ignore[arg-type]
    found.asked, found.sent = asked, []  # type: ignore[attr-defined]

    async def publish(topic, payload, **_):
        found.sent.append(topic)  # type: ignore[attr-defined]
        return True

    monkeypatch.setattr(found.link, "publish", publish)
    found.link._client = object()  # type: ignore[assignment]  # conectado
    return found


def tell(engine: Frigate, topic: str, payload: object) -> None:
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    engine.receive(f"frigate/{topic}", raw.encode())


def news(change: str, at: float, box: list[int], **more) -> dict:
    after = {
        "id": "1000.5-abc", "camera": str(CAMERA), "frame_time": at, "start_time": 1000.5, "end_time": None,
        "label": "person", "score": 0.8, "false_positive": False, "box": box, "stationary": False,
    }  # fmt: skip
    return {"type": change, "before": after, "after": {**after, **more}}


# ---------------------------------------------------------------- configuração


async def test_configuration_comes_from_the_registry_and_hides_the_password(engine):
    tall = replace(PLAN, camera_id=UUID(int=2), aspect=0.5625, longest=960, kinds=frozenset({"person"}))
    await engine.configure([PLAN, tall])
    text = engine.file.read_text()
    assert "segredo" not in text
    written = yaml.safe_load(text)
    assert written["detectors"] == {"ov": {"type": "openvino", "device": "CPU"}}
    assert written["mqtt"]["password"] == "{FRIGATE_MQTT_PASSWORD}"
    camera = written["cameras"][str(CAMERA)]
    assert camera["ffmpeg"]["inputs"] == [{"path": PLAN.address, "roles": ["detect"]}]
    assert camera["detect"] == {"enabled": True, "width": 640, "height": 480, "fps": 5}
    assert camera["objects"]["track"] == sorted(PLAN.kinds)
    assert camera["objects"]["filters"]["person"] == {"min_score": 0.45, "threshold": 0.65}
    assert frame_size(tall) == (544, 960)


async def test_the_shipped_base_is_complete():
    base = yaml.safe_load(Path("config/frigate/base.yml").read_text())
    settings = SimpleNamespace(mqtt_host="mqtt", mqtt_port=1883, mqtt_user="x", mqtt_password="y")
    found = configuration(base, [PLAN], settings)  # type: ignore[arg-type]
    assert found["version"] == "0.18-0"
    # Gravar duas vezes, ou guardar fotos fora do prazo escolhido no painel, não pode acontecer.
    assert [found[part]["enabled"] for part in ("record", "snapshots", "birdseye")] == [False] * 3


async def test_frigate_is_restarted_once_when_the_registry_changes(engine):
    tell(engine, "available", "online")
    await engine.configure([PLAN])
    await engine.configure([PLAN])
    assert engine.sent == ["frigate/restart"]
    # Ligado antes da mudança: perdeu o pedido. Mas não adianta repetir enquanto ele ainda está reiniciando.
    tell(engine, "stats", {"cameras": {}, "service": {"uptime": 600, "version": "0.18.4"}})
    await asyncio.sleep(0)
    assert engine.sent == ["frigate/restart"]
    engine._restarted_at -= 300
    tell(engine, "stats", {"cameras": {}, "service": {"uptime": 600}})
    await asyncio.sleep(0)
    assert engine.sent == ["frigate/restart"] * 2
    engine._restarted_at -= 300
    tell(engine, "stats", {"cameras": {}, "service": {"uptime": 0}})
    await asyncio.sleep(0)
    assert len(engine.sent) == 2


async def test_a_bad_base_file_is_reported(engine):
    engine.settings.frigate_base.write_text("detectors: [")
    await engine.configure([PLAN])
    assert "não pôde ser escrita" in engine.problem
    engine.settings.frigate_base.write_text("detectors: {}")
    await engine.configure([PLAN])
    assert engine.problem == "O Frigate não está respondendo. Ao ligar, ele leva cerca de um minuto."


# ---------------------------------------------------------------- o que o Frigate de verdade conta


async def test_messages_of_a_real_frigate_become_passages(engine):
    scenes: list = []
    watch = FrigateWatch(PLAN, "Entrada", engine, scenes.append)
    photos = asyncio.create_task(engine._fetch_photos())
    for message in SAMPLE:
        engine.receive(message["topic"], json.dumps(message["payload"]).strip('"').encode())
        await asyncio.sleep(0.01)
    photos.cancel()

    rows = {row.id: row for scene in scenes for row in scene.rows}
    assert sorted(row.kind for row in rows.values()) == ["car", "person", "person"]
    assert {row.engine for row in rows.values()} == {"frigate"}
    people = [row for row in rows.values() if row.kind == "person"]
    assert all(not row.active for row in people)
    first = min(people, key=lambda row: row.started_at)
    assert first.started_at == pytest.approx(1798774847.07139)
    assert first.id == track_id("1798774847.07139-h4hsfg", first.started_at)
    assert first.moved > 2
    assert first.top_speed > 0
    assert all(0 <= value <= 1 for point in first.path for value in point[1:])
    # O carro estacionado continua em cena.
    assert watch.counts == {"car": 1}
    assert scenes[-1].tracks[0]["seen"]
    assert engine.asked and engine.asked[0].startswith("/api/events/1798774847.07139-h4hsfg/snapshot.jpg")
    assert any(row.photo == b"\xff\xd8foto" for scene in scenes for row in scene.rows)

    watch.refresh()
    found = watch.public()
    assert found["state"] == "active"
    assert found["fps"] == pytest.approx(5, abs=1)
    assert found["ms"] > 0
    assert engine.public() == {"online": True, "version": "0.11.1-2eada21"}
    await watch.stop()
    assert watch.counts == {}
    assert engine.watches == {}


# ---------------------------------------------------------------- casos


async def test_points_between_two_messages_enter_the_path(engine):
    scenes: list = []
    watch = FrigateWatch(PLAN, "Entrada", engine, scenes.append)
    tell(engine, "events", news("new", 1001, [0, 200, 40, 320], path_data=[[[0.03, 0.66], 1001]]))
    steps = [[[0.03, 0.66], 1001], [[0.25, 0.66], 1003], [[0.5, 0.66], 1005], [[0.78, 0.66], 1007]]
    tell(engine, "events", news("update", 1007, [480, 200, 520, 320], path_data=steps))
    tell(engine, "events", news("end", 1007, [480, 200, 520, 320], path_data=steps, end_time=1010))
    row = scenes[-1].rows[-1]
    assert [round(point[1] + point[3] / 2, 2) for point in row.path] == [0.03, 0.25, 0.5, 0.78]
    assert (row.started_at, row.ended_at, row.active) == (1000.5, 1007, False)
    assert row.top_speed == pytest.approx(row.distance / 6, rel=0.2)
    assert scenes[-1].at == 1010
    assert watch.counts == {}


async def test_unwanted_and_strange_messages_are_ignored(engine):
    scenes: list = []
    FrigateWatch(PLAN, "Entrada", engine, scenes.append)
    tell(engine, "events", news("new", 1001, [0, 0, 9, 9], label="suitcase"))  # não foi pedido nesta câmera
    tell(engine, "events", news("new", 1001, [0, 0, 9, 9], label="amazon"))  # rótulo que não existe aqui
    tell(engine, "events", news("new", 1001, [0, 0, 9, 9], camera="outra"))
    tell(engine, "events", news("new", 1001, [0, 0, 9, 9], false_positive=True))
    tell(engine, "events", news("end", 1001, [0, 0, 9, 9], end_time=1002))  # começou antes de este serviço ligar
    assert scenes == []


async def test_who_moves_is_not_drawn_where_it_was(engine):
    scenes: list = []
    watch = FrigateWatch(PLAN, "Entrada", engine, scenes.append)
    now = time.time()
    tell(engine, "available", "online")
    tell(engine, "events", news("new", now, [0, 200, 40, 320], start_time=now))
    tell(
        engine,
        "events",
        news("new", now, [300, 200, 400, 250], id="2-b", label="car", start_time=now, stationary=True),
    )
    assert [track["seen"] for track in scenes[-1].tracks] == [False, True]
    watch._tracks["1000.5-abc"].last_at -= 10
    watch.refresh()
    assert [track["seen"] for track in scenes[-1].tracks] == [False, True]
    assert watch.counts == {"person": 1, "car": 1}


async def test_everyone_leaves_when_frigate_stops(engine):
    scenes: list = []
    watch = FrigateWatch(PLAN, "Entrada", engine, scenes.append)
    watch.allowed.set()
    tell(engine, "available", "online")
    watch.refresh()
    assert watch.public()["state"] == "starting"
    tell(engine, "events", news("new", time.time(), [0, 200, 40, 320]))
    tell(engine, "stats", {"cameras": {str(CAMERA): {"camera_fps": 0.0}}, "service": {"uptime": 9e9}})
    watch.refresh()
    assert watch.public()["detail"] == "O Frigate não está recebendo imagens desta câmera."
    tell(engine, "stats", {"cameras": {str(CAMERA): {"camera_fps": 5, "process_fps": 2, "skipped_fps": 3}}})
    watch.refresh()
    assert watch.public()["state"] == "late"
    tell(engine, "available", "offline")
    watch.refresh()
    assert (watch.public()["state"], watch.counts) == ("waiting", {})
    assert not scenes[-1].rows[-1].active
    assert "não está respondendo" in watch.public()["detail"]


# ---------------------------------------------------------------- conexão com o MQTT


async def test_the_link_comes_back_and_survives_a_bad_message(monkeypatch):
    attempts: list[dict] = []
    heard: list[str] = []
    done = asyncio.Event()

    class Broker:
        def __init__(self, host, port, **options):
            attempts.append({"host": host, **options})
            self.messages = self._messages()

        async def __aenter__(self):
            if len(attempts) == 1:
                raise aiomqtt.MqttError("recusada")
            return self

        async def __aexit__(self, *_):
            return None

        async def subscribe(self, topic, qos=0):
            heard.append(f"assina {topic}")

        async def _messages(self):
            for payload in (b"ruim", b"boa"):
                yield SimpleNamespace(topic=SimpleNamespace(value="a/b"), payload=payload)
            await asyncio.sleep(60)

    def receive(topic: str, payload: bytes) -> None:
        if payload == b"ruim":
            raise ValueError("não entendi")
        heard.append(f"{topic} {payload.decode()}")
        done.set()

    monkeypatch.setattr(aiomqtt, "Client", Broker)
    monkeypatch.setattr(mqtt, "_RETRY_SECONDS", (0,))
    settings = SimpleNamespace(
        mqtt_host="mqtt", mqtt_port=1883, mqtt_user="smartguard", mqtt_password=SecretStr("segredo")
    )
    link = mqtt.MqttLink(settings, "teste")  # type: ignore[arg-type]
    assert await link.publish("a", "b") is False
    task = asyncio.create_task(link.run(["a/#"], receive))
    await asyncio.wait_for(done.wait(), 2)
    assert link.connected
    assert heard == ["assina a/#", "a/b boa"]
    assert (attempts[1]["username"], attempts[1]["password"]) == ("smartguard", "segredo")
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert not link.connected
