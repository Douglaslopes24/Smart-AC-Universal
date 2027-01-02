"""Sensores físicos, do cadastro à decisão. O Home Assistant é de mentira: ``tests/fakes/home_assistant.py``."""

import asyncio
import json
import uuid

import pytest
from sqlalchemy import select

from backend.core.crypto import decrypt, encrypt
from backend.database.models import AuditLog, Integration
from backend.environmental.state import STREAM, sensors
from backend.integrations import worker as module
from backend.integrations.homeassistant import KEY, PURPOSE
from backend.integrations.worker import IntegrationsWorker
from tests.fakes.home_assistant import TOKEN, FakeHome, item
from tests.test_recordings_api import add_camera

pytestmark = pytest.mark.integration
API = "/api/v1"
HOME = f"{API}/integrations/home-assistant"
SMOKE = item("binary_sensor.cozinha_fumaca", "off", "Fumaça da cozinha", device_class="smoke")
OVEN = item("sensor.forno", "30", "Forno", device_class="temperature", unit_of_measurement="°C")


@pytest.fixture
async def home():
    fake = FakeHome()
    fake.put(SMOKE, OVEN, item("binary_sensor.caseiro", "off", "Caseiro"))
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture
async def service(app, settings, monkeypatch):
    monkeypatch.setattr(module, "_RETRY_SECONDS", (0.05,))
    worker = IntegrationsWorker(settings)
    yield worker
    await worker.cleanup()
    await worker.redis.aclose()
    await worker.db.close()


async def connect_to(app, fake: FakeHome, token: str = TOKEN) -> None:
    """Como se a pessoa tivesse salvo o endereço. A API não aceita o endereço do próprio servidor."""
    async with app.state.db.session() as session:
        config = {"address": fake.address, "verify_tls": True}
        await session.merge(Integration(
            key=KEY, enabled=True, config=config, secret_encrypted=encrypt(token, PURPOSE)
        ))  # fmt: skip


async def register(admin, external_id: str = SMOKE["entity_id"], kind: str = "smoke", **more) -> str:
    body = {"name": "Fumaça da cozinha", "kind": kind, "external_id": external_id, **more}
    answer = await admin.post(f"{API}/sensors", json=body)
    assert answer.status_code == 201, answer.text
    return answer.json()["id"]


async def until(check, seconds: float = 3):
    """Espera ``check`` devolver alguma coisa."""
    async with asyncio.timeout(seconds):
        while not (found := await check()):
            await asyncio.sleep(0.02)
    return found


async def status(admin) -> str:
    return (await admin.get(HOME)).json()["status"]["state"]


async def live(admin) -> dict[str, dict]:
    return {row["name"]: row["live"] for row in (await admin.get(f"{API}/sensors")).json()}


async def told(app, sensor_id: str) -> list[tuple]:
    """O que chegou a quem decide, sem as repetições e sem o silêncio de antes da primeira conexão."""
    found: list[tuple] = []
    for _, fields in await app.state.redis.xrange(STREAM):
        if fields["s"] == sensor_id:
            message = json.loads(fields["d"])
            if not found or found[-1] != (message["state"], message["value"]):
                found.append((message["state"], message["value"]))
    return found[1:] if found[0] == ("", None) else found


# ---------------------------------------------------------------- ligação


async def test_the_token_is_kept_and_never_shown(app, admin):
    empty = (await admin.get(HOME)).json()
    assert (empty["enabled"], empty["address"], empty["has_token"]) == (False, "", False)
    assert empty["status"]["state"] == "unknown"  # o serviço não está rodando neste teste

    refused = await admin.put(HOME, json={"address": "192.168.1.10"})
    assert refused.json()["error"]["fields"] == {"token": "Cole o token de acesso."}
    refused = await admin.put(HOME, json={"address": "localhost:8123", "token": "abc"})
    assert "não de um Home Assistant" in refused.json()["error"]["fields"]["address"]

    saved = await admin.put(HOME, json={"address": "192.168.1.10", "token": " abc "})
    assert saved.json()["address"] == "http://192.168.1.10:8123" and saved.json()["has_token"]
    again = await admin.put(HOME, json={"address": "192.168.1.10", "verify_tls": False, "enabled": False})
    assert (again.status_code, again.json()["enabled"], again.json()["verify_tls"]) == (200, False, False)
    assert "abc" not in saved.text + again.text + (await admin.get(HOME)).text
    async with app.state.db.session() as session:
        row = await session.get_one(Integration, KEY)
        assert decrypt(row.secret_encrypted, PURPOSE) == "abc" and "abc" not in json.dumps(row.config)
        entries = [*await session.scalars(select(AuditLog).where(AuditLog.action == "integration.updated"))]
        assert [entry.details["token"] for entry in entries] == [True, False]

    # Trocar só o endereço mandaria o token da casa para outro lugar.
    moved = await admin.put(HOME, json={"address": "192.168.1.66"})
    assert moved.status_code == 422 and "token" in moved.json()["error"]["fields"]
    assert (await admin.put(HOME, json={"address": "192.168.1.66", "token": "novo"})).status_code == 200

    assert (await admin.delete(HOME)).status_code == 204
    assert (await admin.delete(HOME)).status_code == 204
    assert (await admin.get(HOME)).json()["has_token"] is False


async def test_only_who_manages_settings_sees_the_connection(admin, new_browser):
    account = {
        "username": "visita", "full_name": "Visita", "role": "viewer", "password": "cerca-verde-19",
        "must_change_password": False,
    }  # fmt: skip
    assert (await admin.post(f"{API}/users", json=account)).status_code == 201
    viewer = new_browser()
    await viewer.login("visita", "cerca-verde-19")
    assert (await viewer.get(f"{API}/sensors")).status_code == 200
    for answer in (
        await viewer.get(HOME), await viewer.get(f"{HOME}/sensors"), await viewer.delete(HOME),
        await viewer.post(f"{API}/sensors", json={"name": "x", "kind": "smoke", "external_id": "binary_sensor.x"}),
    ):  # fmt: skip
        assert answer.status_code == 403


# ---------------------------------------------------------------- cadastro


async def test_sensors_are_registered_checked_and_removed(app, admin):
    place = (await admin.post(f"{API}/environments", json={"name": "Cozinha"})).json()["id"]
    camera_id = await add_camera(admin)
    await admin.patch(f"{API}/cameras/{camera_id}", json={"environment_id": place})
    sensor_id = await register(admin, camera_id=str(camera_id))
    (row,) = (await admin.get(f"{API}/sensors")).json()
    # A câmera já diz onde o sensor está, e cada tipo tem a própria gravidade.
    assert (row["environment_id"], row["level"], row["limit"]) == (place, "critical", None)
    assert row["live"] == {"state": "unknown", "value": None, "changed_at": None}

    async def refused(**body) -> dict:
        given = {"name": "Outro", "kind": "smoke", "external_id": "binary_sensor.outro", **body}
        answer = await admin.post(f"{API}/sensors", json=given)
        assert answer.status_code == 422, answer.text
        return answer.json()["error"]

    assert "Fumaça da cozinha" in (await refused(external_id=SMOKE["entity_id"]))["fields"]["external_id"]
    assert "limit" in (await refused(kind="temperature", external_id="sensor.forno"))["fields"]
    assert "não combina" in (await refused(external_id="sensor.forno"))["message"]
    assert "external_id" in (await refused(external_id="light.sala; rm"))["fields"]
    assert "environment_id" in (await refused(environment_id=str(uuid.uuid4())))["fields"]

    change = {"name": "Coifa", "kind": "heat", "external_id": SMOKE["entity_id"], "level": "suspect"}
    changed = (await admin.put(f"{API}/sensors/{sensor_id}", json=change)).json()
    assert (changed["name"], changed["kind"], changed["level"], changed["environment_id"]) == (
        "Coifa", "heat", "suspect", None,
    )  # fmt: skip
    assert (await admin.delete(f"{API}/sensors/{sensor_id}")).status_code == 204
    assert (await admin.put(f"{API}/sensors/{sensor_id}", json=change)).status_code == 404


# ---------------------------------------------------------------- serviço


async def test_what_the_sensors_say_reaches_who_decides(app, admin, service, home):
    await connect_to(app, home)
    smoke = await register(admin)
    oven = await register(admin, "sensor.forno", "temperature", name="Forno", limit=60)
    await service.follow()
    await until(lambda: _is(admin, "online"))
    assert (await admin.get(HOME)).json()["status"]["version"] == "2026.12.3"
    found = (await admin.get(f"{HOME}/sensors")).json()
    # Quem não diz de que tipo é fica por último.
    assert [(row["name"], row["kind"], row["sensor_id"]) for row in found] == [
        ("Forno", "temperature", oven), ("Fumaça da cozinha", "smoke", smoke), ("Caseiro", None, None),
    ]  # fmt: skip
    shown = await live(admin)
    assert (shown["Fumaça da cozinha"]["state"], shown["Forno"]["state"], shown["Forno"]["value"]) == (
        "off", "off", 30,
    )  # fmt: skip

    await home.change({**SMOKE, "state": "on"})
    await home.change({**OVEN, "state": "75.5"})
    await until(lambda: _shows(admin, "Forno", "on"))
    assert (await live(admin))["Fumaça da cozinha"]["state"] == "on"
    await home.change({**SMOKE, "state": "unavailable"})
    await home.change(None, "sensor.forno")
    await until(lambda: _shows(admin, "Forno", "missing"))
    assert (await live(admin))["Fumaça da cozinha"]["state"] == "silent"
    # "Não respondeu" não é o mesmo que "normal".
    assert await told(app, smoke) == [("off", None), ("on", None), ("", None)]
    assert await told(app, oven) == [("", 30), ("", 75.5), ("", None)]


async def _is(admin, state: str) -> bool:
    return await status(admin) == state


async def _shows(admin, name: str, state: str) -> bool:
    return (await live(admin))[name]["state"] == state


async def test_comes_back_when_the_home_comes_back(app, admin, service, home):
    await connect_to(app, home)
    await register(admin)
    await service.follow()
    await until(lambda: _shows(admin, "Fumaça da cozinha", "off"))
    await home.stop()
    await until(lambda: _is(admin, "error"))
    await until(lambda: _shows(admin, "Fumaça da cozinha", "unknown"))
    detail = (await admin.get(HOME)).json()["status"]["detail"]
    assert detail and "Home Assistant" in detail
    assert (await admin.get(f"{HOME}/sensors")).json() == []
    await home.start()
    await until(lambda: _is(admin, "online"))
    await until(lambda: _shows(admin, "Fumaça da cozinha", "off"))


async def test_a_refused_token_is_not_tried_over_and_over(app, admin, service, home):
    await connect_to(app, home, "errado")
    await service.follow()
    await until(lambda: _is(admin, "error"))
    await asyncio.sleep(0.3)
    await service.follow()
    assert home.logins == 1
    assert "recusou o token" in (await admin.get(HOME)).json()["status"]["detail"]
    # Salvar de novo é pedir outra tentativa.
    await connect_to(app, home)
    service._rejoin = True
    await service.follow()
    await until(lambda: _is(admin, "online"))


async def test_turning_off_and_losing_the_key(app, admin, service, home):
    await connect_to(app, home)
    await register(admin)
    await service.follow()
    await until(lambda: _is(admin, "online"))
    async with app.state.db.session() as session:
        (await session.get_one(Integration, KEY)).enabled = False
    await service.follow()
    assert await status(admin) == "off" and await _shows(admin, "Fumaça da cozinha", "unknown")
    async with app.state.db.session() as session:
        row = await session.get_one(Integration, KEY)
        row.enabled, row.secret_encrypted = True, encrypt("x", "outra finalidade")
    await service.follow()
    assert "não pôde ser lido" in (await admin.get(HOME)).json()["status"]["detail"]


async def test_the_service_follows_what_changes_in_the_panel(app, admin, service, home):
    """O caminho inteiro, com o serviço rodando: ligar, cadastrar, acionar, desligar o sensor."""
    await connect_to(app, home)
    working = asyncio.create_task(service.run())
    await until(lambda: _is(admin, "online"))
    sensor_id = await register(admin)
    await until(lambda: _shows(admin, "Fumaça da cozinha", "off"))
    await home.change({**SMOKE, "state": "on"})
    await until(lambda: _shows(admin, "Fumaça da cozinha", "on"))
    body = {"name": "Fumaça da cozinha", "kind": "smoke", "external_id": SMOKE["entity_id"], "enabled": False}
    await admin.put(f"{API}/sensors/{sensor_id}", json=body)
    await until(lambda: _gone(app, sensor_id))
    working.cancel()
    await asyncio.gather(working, return_exceptions=True)


async def _gone(app, sensor_id: str) -> bool:
    return sensor_id not in await sensors.read_all(app.state.redis)
