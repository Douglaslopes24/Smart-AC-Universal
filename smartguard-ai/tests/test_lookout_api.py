"""O serviço de imagens observando o ambiente: cadastro, zonas, situação e mensagens. Só a IA é simulada."""

import asyncio
import json
import uuid
from types import SimpleNamespace

import numpy as np
import pytest

from backend.cameras.state import board as cameras_board
from backend.detection.state import ENGINE_KEY, board
from backend.detection.watch import Watch
from backend.environmental.lookout import Sighting
from backend.environmental.state import STREAM
from tests.test_recordings_api import add_camera
from tests.test_tracks_api import vision  # noqa: F401

pytestmark = pytest.mark.integration
API = "/api/v1"
MODEL = SimpleNamespace(card=SimpleNamespace(name="fogo", title="Fogo e fumaça", license="livre"))


class Examiner:
    """Não vê nada."""

    def __init__(self) -> None:
        self.model, self.runtime = MODEL, SimpleNamespace(device="cpu", library="teste")

    def examine(self, image: np.ndarray) -> np.ndarray:
        return np.zeros((3, 24, 40), np.float32)


@pytest.fixture
def service(vision):  # noqa: F811
    vision.hazards = MODEL
    vision._load_examiner = lambda model: Examiner()
    return vision


async def again(service) -> None:
    service._reload = True
    await service.follow()


async def look_for(admin, camera_id: uuid.UUID, **hazards: str) -> None:
    answer = await admin.put(f"{API}/cameras/{camera_id}/options/environment", json=hazards)
    assert answer.status_code == 200, answer.text


async def around(app, camera_id: uuid.UUID) -> dict | None:
    return (await board.read_all(app.state.redis))[str(camera_id)]["around"]


async def test_each_camera_is_opened_only_once(app, admin, service):
    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")
    await look_for(admin, yard, fire="high", smoke="off", water="low")
    await service.follow()
    assert service.lookouts == {}
    assert service.watches[gate].lookout.hazards == {"fire", "smoke"}
    assert service.watches[yard].lookout.hazards == {"fire", "water"}

    # Sem procurar objetos, a câmera continua sendo observada, agora por conta própria.
    await admin.put(f"{API}/cameras/{yard}/options/detection", json={"enabled": False})
    await again(service)
    assert [*service.watches] == [gate] and [*service.lookouts] == [yard]
    alone = service.lookouts[yard]
    assert (alone.plan.kinds, alone.plan.fps, alone.lookout.hazards) == (frozenset(), 2, {"fire", "water"})
    await again(service)
    assert service.lookouts[yard] is alone

    await look_for(admin, yard, fire="off", smoke="off", water="off")
    await again(service)
    assert service.lookouts == {}
    assert await around(app, yard) is None

    await admin.put(f"{API}/system/settings/environment", json={"enabled": False})
    await again(service)
    assert service.watches[gate].lookout is None
    assert await around(app, gate) is None
    # A detecção não percebe nada disso.
    assert isinstance(service.watches[gate], Watch)


async def test_the_environment_of_a_camera_with_frigate(app, admin, service, settings, tmp_path):
    from backend.detection.frigate import Frigate, FrigateWatch

    gate = await add_camera(admin)
    await admin.put(f"{API}/cameras/{gate}/options/detection", json={"engine": "frigate"})
    (tmp_path / "base.yml").write_text("version: 0.18-0")
    places = {"frigate_dir": tmp_path, "frigate_base": tmp_path / "base.yml", "profiles": "frigate"}
    service.frigate = Frigate(settings.model_copy(update=places))
    await service.follow()
    assert isinstance(service.watches[gate], FrigateWatch)
    assert service.lookouts[gate].lookout.hazards == {"fire", "smoke"}
    # A numeração das pessoas é do Frigate, e não de quem só observa o ambiente.
    service._numbers[gate] = 31
    await look_for(admin, gate, fire="off", smoke="off")
    await again(service)
    assert service.lookouts == {} and service._numbers[gate] == 31


async def test_the_state_of_the_environment_is_told(app, admin, service):
    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")
    await admin.put(f"{API}/cameras/{yard}/options/detection", json={"enabled": False})
    await cameras_board.write(app.state.redis, {gate: {"status": "online"}, yard: {"status": "offline"}})
    await service.follow()
    await asyncio.sleep(0.05)
    service.watches[gate].lookout.peaks = {"fire": 0.42, "smoke": 0.0}
    service._written_at = 0
    await service.follow()
    assert await around(app, gate) == {"state": "starting", "detail": None, "peaks": {"fire": 0.42, "smoke": 0.0}}
    assert await around(app, yard) == {"state": "waiting", "detail": "A câmera está sem conexão.", "peaks": {}}
    shown = (await admin.get(f"{API}/detection/status")).json()
    assert shown["cameras"][str(gate)]["around"]["peaks"]["fire"] == 0.42
    assert shown["engine"]["environment"] == {
        "model": "fogo", "title": "Fogo e fumaça", "license": "livre", "ready": True, "problem": None,
    }  # fmt: skip


async def test_without_the_model_the_rest_keeps_working(app, admin, service, monkeypatch):
    gate = await add_camera(admin)
    service.hazards = None
    await service.follow()
    assert service.watches[gate].lookout is None
    found = await around(app, gate)
    assert found["state"] == "error" and "não está instalado" in found["detail"]
    assert "não está instalado" in json.loads(await app.state.redis.get(ENGINE_KEY))["environment"]["problem"]

    # A tentativa se repete, mas não a cada dois segundos.
    service.hazards = MODEL
    await service.follow()
    assert service.examiner is None
    service._hazards_tried_at = float("-inf")
    await service.follow()
    assert service.watches[gate].lookout is not None
    first = service.examiner
    await admin.put(f"{API}/system/settings/detection", json={"device": "intel"})
    await again(service)
    assert service.examiner is not first


async def test_ignored_zones_reach_the_environment(app, admin, service):
    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")
    await admin.put(f"{API}/cameras/{yard}/options/detection", json={"enabled": False})
    grill = {
        "name": "Churrasqueira", "kind": "ignore", "points": [[0, 0], [0.5, 0], [0.5, 1], [0, 1]],
        "objects": ["smoke", "fire", "person"],
    }  # fmt: skip
    for camera_id in (gate, yard):
        answer = await admin.post(f"{API}/cameras/{camera_id}/zones", json=grill)
        assert answer.status_code == 201 and answer.json()["objects"] == ["person", "fire", "smoke"]
    await service.follow()
    for watch in (service.watches[gate], service.lookouts[yard]):
        ignored = watch.lookout.ignored
        assert ignored.covers("fire", (0.2, 0.5), 0) and ignored.covers("person", (0.2, 0.5), 0)
        assert not ignored.covers("water", (0.2, 0.5), 0) and not ignored.covers("fire", (0.7, 0.5), 0)

    # Em qualquer outro tipo de zona, esses perigos não querem dizer nada.
    other = await admin.post(f"{API}/cameras/{gate}/zones", json={**grill, "kind": "watch"})
    assert other.json()["objects"] == ["person"]
    refused = await admin.post(f"{API}/cameras/{gate}/zones", json={**grill, "kind": "watch", "objects": ["fire"]})
    assert refused.status_code == 422 and "objects" in refused.json()["error"]["fields"]


async def test_what_was_seen_reaches_who_decides(app, admin, service):
    gate = await add_camera(admin)
    job = asyncio.create_task(service._publish_sightings())
    service._sight(Sighting(gate, 1_800_000_000.25, (40, 24), {"fire": [[3, 81, 12.5]]}))
    await asyncio.sleep(0.2)
    job.cancel()
    ((_, fields),) = await app.state.redis.xrange(STREAM)
    fields = {key.decode() if isinstance(key, bytes) else key: value for key, value in fields.items()}
    assert json.loads(fields["d"]) == {
        "camera": str(gate), "at": 1_800_000_000_250, "size": [40, 24], "fire": [[3, 81, 12.5]],
    }  # fmt: skip
