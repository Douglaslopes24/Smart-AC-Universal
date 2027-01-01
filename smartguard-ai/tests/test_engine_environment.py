"""Fogo, fumaça e sensores no serviço ``engine``, com banco e Redis de verdade: da mensagem ao que o painel lê."""

import asyncio
import json
import time
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select

from backend.behavior.worker import STATE_KEY, EngineWorker
from backend.core.bus import dumps
from backend.database.models import BehaviorEvent, Camera, Clip
from backend.environmental.state import STREAM
from tests.test_engine import engine, rows  # noqa: F401
from tests.test_recordings_api import add_camera

pytestmark = pytest.mark.integration
API = "/api/v1"
WIDE, HIGH = 40, 24
# Uma chama de 4 x 3 pedaços, à esquerda e embaixo.
FLAME = [row * WIDE + column for row in range(17, 20) for column in range(5, 9)]


async def see(app, camera_id, start: float, seconds: int, hazard: str | None = "fire", score: int = 90) -> float:
    """O que a análise de imagens contaria, uma vez por segundo. Devolve o instante em que parou."""
    async with app.state.redis.pipeline(transaction=False) as pipe:
        for second in range(seconds):
            message = {"camera": str(camera_id), "at": round((start + second) * 1000), "size": [WIDE, HIGH]}
            if hazard:
                message[hazard] = [[index, score, 14.0] for index in FLAME]
            pipe.xadd(STREAM, {"c": str(camera_id), "d": dumps(message)})
        await pipe.execute()
    return start + seconds


async def feel(app, sensor_id: str, at: float, state: str = "on", value: float | None = None) -> None:
    message = {"at": round(at * 1000), "state": state, "value": value}
    await app.state.redis.xadd(STREAM, {"s": sensor_id, "d": dumps(message)})


async def read_around(worker: EngineWorker) -> None:
    for message_id, fields in await worker.redis.xrange(STREAM, min=f"({worker.positions[STREAM]}"):
        worker._notice(worker.around.hear(fields))
        worker.positions[STREAM] = message_id
    await worker.save()


async def place(admin, name: str, *cameras: uuid.UUID) -> str:
    place_id = (await admin.post(f"{API}/environments", json={"name": name})).json()["id"]
    for camera_id in cameras:
        answer = await admin.patch(f"{API}/cameras/{camera_id}", json={"environment_id": place_id})
        assert answer.status_code == 200, answer.text
    return place_id


async def smoke_sensor(admin, **more) -> str:
    body = {"name": "Fumaça da cozinha", "kind": "smoke", "external_id": "binary_sensor.cozinha", **more}
    answer = await admin.post(f"{API}/sensors", json=body)
    assert answer.status_code == 201, answer.text
    return answer.json()["id"]


async def listed(admin, **params) -> list[dict]:
    answer = await admin.get(f"{API}/behavior/events", params=params)
    assert answer.status_code == 200, answer.text
    return answer.json()["items"]


async def test_a_flame_becomes_an_event_with_video(app, admin, engine):  # noqa: F811
    camera_id = await add_camera(admin, "Cozinha")
    worker = await engine()
    asked: list[dict] = []

    async def listen():
        async for raw in app.state.bus.listen():
            message = json.loads(raw)
            if message["type"] == "clip.requested":
                asked.append(message["data"])

    listening = asyncio.create_task(listen())
    await asyncio.sleep(0.1)
    began = time.time() - 60
    after = await see(app, camera_id, began, 12)
    await see(app, camera_id, after, 12, hazard=None)
    await read_around(worker)
    await asyncio.sleep(0.1)
    listening.cancel()

    (event,) = await rows(app)
    assert (event.rule, event.stage, event.level, event.active) == ("fire", "suspicion", "critical", False)
    assert (event.camera_name, event.sensor_id, event.track_id, event.zone_id) == ("Cozinha", None, None, None)
    # Precisa continuar por alguns segundos antes de avisar, mas o começo é o da chama.
    assert 4 <= event.occurred_at.timestamp() - began <= 9
    assert event.started_at.timestamp() - began <= 4
    assert event.box == pytest.approx([5 / 40, 17 / 24, 4 / 40, 3 / 24], abs=0.001)
    (clip,) = await rows(app, Clip)
    assert (clip.id, clip.title, clip.camera_id) == (event.clip_id, "Possível fogo", camera_id)
    assert clip.started_at == event.occurred_at - timedelta(seconds=15)
    assert asked == [{"id": str(clip.id)}]

    (shown,) = await listed(admin)
    assert shown["title"] == "Possível fogo"
    assert shown["text"].startswith("Algo parecido com fogo apareceu embaixo e à esquerda por ")
    assert (await listed(admin, rule="fire"))[0]["id"] == str(event.id)
    rules = {rule["key"]: rule for rule in (await admin.get(f"{API}/behavior/rules")).json()}
    assert (rules["fire"]["family"], rules["intrusion"]["family"]) == ("environment", "behavior")
    # Ainda sem nenhuma imagem guardada.
    assert (await admin.get(f"{API}/behavior/events/{event.id}/photo.jpg")).status_code == 404


async def test_a_sensor_confirms_what_the_camera_sees(app, admin, engine):  # noqa: F811
    camera_id = await add_camera(admin, "Cozinha")
    here = await place(admin, "Cozinha", camera_id)
    sensor_id = await smoke_sensor(admin, environment_id=here)
    worker = await engine()
    at = await see(app, camera_id, time.time() - 60, 12)
    await read_around(worker)
    await feel(app, sensor_id, at)
    await see(app, camera_id, at, 5)
    await read_around(worker)

    fire, smoke = await rows(app)
    assert (fire.rule, fire.stage, fire.level) == ("fire", "confirmed", "critical")
    assert fire.confirmed_at is not None
    assert (smoke.rule, smoke.stage, str(smoke.sensor_id)) == ("smoke_sensor", "confirmed", sensor_id)
    assert (smoke.sensor_name, smoke.environment_name) == ("Fumaça da cozinha", "Cozinha")
    # Não há câmera ligada ao sensor: o vídeo é o da câmera do mesmo ambiente, e os dois dividem o mesmo.
    assert smoke.camera_id == camera_id and smoke.clip_id == fire.clip_id
    first, second = await listed(admin)
    assert {first["title"], second["title"]} == {"Fogo confirmado", "Sensor de fumaça acionado"}
    assert any("Fumaça da cozinha" in item["text"] for item in (first, second))


async def test_a_sensor_far_from_any_camera(app, admin, engine):  # noqa: F811
    sensor_id = await smoke_sensor(admin, name="Porão")
    worker = await engine()
    now = time.time() - 30
    await feel(app, sensor_id, now)
    await feel(app, sensor_id, now + 20, "off")
    await read_around(worker)
    (event,) = await rows(app)
    assert (event.camera_id, event.camera_name, event.clip_id, event.active) == (None, None, None, False)
    assert await rows(app, Clip) == []
    (shown,) = await listed(admin)
    assert (shown["camera_name"], shown["sensor_name"]) == (None, "Porão")
    assert shown["text"] == "O sensor “Porão” ficou acionado por 20 s."
    assert (await admin.get(f"{API}/behavior/events/{event.id}/photo.jpg")).status_code == 404


async def test_what_was_going_on_survives_a_restart(app, admin, engine):  # noqa: F811
    camera_id = await add_camera(admin, "Cozinha")
    sensor_id = await smoke_sensor(admin, camera_id=str(camera_id))
    worker = await engine()
    at = await see(app, camera_id, time.time() - 40, 12)
    await feel(app, sensor_id, at)
    await read_around(worker)
    before = [(event.id, event.active, event.started_at) for event in await rows(app)]
    assert [active for _, active, _ in before] == [True, True]
    kept = await app.state.redis.hgetall(STATE_KEY)
    assert {f"e:{camera_id}", f"s:{sensor_id}", "around"} <= set(kept)

    # O serviço volta com as chamas ainda ali: é o mesmo acontecimento, e não outro.
    again = await engine()
    await see(app, camera_id, at + 1, 5)
    await read_around(again)
    assert [(event.id, event.active, event.started_at) for event in await rows(app)] == before

    # A câmera e o sensor saem do cadastro: nada fica acontecendo para sempre.
    assert (await admin.delete(f"{API}/cameras/{camera_id}")).status_code == 204
    assert (await admin.delete(f"{API}/sensors/{sensor_id}")).status_code == 204
    await again.load()
    await again.save()
    after = await rows(app)
    assert [event.active for event in after] == [False, False]
    assert {event.camera_name for event in after} == {"Cozinha"}
    assert [event.sensor_name for event in after if event.rule == "smoke_sensor"] == ["Fumaça da cozinha"]


async def test_turning_the_module_off_ends_what_was_going_on(app, admin, engine):  # noqa: F811
    camera_id = await add_camera(admin, "Cozinha")
    worker = await engine()
    await see(app, camera_id, time.time() - 12, 12)
    await read_around(worker)
    (event,) = await rows(app)
    assert event.active
    await admin.put(f"{API}/cameras/{camera_id}/options/environment", json={"fire": "off"})
    await worker.load()
    await worker.save()
    assert not worker.around.cameras[str(camera_id)].plan.watch.get("fire")
    await admin.put(f"{API}/system/settings/environment", json={"enabled": False})
    await worker.load()
    await worker.save()
    (event,) = await rows(app)
    assert not event.active and worker.around.cameras == {}


async def test_simulated_cameras_are_told_apart_even_with_a_real_sensor(app, admin, engine):  # noqa: F811
    camera_id = await add_camera(admin, "Cozinha")
    async with app.state.db.session() as session:
        (await session.get_one(Camera, camera_id)).is_simulation = True
    sensor_id = await smoke_sensor(admin, camera_id=str(camera_id))
    worker = await engine()
    at = await see(app, camera_id, time.time() - 40, 12)
    await feel(app, sensor_id, at)
    await read_around(worker)
    async with app.state.db.session() as session:
        found = {
            row.rule: row.is_simulation for row in await session.scalars(select(BehaviorEvent))
        }  # fmt: skip
    assert found == {"fire": True, "smoke_sensor": False}
