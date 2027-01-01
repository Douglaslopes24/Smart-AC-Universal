"""Cadastro de câmeras pela API e o serviço que as vigia."""

import asyncio
import json

import pytest
from sqlalchemy import func, select, update

from backend.cameras import media
from backend.cameras.go2rtc import CameraUnreachableError, StreamState
from backend.cameras.media import StreamInfo
from backend.cameras.state import board
from backend.cameras.supervisor import CameraSupervisor
from backend.core.clock import utcnow
from backend.database.models import AuditLog, Camera, CameraStatusEvent, Device

pytestmark = pytest.mark.integration
SECRET = "senha-da-camera-9"
URL = f"rtsp://admin:{SECRET}@192.168.1.50:554/cam/realmonitor?channel=1&subtype=0"


async def _add(admin, **extra):
    response = await admin.post("/api/v1/cameras", json={"name": "Portão", "main_url": URL, **extra})
    assert response.status_code == 201, response.text
    return response.json()


async def test_password_goes_in_and_never_comes_out(app, admin):
    camera = await _add(admin, sub_url="rtsp://192.168.1.50:554/cam/realmonitor?channel=1&subtype=1")
    source = (await admin.get(f"/api/v1/cameras/{camera['id']}/source")).json()
    assert source == {
        "main_url": "rtsp://192.168.1.50:554/cam/realmonitor?channel=1&subtype=0",
        "sub_url": "rtsp://192.168.1.50:554/cam/realmonitor?channel=1&subtype=1",
        "username": "admin",
        "has_password": True,
    }
    paths = ("/api/v1/cameras", f"/api/v1/cameras/{camera['id']}", "/api/v1/system/audit")
    everything = "".join([(await admin.get(path)).text for path in paths])
    assert SECRET not in everything
    async with app.state.db.session() as session:
        row = await session.scalar(select(Camera))
        assert SECRET not in f"{row.main_url_encrypted}{row.password_encrypted}"
        details = "".join(str(d) for d in await session.scalars(select(AuditLog.details)))
        assert SECRET not in details


async def test_editing_keeps_what_was_not_sent(app, admin):
    camera = await _add(admin)
    path = f"/api/v1/cameras/{camera['id']}"
    shown = (await admin.get(f"{path}/source")).json()["main_url"]
    # O formulário devolve o endereço como foi mostrado: a senha guardada precisa continuar valendo.
    assert (
        await admin.patch(path, json={"name": "Portão da rua", "main_url": shown, "username": "admin"})
    ).status_code == 200
    source = (await admin.get(f"{path}/source")).json()
    assert source["has_password"] and source["main_url"] == shown
    assert (await admin.patch(path, json={"password": ""})).status_code == 200
    assert not (await admin.get(f"{path}/source")).json()["has_password"]
    bad = await admin.patch(path, json={"main_url": "exec:id"})
    assert bad.status_code == 422 and "main_url" in bad.json()["error"]["fields"]
    empty = await admin.patch(path, json={"main_url": " "})
    assert empty.status_code == 422


async def test_masked_password_in_the_path(admin):
    url = "rtsp://192.168.1.60:554/user=admin&password=abc123&channel=1&stream=0.sdp?real_stream"
    camera = await _add(admin, main_url=url)
    path = f"/api/v1/cameras/{camera['id']}"
    shown = (await admin.get(f"{path}/source")).json()["main_url"]
    assert "abc123" not in shown and "•••" in shown
    assert (await admin.patch(path, json={"main_url": shown})).status_code == 200
    changed = await admin.patch(path, json={"main_url": shown.replace("channel=1", "channel=2")})
    assert changed.status_code == 422  # sem a senha não dá para montar o endereço novo


async def test_what_comes_from_the_simulator_is_labelled(admin):
    assert not (await _add(admin))["is_simulation"]
    assert (await _add(admin, main_url="rtsp://simulador:8554/teste"))["is_simulation"]
    # O gravador ONVIF simulado responde por outro endereço, mas se identifica pelo fabricante.
    assert (await _add(admin, manufacturer="Simulador"))["is_simulation"]


async def test_environments_organize_and_deleting_one_keeps_the_cameras(admin):
    front = (await admin.post("/api/v1/environments", json={"name": "Frente"})).json()
    assert (await admin.post("/api/v1/environments", json={"name": " frente "})).status_code == 422
    camera = await _add(admin, environment_id=front["id"])
    assert (await admin.get("/api/v1/environments")).json()[0]["cameras"] == 1
    assert (await admin.patch(f"/api/v1/environments/{front['id']}", json={"name": "Entrada"})).json()[
        "name"
    ] == "Entrada"
    assert (await admin.delete(f"/api/v1/environments/{front['id']}")).status_code == 204
    assert (await admin.get(f"/api/v1/cameras/{camera['id']}")).json()["environment_id"] is None


async def test_recorder_creates_and_updates_all_channels_at_once(app, admin):
    body = {
        "name": "Gravador da loja", "brand": "intelbras", "host": "192.168.1.108", "username": "admin",
        "password": SECRET, "channels": 8, "cameras": [{"channel": c, "name": f"Canal {c}"} for c in (3, 1, 2)],
    }  # fmt: skip
    created = await admin.post("/api/v1/devices", json=body)
    assert created.status_code == 201, created.text
    device = created.json()
    assert device["cameras"] == 3 and SECRET not in created.text
    cameras = (await admin.get("/api/v1/cameras")).json()
    assert [c["name"] for c in cameras] == ["Canal 1", "Canal 2", "Canal 3"]
    source = (await admin.get(f"/api/v1/cameras/{cameras[2]['id']}/source")).json()
    assert source["main_url"] is None  # o endereço vem do gravador
    refused = await admin.patch(f"/api/v1/cameras/{cameras[0]['id']}", json={"main_url": "rtsp://192.168.1.9/x"})
    assert refused.status_code == 422

    from backend.cameras.sources import camera_sources

    async with app.state.db.session() as session:
        before = camera_sources(await session.scalar(select(Camera).where(Camera.channel == 3)))
    assert before["sub"].url == (f"rtsp://admin:{SECRET}@192.168.1.108:554/cam/realmonitor?channel=3&subtype=1")
    assert (await admin.patch(f"/api/v1/devices/{device['id']}", json={"host": "192.168.1.200"})).status_code == 200
    async with app.state.db.session() as session:
        after = camera_sources(await session.scalar(select(Camera).where(Camera.channel == 3)))
    assert "192.168.1.200" in after["main"].url and after["main"].name != before["main"].name
    assert (await admin.delete(f"/api/v1/devices/{device['id']}")).status_code == 204
    async with app.state.db.session() as session:
        assert await session.scalar(select(func.count()).select_from(Camera)) == 0
        assert await session.scalar(select(func.count()).select_from(Device)) == 0


async def test_order_is_saved(admin):
    ids = [(await _add(admin, name=name))["id"] for name in ("A", "B", "C")]
    assert (await admin.put("/api/v1/cameras/order", json={"ids": ids[::-1]})).status_code == 204
    assert [c["name"] for c in (await admin.get("/api/v1/cameras")).json()] == ["C", "B", "A"]


async def _viewer(admin, new_browser):
    created = await admin.post(
        "/api/v1/users",
        json={"username": "visita", "full_name": "Visita", "role": "viewer", "password": "janela-verde-31"},
    )
    assert created.status_code == 201, created.text
    browser = new_browser("192.168.0.11")
    await browser.login("visita", "janela-verde-31")
    changed = await browser.post(
        "/api/v1/auth/password", json={"current_password": "janela-verde-31", "new_password": "outra-janela-52"}
    )
    assert changed.status_code in (200, 204), changed.text
    await browser.login("visita", "outra-janela-52")
    return browser


async def test_viewer_sees_but_does_not_touch(admin, new_browser):
    camera = await _add(admin)
    viewer = await _viewer(admin, new_browser)
    path = f"/api/v1/cameras/{camera['id']}"
    assert (await viewer.get("/api/v1/cameras")).status_code == 200
    for method, url, body in (
        ("GET", f"{path}/source", None),
        ("PATCH", path, {"name": "x"}),
        ("DELETE", path, None),
        ("POST", "/api/v1/cameras", {"name": "x", "main_url": URL}),
        ("POST", "/api/v1/cameras/test", {"main_url": URL}),
        ("POST", "/api/v1/devices/scan", {}),
        ("GET", "/api/v1/devices", None),
        ("POST", "/api/v1/environments", {"name": "x"}),
    ):
        assert (await viewer.request(method, url, json=body)).status_code == 403, url


async def test_live_video_needs_session_permission_and_same_origin(app, admin, new_browser):
    camera = await _add(admin)
    path = f"/api/v1/live/authorize/{camera['id']}/main"
    allowed = await admin.get(path, headers={"origin": "http://painel.local"})
    assert allowed.status_code == 204
    assert allowed.headers["x-stream"].startswith(f"{camera['id']}_main_")
    assert SECRET not in str(allowed.headers)
    # Sem stream secundário, o principal atende.
    assert (await admin.get(path.replace("/main", "/sub"))).headers["x-stream"] == allowed.headers["x-stream"]
    assert (await new_browser().get(path)).status_code == 401
    assert (await admin.get(path, headers={"origin": "https://outro.exemplo"})).status_code == 403
    await admin.patch(f"/api/v1/cameras/{camera['id']}", json={"enabled": False})
    assert (await admin.get(path)).status_code == 403


async def test_discovery_service_down_is_explained(admin):
    answer = await admin.post("/api/v1/devices/scan", json={})
    assert answer.status_code == 503
    assert answer.json()["error"]["message"] == "O serviço de busca na rede não está respondendo."


# ---------------------------------------------------------------- serviço "cameras"


class FakeHub:
    """Central de vídeo de mentira, com respostas controladas pelo teste."""

    def __init__(self) -> None:
        self.state: dict[str, StreamState] = {}
        self.urls: dict[str, str] = {}
        self.error: CameraUnreachableError | None = None
        self.probes: list[str] = []

    async def streams(self):
        return dict(self.state)

    async def put(self, name, url):
        self.urls[name], self.state[name] = url, StreamState(connected=False)

    async def delete(self, name):
        self.urls.pop(name, None), self.state.pop(name, None)

    async def probe(self, name, seconds=15):
        self.probes.append(name)
        if self.error:
            raise self.error
        return StreamState(True, video={"codec_name": "h264"})

    async def close(self):
        pass


@pytest.fixture
async def supervisor(settings, app, monkeypatch):
    async def measured(base, name, seconds=4):
        return StreamInfo("h264", 1280, 720, 12.0, 900)

    monkeypatch.setattr(media, "measure", measured)
    worker = CameraSupervisor(settings)
    await worker.hub.close()
    worker.hub = FakeHub()
    await worker._recall()
    yield worker
    await worker.cleanup()
    await worker.redis.aclose()
    await worker.db.close()


async def _settle(worker) -> None:
    await worker.tick()
    while worker._jobs:
        await asyncio.gather(*worker._jobs)


async def test_supervisor_follows_the_registry(app, admin, supervisor):
    camera = await _add(admin)
    supervisor.hub.state["outro-sistema"] = StreamState(connected=False)
    await _settle(supervisor)
    (name,) = supervisor.hub.urls
    assert supervisor.hub.urls[name] == URL
    await _settle(supervisor)  # a medição acontece depois de a câmera entrar no ar
    body = (await admin.get(f"/api/v1/cameras/{camera['id']}")).json()
    assert body["status"]["status"] == "online"
    assert body["streams"]["main"] == {
        "codec": "h264", "width": 1280, "height": 720, "fps": 12.0, "kbps": 900, "audio": None,
        "reorder": 0,
    }  # fmt: skip

    await admin.patch(f"/api/v1/cameras/{camera['id']}", json={"password": "nova-senha"})
    supervisor.reload.set()
    await _settle(supervisor)
    (renamed,) = supervisor.hub.urls
    assert renamed != name and "nova-senha" in supervisor.hub.urls[renamed]
    assert "outro-sistema" in supervisor.hub.state  # só mexe no que é dele

    await admin.delete(f"/api/v1/cameras/{camera['id']}")
    supervisor.reload.set()
    await _settle(supervisor)
    assert supervisor.hub.urls == {}
    assert await board.read_all(app.state.redis) == {}


async def test_drop_and_return_are_recorded_and_announced(app, admin, supervisor):
    camera = await _add(admin)
    await _settle(supervisor)
    item = next(iter(supervisor.watched.values()))
    received: list[dict] = []

    async def listen():
        async for raw in supervisor.bus.listen():
            message = json.loads(raw)
            if message["type"] == "camera.status":
                received.append(message["data"])

    listening = asyncio.create_task(listen())
    await asyncio.sleep(0.1)
    supervisor.hub.error = CameraUnreachableError("route", "Nenhum equipamento neste endereço.")
    for _ in range(2):
        item.next_probe = 0
        await _settle(supervisor)
    body = (await admin.get(f"/api/v1/cameras/{camera['id']}")).json()["status"]
    assert (body["status"], body["reason"]) == ("offline", "Nenhum equipamento neste endereço.")
    supervisor.hub.error, item.next_probe = None, 0
    await _settle(supervisor)
    events = (await admin.get(f"/api/v1/cameras/{camera['id']}/events")).json()["items"]
    assert [e["status"] for e in events] == ["online", "offline", "online"]
    await asyncio.sleep(0.1)
    listening.cancel()
    assert [m["status"] for m in received] == ["offline", "online"]


async def test_an_older_state_never_covers_a_newer_one(admin, supervisor, monkeypatch):
    camera = await _add(admin)
    await _settle(supervisor)
    item = next(iter(supervisor.watched.values()))
    write = board.write

    async def slow_when_online(redis, items):
        if items[item.id]["status"] == "online":
            await asyncio.sleep(0.05)
        await write(redis, items)

    monkeypatch.setattr(board, "write", slow_when_online)
    supervisor.hub.error = CameraUnreachableError("route", "Nenhum equipamento neste endereço.")
    for _ in range(2):
        item.next_probe = 0
        await _settle(supervisor)
    assert (await admin.get(f"/api/v1/cameras/{camera['id']}")).json()["status"]["status"] == "offline"


async def test_restart_of_the_service_is_not_a_drop(app, admin, supervisor, settings):
    camera = await _add(admin)
    await _settle(supervisor)
    since = (await admin.get(f"/api/v1/cameras/{camera['id']}")).json()["status"]["since"]
    other = CameraSupervisor(settings)
    await other.hub.close()
    other.hub = supervisor.hub
    try:
        await other._recall()
        await _settle(other)
    finally:
        await other.cleanup()
        await other.redis.aclose()
        await other.db.close()
    body = (await admin.get(f"/api/v1/cameras/{camera['id']}")).json()["status"]
    assert body["since"] == since
    async with app.state.db.session() as session:
        assert await session.scalar(select(func.count()).select_from(CameraStatusEvent)) == 1


async def test_status_without_news_becomes_unknown(app, admin, supervisor, monkeypatch):
    camera = await _add(admin)
    await _settle(supervisor)
    monkeypatch.setattr("backend.core.board.FRESH_SECONDS", -1)
    assert (await admin.get(f"/api/v1/cameras/{camera['id']}")).json()["status"]["status"] == "unknown"


async def test_unreadable_password_does_not_stop_the_other_cameras(app, admin, supervisor):
    broken = await _add(admin, name="Quebrada")
    fine = await _add(admin, name="Boa")
    async with app.state.db.session() as session:
        await session.execute(
            update(Camera)
            .where(Camera.name == "Quebrada")
            .values(main_url_encrypted="v1:lixo", measured_at=utcnow())
        )
    await _settle(supervisor)
    statuses = {c["id"]: c["status"] for c in (await admin.get("/api/v1/cameras")).json()}
    assert statuses[fine["id"]]["status"] == "online"
    assert statuses[broken["id"]]["code"] == "secret"
