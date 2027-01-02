"""Avisos sobre a própria vigilância: câmera caída, disco cheio, serviço parado e falta de luz."""

import json
from datetime import timedelta

import pytest
from sqlalchemy import delete, select, update

from backend.cameras.state import board
from backend.core.bus import METRICS_HISTORY, SERVICES_KEY, dumps
from backend.core.clock import utcnow
from backend.database.models import Notification, Recipient
from backend.integrations.state import STATUS_KEY as HOME_KEY
from backend.notifications import watch
from backend.notifications.message import Place, about_system, plain
from backend.notifications.watch import ALIVE_KEY, Watch
from backend.recorder.state import STORAGE_KEY
from backend.system.settings import GeneralSettings
from tests.test_behavior_api import store
from tests.test_engine_environment import smoke_sensor
from tests.test_recordings_api import add_camera

pytestmark = pytest.mark.integration
TOPICS = ["cameras", "storage", "server"]


class House:
    """Uma casa em que o tempo passa quando o teste manda."""

    def __init__(self, app) -> None:
        self.app, self.redis = app, app.state.redis
        self.watch = Watch(app.state.db, self.redis)
        self.now = utcnow()
        self.statuses: dict[str, dict] = {}
        self.services: dict[str, dict] = {}
        self.seen: set = set()

    def restart(self) -> None:
        self.watch = Watch(self.app.state.db, self.redis)

    async def person(self, name="Ana", address="777", **changes) -> Recipient:
        values = {"system": TOPICS, "since": utcnow(), **changes}
        person = Recipient(name=name, channel="telegram", address=address, **values)
        await store(self.app, person)
        return person

    async def camera(self, camera_id, status: str, reason: str | None = None) -> None:
        self.statuses[str(camera_id)] = {"status": status, "since": self.now, "code": None, "reason": reason}

    def service(self, name: str, label: str, status: str) -> None:
        self.services[name] = {"name": name, "label": label, "status": status, "since": self.now}

    async def disk(self, code: str | None, percent: float = 50) -> None:
        await self.redis.set(STORAGE_KEY, dumps({"level": "ok", "code": code, "percent": percent}))

    async def wait(self, seconds: float, *, every: float = 5) -> list[str]:
        """Deixa o tempo passar e devolve as mensagens novas, com o nome de quem recebe."""
        for _ in range(round(seconds / every)):
            self.now += timedelta(seconds=every)
            await board.write(self.redis, self.statuses)
            await self.redis.set(SERVICES_KEY, dumps([*self.services.values()]))
            await self.watch.look({"telegram"})
        return await self.news()

    async def news(self) -> list[str]:
        async with self.app.state.db.session() as session:
            rows = [*await session.scalars(select(Notification).order_by(Notification.created_at, Notification.id))]
        fresh = [row for row in rows if row.id not in self.seen and row.status == "waiting"]
        self.seen |= {row.id for row in fresh}
        place = Place.of(GeneralSettings())
        return [f"{r.recipient_name}: {plain(about_system(r.details, now=self.now, place=place))}" for r in fresh]

    async def deliver(self) -> None:
        async with self.app.state.db.session() as session:
            await session.execute(update(Notification).values(status="sent"))


@pytest.fixture
async def house(app, admin, monkeypatch) -> House:
    found = House(app)
    monkeypatch.setattr(watch, "utcnow", lambda: found.now)
    return found


async def test_cameras_that_fall_together_are_one_message(admin, house):
    gate, yard, street = [await add_camera(admin, name) for name in ("Portão", "Quintal", "Rua")]
    await house.person()
    await house.person("Só o portão", "2", camera_ids=[gate])
    await house.person("Sem avisos", "3", system=["storage"])
    await house.camera(street, "online")
    await house.camera(gate, "offline", "A câmera não respondeu.")
    await house.wait(20)
    await house.camera(yard, "offline", "A câmera não respondeu.")
    assert await house.wait(95) == []
    messages = await house.wait(10)
    assert sorted(message.split(":")[0] for message in messages) == ["Ana", "Só o portão"]
    (all_of_them,) = [message for message in messages if message.startswith("Ana")]
    (only_one,) = [message for message in messages if message.startswith("Só")]
    assert "2 câmeras estão sem imagem" in all_of_them
    assert "Câmeras: Portão e Quintal" in all_of_them
    assert "Motivo: A câmera não respondeu." in all_of_them
    assert "Uma câmera está sem imagem" in only_one
    assert "Quintal" not in only_one
    await house.deliver()
    # Dito uma vez. Nem uma hora depois, nem com o serviço religado, repete.
    assert await house.wait(3600, every=60) == []
    house.restart()
    assert await house.wait(60) == []

    await house.camera(gate, "online")
    await house.wait(10)
    await house.camera(yard, "online")
    messages = await house.wait(60)
    assert sorted(message.split("\n")[2] for message in messages) == ["2 câmeras voltaram", "A câmera voltou"]
    assert any("Tempo sem imagem: 1 h" in message for message in messages)


async def test_a_camera_that_comes_and_goes_says_nothing(admin, house):
    gate = await add_camera(admin)
    await house.person()
    for _ in range(4):
        await house.camera(gate, "offline")
        assert await house.wait(60) == []
        await house.camera(gate, "online")
        assert await house.wait(60) == []
    # Voltou antes de o aviso conseguir sair: as duas mensagens perdem o sentido.
    await house.camera(gate, "offline")
    assert len(await house.wait(130)) == 1
    await house.camera(gate, "online")
    assert await house.wait(60) == []
    async with house.app.state.db.session() as session:
        (row,) = await session.scalars(select(Notification))
    assert (row.status, row.error) == ("canceled", "Voltou ao normal antes do envio.")


async def test_a_camera_removed_while_offline_is_forgotten(admin, house):
    gate = await add_camera(admin)
    await house.person()
    await house.camera(gate, "offline")
    assert len(await house.wait(130)) == 1
    await house.deliver()
    assert (await admin.patch(f"/api/v1/cameras/{gate}", json={"enabled": False})).status_code == 200
    await house.wait(10)
    assert await house.redis.hgetall(watch.TOLD_KEY) == {}


async def test_losing_what_was_said_does_not_repeat_it(admin, house):
    gate = await add_camera(admin)
    await house.person()
    await house.camera(gate, "offline")
    assert len(await house.wait(130)) == 1
    await house.deliver()
    await house.redis.delete(watch.TOLD_KEY)
    assert await house.wait(30) == []
    await house.camera(gate, "online")
    assert len(await house.wait(60)) == 1  # e ainda se sabe a quem dizer que voltou


async def test_the_disk(house):
    await house.person()
    await house.person("Só câmeras", "2", system=["cameras"])
    await house.disk(None)
    assert await house.wait(60) == []
    await house.disk("recycling", 91.6)
    assert await house.wait(55) == []
    (message,) = await house.wait(15)
    assert "O disco chegou ao limite" in message
    assert "Ocupado: 92 %" in message
    # Fica indo e voltando no limite, o que é normal em um disco cheio de gravações.
    for _ in range(3):
        await house.disk(None)
        assert await house.wait(90) == []
        await house.disk("recycling", 91)
        assert await house.wait(90) == []
    await house.disk("stopped", 99)
    (message,) = await house.wait(5)
    assert "🔴" in message
    assert "A gravação parou" in message
    await house.deliver()
    # Voltou a gravar. O limite continua lá, mas isso já foi dito hoje.
    await house.disk("recycling", 91)
    (message,) = await house.wait(90)
    assert "a gravação continua" in message


async def test_services_that_stop_and_come_back(house):
    await house.person()
    house.service("recorder", "Gravação", "online")
    house.service("vision", "Análise de imagens", "online")
    house.service("notifier", "Alertas no celular", "offline")
    assert await house.wait(120) == []
    house.service("recorder", "Gravação", "offline")
    assert await house.wait(60) == []  # uma atualização
    house.service("recorder", "Gravação", "online")
    assert await house.wait(30) == []
    house.service("vision", "Análise de imagens", "offline")
    await house.wait(20)
    house.service("recorder", "Gravação", "offline")
    (message,) = await house.wait(75)
    assert "Partes do sistema pararam" in message
    assert "Nenhuma câmera está sendo gravada." in message
    assert "ninguém está analisando as imagens" in message
    await house.deliver()
    house.service("recorder", "Gravação", "online")
    (message,) = await house.wait(100)
    assert "Uma parte do sistema voltou" in message
    assert "Gravação" in message
    await house.deliver()
    house.service("vision", "Análise de imagens", "online")
    (message,) = await house.wait(30)
    assert "O sistema voltou a funcionar por inteiro" in message


async def test_without_the_monitor_nobody_is_watching(house):
    await house.person()
    await house.wait(10)
    await house.redis.delete(SERVICES_KEY)
    for _ in range(25):
        house.now += timedelta(seconds=5)
        await house.watch.look({"telegram"})
    (message,) = await house.news()
    assert "Monitor do sistema" in message


async def test_the_house_matters_only_to_who_has_sensors(admin, house):
    await house.person()
    since = house.now.isoformat()
    await house.redis.set(HOME_KEY, json.dumps({"state": "error", "since": since}))
    assert await house.wait(400) == []
    await smoke_sensor(admin)
    (message,) = await house.wait(5)
    assert "Home Assistant" in message
    assert "fumaça" in message


@pytest.mark.parametrize(("measured", "says"), [(False, 1), (True, 0)])
async def test_a_power_cut_is_told_when_the_light_comes_back(house, measured, says):
    await house.person()
    went = house.now - timedelta(hours=3)
    await house.redis.set(ALIVE_KEY, went.isoformat())
    for minutes in range(180 if measured else 2):  # o monitor mediu a máquina enquanto este serviço estava parado?
        moment = went + timedelta(minutes=minutes)
        await house.redis.xadd(METRICS_HISTORY, {"d": "{}"}, id=f"{round(moment.timestamp() * 1000)}-0")
    assert await house.watch.wake_up({"telegram"}) == says
    if says:
        (message,) = await house.news()
        assert "O sistema ficou parado e voltou" in message
        assert "Tempo parado: 2 h 59 min" in message
    # Religar o serviço logo depois não conta a mesma coisa de novo.
    assert await house.watch.wake_up({"telegram"}) == 0


async def test_nobody_to_tell_is_not_an_error(admin, house):
    gate = await add_camera(admin)
    ana = await house.person()
    await house.camera(gate, "offline")
    assert len(await house.wait(130)) == 1
    await house.deliver()
    async with house.app.state.db.session() as session:
        await session.execute(delete(Recipient).where(Recipient.id == ana.id))
    await house.camera(gate, "online")
    assert await house.wait(60) == []
