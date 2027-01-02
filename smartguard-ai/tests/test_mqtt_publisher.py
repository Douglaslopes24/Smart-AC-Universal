"""O que chega ao Home Assistant por MQTT, com servidor MQTT, banco e Redis de verdade."""

import asyncio
import inspect
import json
import socket
import uuid
from datetime import timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import delete, update

from backend.cameras import state as cameras_state
from backend.core.bus import EVENTS_CHANNEL
from backend.core.clock import utcnow
from backend.database.models import Camera, Incident
from backend.detection import state as vision_state
from backend.integrations import alerts, panorama, publisher
from backend.integrations import broker as choices
from backend.integrations.publisher import NO_PHOTO
from backend.integrations.worker import IntegrationsWorker
from backend.recorder import state as recorder_state
from backend.risk_engine.view import UPDATED, summary
from tests.broker import USERS, Ear
from tests.test_behavior_api import happened
from tests.test_engine_environment import smoke_sensor
from tests.test_incidents import book, follow  # noqa: F401
from tests.test_notifier import filmed, with_video  # noqa: F401
from tests.test_recordings_api import add_camera, ago

pytestmark = pytest.mark.integration
URL = "/api/v1/integrations/mqtt"


class House:
    """O serviço ligado, a pessoa no painel e o Home Assistant escutando do outro lado."""

    def __init__(self, app, admin, settings, broker, ear: Ear) -> None:
        self.app, self.admin, self.broker, self.ear = app, admin, broker, ear
        self.redis, self.bus = app.state.redis, app.state.bus
        self.settings = settings.model_copy(update={
            "mqtt_host": "127.0.0.1", "mqtt_port": broker.port, "mqtt_password": SecretStr(USERS["smartguard"]),
        })  # fmt: skip
        self.node = choices.node()

    async def start(self) -> None:
        async def listening() -> int:
            return (await self.redis.pubsub_numsub(EVENTS_CHANNEL))[0][1]

        before = await listening()
        self.worker = IntegrationsWorker(self.settings)
        self.job = asyncio.create_task(self.worker.run())
        while await listening() == before:
            await asyncio.sleep(0.01)

    async def stop(self) -> None:
        self.job.cancel()
        await asyncio.gather(self.job, return_exceptions=True)
        await self.worker.cleanup()
        await self.worker.redis.aclose()
        await self.worker.db.close()

    async def until(self, check, seconds: float = 10):
        deadline = asyncio.get_running_loop().time() + seconds
        while True:
            found = check()
            found = await found if inspect.isawaitable(found) else found
            if found:
                return found
            assert not self.job.done(), self.job
            if asyncio.get_running_loop().time() > deadline:
                kept = {topic: payload[:90] for topic, payload in self.ear.kept.items() if "config" not in topic}
                raise AssertionError(f"não aconteceu a tempo: {inspect.getsource(check)}\n{kept}")
            await asyncio.sleep(0.02)

    async def save(self, **values) -> dict:
        response = await self.admin.put(URL, json=values)
        assert response.status_code == 200, response.text
        return response.json()

    async def status(self) -> dict:
        return (await self.admin.get(URL)).json()["status"]

    async def online(self) -> bool:
        return (await self.status())["state"] == "online"

    async def connect(self, **values) -> None:
        await self.save(**values)
        await self.until(self.online)

    def value(self, name: str) -> str | None:
        return self.ear.text(f"smartguard/{name}")

    def about(self, name: str) -> dict:
        return self.ear.about(f"smartguard/{name}")

    def events(self) -> list[dict]:
        return [json.loads(payload) for topic, payload in self.ear.heard if topic == "smartguard/events"]

    def described(self) -> dict[str, dict]:
        """O que o Home Assistant leria para criar os itens, pelo nome do equipamento e do item."""
        found = [json.loads(payload) for topic, payload in self.ear.kept.items() if topic.endswith("/config")]
        return {f"{item['device']['name']}: {item['name']}": item for item in found}

    async def happen(self, book, *events) -> Incident:  # noqa: F811
        """O que o motor faz quando percebe algo."""
        *_, news = await follow(self.app, book, *events)
        await self.tell(news.incident)
        return news.incident

    async def tell(self, incident: Incident, news: str = "update") -> None:
        await self.bus.publish(UPDATED, {"news": news, "incident": summary(incident, None)})

    async def change(self, incident: Incident, **values) -> None:
        async with self.app.state.db.session() as session:
            await session.execute(update(Incident).where(Incident.id == incident.id).values(**values))
        await self.tell(incident)


@pytest.fixture
async def house(app, admin, settings, broker, monkeypatch):
    monkeypatch.setattr(publisher, "_BREATH", 0.01)
    monkeypatch.setattr(publisher, "_PHOTO_PAUSE", 0.05)
    monkeypatch.setattr(alerts, "SETTLE", timedelta(0))
    await broker.wipe()
    async with Ear(broker) as ear:
        running = House(app, admin, settings, broker, ear)
        await running.start()
        yield running
        await running.stop()


# ---------------------------------------------------------------- ligação e itens


async def test_items_appear_follow_the_cameras_and_disappear(app, admin, house):
    gate = await add_camera(admin)
    assert await house.status() == {
        "state": "off",
        "detail": None,
        "since": None,
        "entities": None,
        "cameras": None,
    }
    await house.connect()
    found = house.described()
    assert {
        "SmartGuard AI: Fogo",
        "SmartGuard AI: Nota de risco",
        "Portão: Alerta",
        "Portão: Conexão",
    } <= found.keys()
    status = await house.status()
    assert (status["entities"], status["cameras"]) == (len(found), 1)
    assert house.value("system/status") == "online" and house.value("cameras/portao/alert") == "OFF"
    # Cada item aponta para um tópico que existe, ou para um que só recebe alguma coisa quando há um alerta.
    for name, item in found.items():
        topics = {item.get("state_topic") or item["image_topic"], item.get("json_attributes_topic")} - {None}
        missing = topics - house.ear.kept.keys()
        assert missing <= {"smartguard/events", "smartguard/alerts/last/photo"}, name

    yard = await add_camera(admin, "Câmera 01")
    await house.until(lambda: "Câmera 01: Alerta" in house.described())
    await house.until(lambda: house.value("cameras/camera_01/status") == "unknown")
    await admin.patch(f"/api/v1/cameras/{gate}", json={"name": "Entrada"})
    await house.until(lambda: "Entrada: Alerta" in house.described())
    # O nome antigo não fica para trás, e o item é o mesmo: no Home Assistant, só muda o nome.
    assert not [topic for topic in house.ear.kept if "/portao/" in topic]
    assert house.described()["Entrada: Alerta"]["unique_id"] == found["Portão: Alerta"]["unique_id"]
    await admin.delete(f"/api/v1/cameras/{yard}")
    await house.until(lambda: "Câmera 01: Alerta" not in house.described())
    assert not [topic for topic in house.ear.kept if "camera_01" in topic or yard.hex in topic]

    await house.save(enabled=False)
    await house.until(lambda: not house.ear.kept)
    assert (await house.status())["state"] == "off"


async def test_stopping_or_crashing_leaves_the_items_unavailable(house):
    await house.connect()
    before = dict(house.ear.kept)
    await house.stop()
    await house.ear.quiet()
    assert house.value("system/status") == "offline"
    assert house.ear.kept.keys() == before.keys()
    await house.start()
    await house.until(lambda: house.value("system/status") == "online")
    # Uma queda sem despedida: quem avisa é o próprio servidor MQTT.
    house.ear.heard.clear()
    house.worker.publisher.link._client._client.socket().shutdown(socket.SHUT_RDWR)
    await house.until(
        lambda: [v for t, v in house.ear.heard if t == "smartguard/system/status"] == [b"offline", b"online"]
    )


async def test_leftovers_of_another_time_are_erased_and_others_are_respected(app, admin, house):
    gone = uuid.uuid4().hex
    ours = [
        f"homeassistant/sensor/{house.node}/{gone}_people/config", "smartguard/cameras/velha/status",
        "smartguard/cameras/velha/alert/details", "smartguard/system/gpu", "smartguard/alerts/gas",
        # São entregues aos poucos, enquanto os primeiros já estão sendo apagados.
        *(f"smartguard/cameras/velha_{number}/status" for number in range(400)),
    ]  # fmt: skip
    others = ["homeassistant/sensor/outro_smartguard/people/config", "zigbee2mqtt/porta", "frigate/stats"]
    for topic in (*ours, *others):
        await house.ear.say(topic, '{"name":"x","device":{"name":"y"}}')
    await add_camera(admin)
    await house.connect()
    await house.until(lambda: not [topic for topic in ours if topic in house.ear.kept])
    assert all(topic in house.ear.kept for topic in others)
    await house.save(enabled=False)
    await house.until(lambda: house.ear.kept.keys() == {*others})


async def test_an_item_erased_in_home_assistant_stays_erased_until_asked_again(house):
    await house.connect()
    topic = f"homeassistant/binary_sensor/{house.node}/water/config"
    await house.ear.say(topic, "")
    await house.bus.publish("camera.changed", {})
    await house.ear.quiet()
    assert topic not in house.ear.kept
    await house.save()
    await house.until(lambda: topic in house.ear.kept)


async def test_another_prefix_moves_everything(house):
    await house.connect()
    await house.save(prefix="casa/vigia", discovery_prefix="ha", photo=False)
    await house.until(lambda: "casa/vigia/system/status" in house.ear.kept)
    await house.until(lambda: all(topic.startswith(("casa/vigia/", "ha/")) for topic in house.ear.kept))
    assert not [topic for topic in house.ear.kept if "photo" in topic]
    assert house.described()["SmartGuard AI: Fogo"]["state_topic"] == "casa/vigia/alerts/fire"


async def test_another_server_with_its_own_certificate(house, broker):
    other = {"broker": "other", "host": broker.inner_address, "port": 8883, "tls": True, "user": "smartguard"}
    await house.save(**other, password=USERS["smartguard"])
    status = await house.until(lambda: failed(house))
    assert "certificado" in status["detail"]
    await house.save(**other, verify_tls=False, password="errada")
    status = await house.until(lambda: failed(house, "recusou"))
    assert status["detail"] == "O servidor MQTT recusou o usuário ou a senha."
    await house.connect(**other, verify_tls=False, password=USERS["smartguard"])
    assert house.value("system/status") == "online"


async def failed(house: House, text: str = "") -> dict | None:
    status = await house.status()
    return status if status["state"] == "error" and text in status["detail"] else None


async def test_the_link_survives_a_restart_of_the_server(app, admin, house, book, broker):  # noqa: F811
    gate = await add_camera(admin)
    await house.connect()
    await house.happen(book, happened(gate, utcnow(), active=True))
    await house.until(lambda: len(house.events()) == 1)
    await asyncio.to_thread(broker.stop)
    status = await house.until(lambda: failed(house))
    assert "não há servidor MQTT nesta porta" in status["detail"] or "caiu" in status["detail"]
    # O que acontece nesse meio tempo aparece na volta, mas sem um aviso atrasado do que já tinha sido contado.
    await admin.patch(f"/api/v1/cameras/{gate}", json={"name": "Entrada"})
    await asyncio.to_thread(broker.start)
    async with Patient(broker) as ear:
        await house.until(lambda: ear.text("smartguard/cameras/entrada/alert") == "ON", 20)
        await house.until(lambda: ear.text("smartguard/system/status") == "online")
        await house.until(lambda: not [topic for topic in ear.kept if "/portao/" in topic])
        await ear.quiet()
        assert not [topic for topic, _ in ear.heard if topic == "smartguard/events"]


class Patient(Ear):
    """Espera o servidor MQTT voltar."""

    async def __aenter__(self):
        for _ in range(100):
            try:
                return await super().__aenter__()
            except Exception:
                await asyncio.sleep(0.1)
        raise AssertionError("o servidor MQTT não voltou")


# ---------------------------------------------------------------- alertas


@pytest.mark.media
async def test_an_alert_arrives_complete_and_in_order(app, admin, settings, house, book, filmed):  # noqa: F811
    gate = await add_camera(admin)
    await house.connect()
    await house.ear.quiet()
    house.ear.heard.clear()
    clip = await with_video(app, settings, filmed, gate, at := ago(seconds=2))
    incident = await house.happen(book, happened(gate, at, clip_id=clip.id, active=True))
    await house.until(lambda: "smartguard/alerts/last/photo" in house.ear.kept)
    for name in ("alerts/intrusion", "cameras/portao/alert"):
        assert house.value(name) == "ON" and house.about(name)["incident"] == str(incident.id)
    assert house.value("risk/score") == str(incident.score) == "50"
    assert house.about("risk/score")["reasons"][0].startswith("Entrada em área restrita")
    (event,) = house.events()
    assert (event["event_type"], event["kind"], event["level"]) == ("Invasão", "intrusion", "suspect")
    assert event["text"].startswith("Portão, ") and event["text"].endswith("Risco 50 de 100.")
    assert house.value("alerts/last") == event["title"] == "Entrada em área restrita: Jardim"
    assert house.about("alerts/last") == {key: value for key, value in event.items() if key != "event_type"}
    # O aviso vem depois de tudo o que o explica, e não fica guardado para quem chegar depois.
    topics = [f"smartguard/{name}" for name in ("alerts/intrusion", "alerts/last/details", "alerts/last", "events")]
    assert house.ear.order(*topics) == topics
    assert "smartguard/events" not in house.ear.kept
    photo = house.ear.kept["smartguard/alerts/last/photo"]
    assert photo.startswith(b"\xff\xd8") and photo != NO_PHOTO.read_bytes()

    # Alguém olhou e não era nada: desliga na hora. O último alerta continua contando o que foi avisado.
    await house.change(incident, review="harmless")
    await house.until(lambda: house.value("alerts/intrusion") == "OFF" == house.value("cameras/portao/alert"))
    assert house.value("risk/score") == "0" and house.about("alerts/intrusion") == {}
    assert house.value("alerts/last") == "Entrada em área restrita: Jardim" and len(house.events()) == 1


async def test_an_alert_is_repeated_only_when_it_gets_worse(app, admin, house, book):  # noqa: F811
    gate = await add_camera(admin)
    await house.connect()
    who = uuid.uuid4()
    incident = await house.happen(book, happened(gate, ago(seconds=3), "dwell", track_id=who, level="attention"))
    await house.until(lambda: len(house.events()) == 1)
    assert house.events()[0]["event_type"] == "Comportamento suspeito"
    await house.change(incident, score=incident.score + 1)
    await house.until(lambda: house.value("risk/score") == str(incident.score + 1))
    assert len(house.events()) == 1
    # Parar e ligar de novo não conta a mesma coisa outra vez.
    await house.stop()
    await house.start()
    await house.until(lambda: house.value("system/status") == "online")
    await house.ear.quiet()
    assert len(house.events()) == 1
    worse = await house.happen(book, happened(gate, utcnow(), "crossing", track_id=who, level="critical"))
    assert worse.id == incident.id
    await house.until(lambda: len(house.events()) == 2)
    assert house.events()[1]["event_type"] == "Invasão"
    # Encerrado o incidente, o que foi contado dele é esquecido.
    await house.change(incident, open=False)
    await house.until(lambda: house.value("alerts/intrusion") == "OFF")
    assert not await house.redis.hgetall("sg:integration:mqtt:told")


async def test_a_sensor_far_from_the_cameras_sends_the_neutral_picture(app, admin, house, book):  # noqa: F811
    sensor = uuid.UUID(await smoke_sensor(admin))
    await house.connect()
    event = happened(
        None, utcnow(), "smoke_sensor", camera_name=None, sensor_id=sensor, sensor_name="Fumaça da cozinha",
        kind="smoke", zone_name=None, zone_kind=None, track_id=None, box=None, level="critical", details={},
        active=True,
    )  # fmt: skip
    await house.happen(book, event)
    await house.until(lambda: house.ear.kept.get("smartguard/alerts/last/photo") == NO_PHOTO.read_bytes())
    (told,) = house.events()
    assert (told["event_type"], told["sensors"], told["cameras"]) == ("Fumaça", ["Fumaça da cozinha"], [])


async def test_the_test_button_sends_a_test(admin, house):
    assert (await admin.post(f"{URL}/test")).status_code == 409
    await house.connect()
    assert (await admin.post(f"{URL}/test")).status_code == 202
    await house.until(lambda: "smartguard/alerts/last/photo" in house.ear.kept)
    (told,) = house.events()
    assert (told["event_type"], told["simulation"], told["score"]) == ("Teste", True, 0)
    # Um teste não liga alerta nenhum.
    assert house.value("alerts/intrusion") == "OFF" and house.value("system/problem") is not None


# ---------------------------------------------------------------- situações em tempo real


async def test_numbers_follow_the_services(admin, house, monkeypatch):
    monkeypatch.setattr(panorama._Counts, "DROP", timedelta(seconds=0.5))
    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")
    await house.connect()
    assert house.value("stats/people") == "None" and house.value("stats/cameras_offline") == "0"

    async def seen(**counts) -> None:
        boards = {
            camera: {**vision_state.UNKNOWN, "state": "active", "counts": {"person": count, "car": 3}}
            for camera, count in ((gate, counts["gate"]), (yard, counts["yard"]))
        }
        await vision_state.board.write(house.redis, boards)
        await house.bus.publish("track.count", {"id": gate, "counts": {}})

    await seen(gate=2, yard=1)
    await house.until(lambda: house.value("stats/people") == "3")
    assert (house.value("cameras/portao/people"), house.value("cameras/quintal/people")) == ("2", "1")
    start = asyncio.get_running_loop().time()
    await seen(gate=0, yard=1)
    await house.until(lambda: house.value("cameras/portao/people") == "0")
    assert asyncio.get_running_loop().time() - start > 0.4

    down = {**cameras_state.UNKNOWN, "status": "offline", "since": ago(seconds=90)}
    await cameras_state.board.write(house.redis, {gate: down, yard: {**down, "status": "online"}})
    await recorder_state.board.write(
        house.redis, {yard: {**recorder_state.UNKNOWN, "state": "waiting", "since": ago(seconds=90)}}
    )
    storage = {
        "level": "attention", "code": "recycling", "percent": 95.4, "total": 2e12, "used": 1.9e12, "free": 1e11,
        "fits_days": 12.6,
    }  # fmt: skip
    await house.redis.set(recorder_state.STORAGE_KEY, json.dumps(storage))
    await house.bus.publish("camera.status", {"id": gate})
    await house.until(lambda: house.value("stats/cameras_offline") == "1")
    assert house.about("stats/cameras_offline") == {"cameras": ["Portão"]}
    assert house.value("cameras/portao/status") == "offline" and house.value("cameras/quintal/recording") == "OFF"
    assert house.value("system/storage") == "95"
    assert house.about("system/storage") == {"free_gb": 100, "total_gb": 2000, "days": 13, "situation": "recycling"}
    assert house.value("system/problem") == "ON"
    problems = house.about("system/problem")["problems"]
    assert "O disco chegou ao limite" in problems and "Quintal não está sendo gravada" in problems


async def test_what_is_known_remains_while_the_database_is_down(app, admin, house, monkeypatch):
    await add_camera(admin)
    await house.connect()

    async def down(self):
        raise OSError("sem banco")

    monkeypatch.setattr(panorama.Panorama, "_load", down)
    async with app.state.db.session() as session:
        await session.execute(delete(Camera))
    await house.bus.publish("camera.changed", {})
    await house.bus.publish("camera.status", {})
    await house.ear.quiet()
    assert "Portão: Alerta" in house.described() and house.value("system/status") == "online"
    monkeypatch.undo()
    await house.bus.publish("camera.changed", {})
    await house.until(lambda: "Portão: Alerta" not in house.described())
