"""Histórico de passagens, análise ao vivo e permissões, com banco e Redis de verdade. Só a IA é simulada."""

import asyncio
import json
import time
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from websockets.asyncio.client import connect

from backend.cameras.state import board as cameras_board
from backend.core.bus import dumps
from backend.core.clock import utcnow
from backend.core.ids import uuid7
from backend.database.models import Camera, ObjectTrack, TrackHour
from backend.detection.state import ENGINE_KEY, STREAM, board
from backend.detection.visits import Scene, TrackRow
from backend.tracking.files import photo_path
from backend.tracking.plane import Plane
from backend.tracking.store import TrackStore
from tests.test_recordings_api import add_camera, ago, iso

pytestmark = pytest.mark.integration
API = "/api/v1"


@pytest.fixture
def store(app, settings) -> TrackStore:
    return TrackStore(app.state.db, settings.data_dir)


def passage(camera_id: uuid.UUID, start: datetime, seconds: float = 10, **changes) -> TrackRow:
    values = {
        "id": uuid7(), "camera_id": camera_id, "number": 1, "kind": "person", "score": 0.9,
        "started_at": start.timestamp(), "ended_at": start.timestamp() + seconds, "active": False,
        "still_ms": 0, "moved": 5.0, "distance": 6.0, "top_speed": 1.4, "heading": 90,
        "path": [(0, 0.1, 0.2, 0.05, 0.3), (1000, 0.2, 0.2, 0.05, 0.3)], "photo": None,
    }  # fmt: skip
    return TrackRow(**{**values, **changes})


async def keep(store: TrackStore, *rows: TrackRow) -> None:
    for row in rows:
        store.put(row)
    await store.save()


async def hours(app) -> list[tuple]:
    async with app.state.db.session() as session:
        rows = await session.scalars(select(TrackHour).order_by(TrackHour.hour, TrackHour.kind))
        return [(row.hour, row.kind, row.passages, row.peak, row.seconds) for row in rows]


# ---------------------------------------------------------------- histórico


async def test_a_passage_is_updated_until_it_ends(app, admin, store, settings):
    camera_id, start = await add_camera(admin), ago(minutes=5)
    first = passage(camera_id, start, 1, active=True, photo=b"foto pequena", moved=0.2, heading=None)
    await keep(store, first)
    file = settings.data_dir / photo_path(first.id, camera_id, start)
    assert file.read_bytes() == b"foto pequena"

    # Duas versões antes de salvar: fica a mais nova, sem perder a foto que só a anterior trazia.
    store.put(replace(first, ended_at=first.started_at + 20, photo=b"foto melhor"))
    store.put(replace(first, ended_at=first.started_at + 30, active=False, photo=None, moved=12.0, heading=180))
    await store.save()
    assert file.read_bytes() == b"foto melhor"
    assert [item.name for item in file.parent.iterdir()] == [file.name]

    page = (await admin.get(f"{API}/tracks")).json()
    assert page["next"] is None
    (item,) = page["items"]
    assert (item["kind"], item["active"], item["photo"], item["heading"], item["moved"]) == (
        "person", False, True, 180, 12.0,
    )  # fmt: skip
    assert datetime.fromisoformat(item["ended_at"]) - datetime.fromisoformat(item["started_at"]) == timedelta(
        seconds=30
    )
    assert "path" not in item
    detail = (await admin.get(f"{API}/tracks/{item['id']}")).json()
    assert detail["path"] == [[0, 0.1, 0.2, 0.05, 0.3], [1000, 0.2, 0.2, 0.05, 0.3]]
    photo = await admin.get(f"{API}/tracks/{item['id']}/photo.jpg")
    assert (photo.status_code, photo.content, photo.headers["content-type"]) == (200, b"foto melhor", "image/jpeg")
    assert "private" in photo.headers["cache-control"]


async def test_nothing_is_lost_while_the_database_is_down(app, admin, store, monkeypatch):
    camera_id = await add_camera(admin)
    rows = [passage(camera_id, ago(minutes=i)) for i in range(5)]
    gone = passage(uuid.uuid4(), ago(minutes=1), photo=b"x")  # câmera excluída no meio do caminho
    real = app.state.db.session

    def broken():
        raise ConnectionRefusedError("banco fora do ar")

    monkeypatch.setattr(app.state.db, "session", broken)
    with pytest.raises(ConnectionRefusedError):
        await keep(store, *rows, gone)
    assert len(store.pending) == 6
    monkeypatch.setattr(app.state.db, "session", real)
    store.put(replace(rows[0], moved=99.0))
    await store.save()
    assert not store.pending
    items = (await admin.get(f"{API}/tracks")).json()["items"]
    assert len(items) == 5
    assert items[0]["moved"] == 99.0


async def test_memory_has_a_limit_when_the_database_never_returns(app, admin, store, monkeypatch, caplog):
    monkeypatch.setattr("backend.tracking.store._MAX_PENDING", 3)
    camera_id = await add_camera(admin)
    rows = [passage(camera_id, ago(minutes=i)) for i in range(5)]
    for row in rows:
        store.put(row)
    assert [*store.pending] == [row.id for row in rows[2:]]
    assert caplog.text.count("está incompleto") == 1


async def test_what_was_open_when_the_power_went_out_is_closed(app, admin, store):
    camera_id, now = await add_camera(admin), utcnow()
    old = now - timedelta(days=3)
    await keep(store, passage(camera_id, old, 15, active=True), passage(camera_id, now - timedelta(hours=6), 15))
    await store.recover()
    async with app.state.db.session() as session:
        assert await session.scalar(select(func.count()).where(ObjectTrack.active)) == 0
    # O resumo das horas em que o serviço ficou parado também é completado.
    assert sum(item[2] for item in await hours(app)) == 2


async def test_history_expires_with_the_photos(app, admin, store, settings):
    kept, removed = await add_camera(admin), await add_camera(admin, "Antiga")
    old, new = passage(kept, ago(days=40), photo=b"a"), passage(kept, ago(days=2), photo=b"b")
    other = passage(removed, ago(days=2), photo=b"c")
    await keep(store, old, new, other)
    root = settings.data_dir / "tracks"
    (root / "anotações").mkdir()  # o que não foi criado por este serviço não é tocado
    assert (await admin.delete(f"{API}/cameras/{removed}")).status_code in (200, 202, 204)
    assert await store.expire(30) == 1
    photos = {path.read_bytes() for path in root.rglob("*.jpg")}
    assert photos == {b"b"}
    assert (root / "anotações").is_dir()
    assert [item["id"] for item in (await admin.get(f"{API}/tracks")).json()["items"]] == [str(new.id)]


# ---------------------------------------------------------------- resumo por hora


async def test_the_hourly_summary_counts_arrivals_time_and_peak(app, admin, store):
    camera_id = await add_camera(admin)
    hour = utcnow().replace(minute=0, second=0, microsecond=0) - timedelta(hours=2)
    minute = timedelta(minutes=1)
    await keep(
        store,
        passage(camera_id, hour + 10 * minute, 120),
        passage(camera_id, hour + 11 * minute, 120),  # dois ao mesmo tempo
        passage(camera_id, hour + 30 * minute, 60),
        passage(camera_id, hour + 59 * minute, 120),  # atravessa a virada da hora
        passage(camera_id, hour + 5 * minute, 3000, kind="car", moved=0.1),  # estacionado
        passage(camera_id, hour + 6 * minute, 10, kind="car", moved=30),
    )
    await store.summarize()
    expected = [
        (hour, "car", 1, 2, 3010),
        (hour, "person", 4, 2, 360),
        (hour + timedelta(hours=1), "person", 0, 1, 60),
    ]
    assert await hours(app) == expected
    await store.summarize()  # refazer não soma de novo
    assert await hours(app) == expected

    window = {"from": iso(hour), "to": iso(hour + timedelta(hours=3))}
    found = (await admin.get(f"{API}/tracks/activity", params=window)).json()
    assert [(item["kind"], item["passages"], item["seconds"]) for item in found] == [
        ("car", 1, 3010), ("person", 4, 360), ("person", 0, 60),
    ]  # fmt: skip
    # Por dia, no fuso do local.
    daily = (await admin.get(f"{API}/tracks/activity", params={**window, "by": "day"})).json()
    assert sum(item["passages"] for item in daily if item["kind"] == "person") == 4
    assert all(datetime.fromisoformat(item["start"]).astimezone(UTC).hour == 3 for item in daily)
    other = {**window, "camera_id": str(uuid.uuid4())}
    assert (await admin.get(f"{API}/tracks/activity", params=other)).json() == []
    wrong = await admin.get(f"{API}/tracks/activity", params={"from": iso(ago(days=90)), "to": iso(utcnow())})
    assert wrong.status_code == 422


async def test_cameras_are_compared_over_a_period(app, admin, store):
    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")
    hour = utcnow().replace(minute=0, second=0, microsecond=0) - timedelta(hours=2)
    minute = timedelta(minutes=1)
    await keep(
        store,
        passage(gate, hour + 10 * minute, 60), passage(gate, hour + 70 * minute, 60),
        passage(gate, hour + 70 * minute, 60), passage(yard, hour + 5 * minute, 30, kind="dog"),
    )  # fmt: skip
    await store.summarize()
    window = {"from": iso(hour), "to": iso(hour + timedelta(hours=3))}
    found = (await admin.get(f"{API}/tracks/cameras", params=window)).json()
    fields = ("camera_id", "kind", "passages", "peak", "seconds")
    assert {tuple(item[field] for field in fields) for item in found} == {
        (str(gate), "person", 3, 2, 180), (str(yard), "dog", 1, 1, 30),
    }  # fmt: skip
    first = {**window, "to": iso(hour + timedelta(hours=1))}
    assert len((await admin.get(f"{API}/tracks/cameras", params=first)).json()) == 2


async def test_the_calendar_uses_local_days(app, admin, store):
    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")
    # 2h59 em Londres ainda é a noite anterior em São Paulo.
    night = utcnow().replace(hour=2, minute=30, second=0, microsecond=0) - timedelta(days=2)
    await keep(store, passage(gate, night), passage(yard, night + timedelta(hours=10), kind="car", moved=0))
    async with app.state.db.session() as session:
        await store._summarize(session, night)
    assert (await admin.get(f"{API}/tracks/days")).json() == [f"{night - timedelta(days=1):%Y-%m-%d}"]
    assert (await admin.get(f"{API}/tracks/days", params={"camera_id": str(yard)})).json() == []


# ---------------------------------------------------------------- consultas


async def test_list_filters_and_pages(app, admin, store):
    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")
    start = ago(hours=3)
    rows = [passage(gate if i % 2 else yard, start + timedelta(minutes=i), number=i) for i in range(10)]
    parked = passage(gate, start + timedelta(minutes=30), kind="car", moved=0.2, number=50)
    truck = passage(gate, start + timedelta(minutes=31), kind="truck", moved=20, number=51)
    await keep(store, *rows, parked, truck)

    async def numbers(**params) -> list[int]:
        answer = await admin.get(f"{API}/tracks", params=params)
        assert answer.status_code == 200, answer.text
        return [item["number"] for item in answer.json()["items"]]

    assert await numbers() == [51, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0]
    assert await numbers(parked=True, group="vehicle") == [51, 50]
    assert await numbers(group=["vehicle", "animal"]) == [51]
    assert await numbers(camera_id=str(yard)) == [8, 6, 4, 2, 0]
    period = {"since": iso(start + timedelta(minutes=3)), "until": iso(start + timedelta(minutes=6))}
    assert await numbers(**period) == [5, 4, 3]

    seen, cursor = [], None
    while True:
        page = (
            await admin.get(f"{API}/tracks", params={"limit": 4, **({"cursor": cursor} if cursor else {})})
        ).json()
        seen += [item["number"] for item in page["items"]]
        if not (cursor := page["next"]):
            break
    assert seen == [51, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0]
    assert (await admin.get(f"{API}/tracks", params={"cursor": "x"})).status_code == 422
    assert (await admin.get(f"{API}/tracks", params={"group": "alien"})).status_code == 422


async def test_marks_join_neighbours_for_the_timeline(app, admin, store):
    camera_id, start = await add_camera(admin), ago(hours=2)
    second = timedelta(seconds=1)
    await keep(
        store,
        passage(camera_id, start, 10),
        passage(camera_id, start + 12 * second, 10),  # 2 s depois: continua
        passage(camera_id, start + 60 * second, 5),
        passage(camera_id, start + 2 * second, 4, kind="car", moved=9),
        passage(camera_id, start, 3000, kind="car", moved=0),  # estacionado não marca a linha do tempo
    )
    params = {"camera_id": str(camera_id), "from": iso(start - 60 * second), "to": iso(start + 600 * second)}
    marks = (await admin.get(f"{API}/tracks/marks", params=params)).json()
    assert [(item["group"], item["count"]) for item in marks] == [("person", 2), ("vehicle", 1), ("person", 1)]
    assert datetime.fromisoformat(marks[0]["ended_at"]) == start + 22 * second
    late = {**params, "from": iso(start + 15 * second)}
    assert len((await admin.get(f"{API}/tracks/marks", params=late)).json()) == 2
    assert (
        await admin.get(f"{API}/tracks/marks", params={**params, "camera_id": str(uuid.uuid4())})
    ).status_code == 404


async def test_today_starts_at_local_midnight(app, admin, store):
    camera_id = await add_camera(admin)
    today = (await admin.get(f"{API}/tracks/today")).json()
    midnight = datetime.fromisoformat(today["since"])
    assert midnight.utcoffset() == timedelta(hours=-3)
    assert (midnight.hour, midnight.minute) == (0, 0)
    assert today["total"] == {}
    await keep(
        store, passage(camera_id, midnight - timedelta(minutes=5)), passage(camera_id, midnight),
        passage(camera_id, midnight, kind="dog"), passage(camera_id, midnight, kind="car", moved=0),
    )  # fmt: skip
    today = (await admin.get(f"{API}/tracks/today")).json()
    assert today["total"] == {"person": 1, "dog": 1}
    assert today["cameras"] == {str(camera_id): {"person": 1, "dog": 1}}


# ---------------------------------------------------------------- permissões e ajustes


async def test_each_role_sees_only_what_it_may(app, admin, new_browser, store):
    camera_id = await add_camera(admin)
    row = passage(camera_id, ago(minutes=3), photo=b"x")
    await keep(store, row)
    window = {"from": iso(ago(hours=1)), "to": iso(utcnow())}
    places = {
        f"{API}/detection/status": {}, f"{API}/tracks/today": {}, f"{API}/tracks": {}, f"{API}/tracks/{row.id}": {},
        f"{API}/tracks/{row.id}/photo.jpg": {}, f"{API}/tracks/activity": window, f"{API}/tracks/cameras": window,
        f"{API}/tracks/days": {},
        f"{API}/tracks/marks": {**window, "camera_id": str(camera_id)},
    }  # fmt: skip

    async def answers(browser) -> list[int]:
        return [(await browser.get(place, params=params)).status_code for place, params in places.items()]

    assert await answers(admin) == [200] * 9
    assert await answers(new_browser()) == [401] * 9
    for role, expected in (("operator", [200] * 9), ("viewer", [200, 200, *[403] * 7])):
        created = await admin.post(
            f"{API}/users",
            json={"username": role, "full_name": role, "password": "senha-provisoria-1", "role": role},
        )
        assert created.status_code == 201, created.text
        browser = new_browser()
        await browser.login(role, "senha-provisoria-1")
        changed = await browser.post(
            f"{API}/auth/password",
            json={"current_password": "senha-provisoria-1", "new_password": "girassol-roxo-52"},
        )
        assert changed.status_code in (200, 204), changed.text
        await browser.login(role, "girassol-roxo-52")
        assert await answers(browser) == expected, role
    assert (await admin.get(f"{API}/tracks/{uuid.uuid4()}")).status_code == 404


async def test_settings_of_the_system_and_of_each_camera(app, admin):
    camera_id = await add_camera(admin)
    general = (await admin.get(f"{API}/system/settings/detection")).json()
    assert general == {"enabled": True, "model": "auto", "device": "auto", "history_days": 30}
    saved = await admin.put(f"{API}/system/settings/detection", json={**general, "history_days": 7})
    assert saved.status_code == 200
    wrong = await admin.put(f"{API}/system/settings/detection", json={**general, "device": "abaco"})
    assert wrong.status_code == 422

    place = f"{API}/cameras/{camera_id}/options/detection"
    own = (await admin.get(place)).json()
    assert own["objects"] == ["person", "vehicle", "motorcycle", "bicycle", "animal"]
    assert (await admin.put(place, json={**own, "objects": ["animal", "person"], "fps": 3})).status_code == 200
    async with app.state.db.session() as session:
        camera = await session.get(Camera, camera_id)
    # Só as diferenças são guardadas: um padrão melhor, no futuro, vale para todas as câmeras.
    assert camera.options == {"detection": {"objects": ["person", "animal"], "fps": 3}}
    assert (await admin.put(place, json={**own, "fps": 200})).status_code == 422
    assert (await admin.put(place, json={**own, "objects": []})).status_code == 422


async def test_status_says_when_the_service_is_stopped(app, admin):
    camera_id = await add_camera(admin)
    status = (await admin.get(f"{API}/detection/status")).json()
    assert status["engine"] is None
    assert status["cameras"] == {}
    assert status["unknown"]["state"] == "unknown"
    await board.write(app.state.redis, {camera_id: {"state": "active", "counts": {"person": 2}}})
    await app.state.redis.set(ENGINE_KEY, dumps({"model": "yolo26n"}), ex=60)
    status = (await admin.get(f"{API}/detection/status")).json()
    assert status["engine"]["model"] == "yolo26n"
    assert status["cameras"][str(camera_id)]["counts"] == {"person": 2}


# ---------------------------------------------------------------- ao vivo


async def test_boxes_only_reach_who_is_watching(app, live_server, admin):
    gate, yard = str(uuid.uuid4()), str(uuid.uuid4())
    headers = {"Cookie": f"sg_session={admin.cookies['sg_session']}"}

    async def see(camera: str, number: int) -> None:
        message = {
            "camera": camera,
            "at": round(utcnow().timestamp() * 1000) - 300,
            "tracks": [{"n": number}],
            "ended": [],
        }
        await app.state.redis.xadd(STREAM, {"c": camera, "d": dumps(message)})

    async def frames(ws, seconds: float = 0.6) -> list[tuple[str, int]]:
        found = []
        try:
            async with asyncio.timeout(seconds):
                while True:
                    message = json.loads(await ws.recv())
                    if message["type"] == "track.frame":
                        assert 250 < message["data"]["age"] < 3000
                        found.append((message["data"]["camera"], message["data"]["tracks"][0]["n"]))
        except TimeoutError:
            return found

    async with (
        connect(f"ws://{live_server}/api/v1/ws", additional_headers=headers) as one,
        connect(f"ws://{live_server}/api/v1/ws", additional_headers=headers) as two,
    ):
        await asyncio.sleep(0.2)
        await see(gate, 1)
        assert await frames(one, 0.3) == []
        await one.send(json.dumps({"watch": [gate]}))
        await two.send(json.dumps({"watch": [gate, yard]}))
        await asyncio.sleep(0.3)
        await see(gate, 2)
        await see(yard, 3)
        # O que aconteceu antes de olhar não é repetido.
        assert await frames(one) == [(gate, 2)]
        assert await frames(two) == [(gate, 2), (yard, 3)]
        await one.send(json.dumps({"watch": []}))
        for strange in ("x", "[]", '{"watch": 3}', '{"watch": ["../x"]}', '{"watch": [null]}'):
            await one.send(strange)
        await asyncio.sleep(0.2)
        await see(gate, 4)
        assert await frames(one, 0.4) == []
        assert await frames(two, 0.4) == [(gate, 4)]
        # E o canal continua valendo para o resto.
        await app.state.bus.publish("system.metrics", {"n": 1})
        assert json.loads(await asyncio.wait_for(one.recv(), 5))["type"] == "system.metrics"


# ---------------------------------------------------------------- serviço


class FakeDetector:
    """Vê sempre uma pessoa parada no meio da imagem."""

    def __init__(self) -> None:
        from types import SimpleNamespace

        self.model = SimpleNamespace(card=SimpleNamespace(name="teste", title="Teste", license="livre"))
        self.runtime = SimpleNamespace(device="cpu", library="teste")

    def shape(self, aspect, longest):
        from backend.detection.yolo import analysis_shape

        return analysis_shape(aspect, longest)

    def detect(self, image, shape, wanted):
        return []


@pytest.fixture
async def vision(app, settings, monkeypatch):
    """Serviço de análise com a IA e o FFmpeg trocados: o resto é o de verdade."""
    from backend.detection import watch
    from backend.detection.worker import VisionWorker

    async def silent(self):
        self.received = 1
        await asyncio.sleep(3600)

    monkeypatch.setattr(watch.FrameSource, "run", silent)
    service = VisionWorker(settings)
    service._load_model = lambda model: (FakeDetector(), None)  # type: ignore[method-assign]
    service.models = {"teste": FakeDetector().model}
    service._loop = asyncio.get_running_loop()
    yield service
    await service.cleanup()
    await service.redis.aclose()
    await service.db.close()


async def states(app) -> dict[str, str]:
    return {key: value["state"] for key, value in (await board.read_all(app.state.redis)).items()}


async def test_service_follows_the_registry_and_the_connection(app, admin, vision):
    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")
    await cameras_board.write(app.state.redis, {gate: {"status": "online"}, yard: {"status": "offline"}})
    await admin.put(f"{API}/cameras/{yard}/options/detection", json={"fps": 2})
    await vision.follow()
    await asyncio.sleep(0.05)
    await vision.follow()
    found = await board.read_all(app.state.redis)
    assert found[str(gate)]["state"] == "starting"
    assert (found[str(yard)]["state"], found[str(yard)]["detail"]) == ("waiting", "A câmera está sem conexão.")
    engine = json.loads(await app.state.redis.get(ENGINE_KEY))
    assert (engine["model"], engine["device"], engine["problem"]) == ("teste", "cpu", None)

    # Trocar um ajuste recomeça só aquela câmera, e a numeração continua.
    before = vision.watches[gate], vision.watches[yard]
    vision.watches[gate].tracker._next = 12
    await admin.put(f"{API}/cameras/{gate}/options/detection", json={"fps": 9})
    vision._reload = True
    await vision.follow()
    assert vision.watches[yard] is before[1]
    assert vision.watches[gate] is not before[0]
    assert vision.watches[gate].tracker.next_number == 12

    await admin.put(f"{API}/cameras/{gate}/options/detection", json={"enabled": False})
    vision._reload = True
    await vision.follow()
    assert await states(app) == {str(gate): "off", str(yard): "waiting"}
    await admin.put(f"{API}/system/settings/detection", json={"enabled": False})
    vision._reload = True
    await vision.follow()
    assert vision.watches == {}
    assert await states(app) == {str(gate): "off", str(yard): "off"}


async def test_ignored_zones_change_without_restarting_the_analysis(app, admin, vision):
    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")
    await vision.follow()
    before = dict(vision.watches)
    street = {
        "name": "Rua",
        "kind": "ignore",
        "points": [[0, 0], [1, 0], [1, 0.4], [0, 0.4]],
        "objects": ["vehicle"],
    }
    night = [{"start": "22:00", "end": "06:00"}]
    zone = (await admin.post(f"{API}/cameras/{gate}/zones", json={**street, "schedules": night})).json()
    await admin.post(f"{API}/cameras/{yard}/zones", json={**street, "kind": "watch"})
    vision._reload = True
    await vision.follow()
    ignored = vision.watches[gate].ignored
    # 1h da manhã em São Paulo são 4h em UTC.
    at = datetime(2027, 1, 1, 4, tzinfo=UTC).timestamp()
    assert ignored.covers("truck", (0.5, 0.2), at)
    assert not ignored.covers("person", (0.5, 0.2), at)
    assert not ignored.covers("truck", (0.5, 0.2), at + 12 * 3600)
    assert not vision.watches[yard].ignored.areas
    await vision.follow()
    assert vision.watches[gate].ignored is ignored
    await admin.put(f"{API}/system/settings/general", json={"site_name": "Casa", "timezone": "Asia/Tokyo"})
    vision._reload = True
    await vision.follow()
    assert not vision.watches[gate].ignored.covers("truck", (0.5, 0.2), at)
    await admin.delete(f"{API}/zones/{zone['id']}")
    vision._reload = True
    await vision.follow()
    assert not vision.watches[gate].ignored.areas
    assert vision.watches == before


async def test_changes_in_the_engine_are_told_at_once(app, admin, vision):
    heard: list[dict] = []
    publish = vision.bus.publish

    async def listen(kind, data=None):
        if kind == "track.engine":
            heard.append(data)
        await publish(kind, data)

    vision.bus.publish = listen
    await vision.follow()
    await vision.follow()
    # A carga muda a toda hora: só o que interessa a quem olha vira aviso.
    assert [found["enabled"] for found in heard] == [True]
    saved = await admin.get(f"{API}/system/settings/detection")
    await admin.put(f"{API}/system/settings/detection", json={**saved.json(), "enabled": False})
    vision._reload = True
    await vision.follow()
    assert [found["enabled"] for found in heard] == [True, False]
    assert json.loads(await app.state.redis.get(ENGINE_KEY))["enabled"] is False


async def test_each_camera_has_only_one_engine(app, admin, vision, settings, tmp_path):
    from backend.detection.frigate import NOT_INSTALLED, Frigate, FrigateWatch

    gate, yard = await add_camera(admin), await add_camera(admin, "Quintal")
    await admin.put(f"{API}/cameras/{gate}/options/detection", json={"engine": "frigate"})
    await vision.follow()
    # Sem o Frigate instalado, a câmera fica sem análise e diz por quê.
    assert [*vision.watches] == [yard]
    found = (await board.read_all(app.state.redis))[str(gate)]
    assert (found["state"], found["detail"]) == ("error", NOT_INSTALLED)
    assert json.loads(await app.state.redis.get(ENGINE_KEY))["frigate"] is None

    (tmp_path / "base.yml").write_text("version: 0.18-0")
    places = {"frigate_dir": tmp_path, "frigate_base": tmp_path / "base.yml", "profiles": "simulacao, frigate"}
    vision.frigate = Frigate(settings.model_copy(update=places))
    assert vision.frigate.settings.frigate_installed
    vision._numbers[gate] = 7
    await vision.follow()
    assert isinstance(vision.watches[gate], FrigateWatch)
    assert vision.watches[gate].next_number == 7
    assert str(gate) in (written := (tmp_path / "config.yml").read_text()) and str(yard) not in written
    engine = json.loads(await app.state.redis.get(ENGINE_KEY))
    assert engine["frigate"] == {"online": False, "version": None}

    await admin.put(f"{API}/cameras/{gate}/options/detection", json={"engine": "native"})
    vision._reload = True
    await vision.follow()
    assert not isinstance(vision.watches[gate], FrigateWatch)
    assert str(gate) not in (tmp_path / "config.yml").read_text()


async def test_what_the_camera_learned_about_the_ground_is_kept(app, admin, vision, settings):
    from backend.detection.state import GROUND_KEY
    from tests.test_tracking import Camera as Lens
    from tests.test_tracking import taught

    camera_id = await add_camera(admin)
    await app.state.redis.hset(GROUND_KEY, str(uuid.uuid4()), "[]")  # câmera que não existe mais
    await vision.follow()
    ground = taught(Lens(3, 20), 5, 15)
    vision.watches[camera_id].visits.ground.__init__(ground.dump())  # type: ignore[misc]
    await vision.save_grounds()
    assert [*await app.state.redis.hgetall(GROUND_KEY)] == [str(camera_id)]
    vision.grounds = None
    vision._retire(vision.watches.pop(camera_id))
    await vision.follow()
    assert vision.watches[camera_id].visits.ground.plane.slope == pytest.approx(ground.plane.slope, rel=0.01)


async def test_old_scenes_are_forgotten(app, vision):
    """As mensagens trazem as cores da roupa de quem passou: não ficam guardadas além de duas horas."""
    now = round(time.time() * 1000)
    for age in (3 * 3600, 3600, 0):
        await app.state.redis.xadd(STREAM, {"c": "c", "d": "{}"}, id=f"{now - age * 1000}-0")
    await vision.forget_old_scenes()
    assert await app.state.redis.xlen(STREAM) == 2


async def test_service_tells_when_the_model_is_missing(app, admin, vision):
    camera_id = await add_camera(admin)
    vision.models = {}
    await vision.follow()
    found = (await board.read_all(app.state.redis))[str(camera_id)]
    assert (found["state"], found["detail"]) == ("error", "Nenhum modelo de IA está instalado.")


async def test_results_reach_the_stream_the_panel_and_the_history(app, admin, vision):
    camera_id = await add_camera(admin)
    row = passage(camera_id, ago(seconds=5), active=True)
    person = {"id": str(row.id), "n": 1, "kind": "person"}
    looks = {str(row.id): "ff00"}
    listening = app.state.bus.listen()
    heard: list[dict] = []

    async def listen():
        async for raw in listening:
            heard.append(json.loads(raw))

    tasks = [asyncio.create_task(listen()), asyncio.create_task(vision._publish())]
    await asyncio.sleep(0.1)
    view = (16 / 9, Plane())
    vision._deliver(Scene(camera_id, 1000.5, [person], [], [row], *view, looks))
    vision._deliver(Scene(camera_id, 1000.7, [person], [], [], *view))
    vision._deliver(Scene(camera_id, 1003, [], [str(row.id)], [replace(row, active=False)], *view))
    await asyncio.sleep(0.3)
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    stream = [fields for _, fields in await app.state.redis.xrange(STREAM)]
    # As cores da roupa vão à parte, para quem repassa as caixas ao navegador nem chegar a lê-las.
    assert [json.loads(fields.get("l", "null")) for fields in stream] == [looks, None, None]
    assert not any("ff00" in fields["d"] for fields in stream)
    entries = [json.loads(fields["d"]) for fields in stream]
    assert [(item["at"], len(item["tracks"]), item["ended"]) for item in entries] == [
        (1_000_500, 1, []), (1_000_700, 1, []), (1_003_000, 0, [str(row.id)]),
    ]  # fmt: skip
    # O aviso ao painel só sai quando a quantidade muda.
    counts = [item["data"]["counts"] for item in heard if item["type"] == "track.count"]
    assert counts == [{"person": 1}, {}]
    await vision.store.save()
    (item,) = (await admin.get(f"{API}/tracks")).json()["items"]
    assert (item["id"], item["active"]) == (str(row.id), False)
