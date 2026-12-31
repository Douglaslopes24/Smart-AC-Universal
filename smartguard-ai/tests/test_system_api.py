import asyncio
import json
import logging

import pytest
from sqlalchemy import select

from backend.api.websocket import Client, Hub
from backend.database.models import SystemLog
from backend.workers.monitor import MonitorWorker

pytestmark = pytest.mark.integration


async def test_health_reports_dependencies(app, new_browser):
    browser = new_browser()
    assert (await browser.get("/api/health/live")).json() == {"status": "ok"}
    ready = await browser.get("/api/health/ready")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ok", "database": True, "redis": True}


async def test_unknown_route_answers_in_portuguese(new_browser):
    response = await new_browser().get("/api/v1/nada")
    assert response.status_code == 404
    assert response.json()["error"]["message"] == "Endereço não encontrado."


@pytest.fixture
async def monitor(settings, clean):
    worker = MonitorWorker(settings)
    yield worker
    await worker.cleanup()
    await worker.redis.aclose()
    await worker.db.close()


async def test_overview_shows_real_measurements(app, admin, monitor):
    empty = (await admin.get("/api/v1/system/overview")).json()
    assert empty["metrics"] is None  # sem medição, o painel mostra ausência e não um número inventado
    await monitor.publish_metrics()
    await monitor.check_services()
    body = (await admin.get("/api/v1/system/overview")).json()
    metrics = body["metrics"]
    assert metrics["memory"]["total"] > 0
    assert metrics["cpu"]["cores"] >= 1
    assert 0 <= metrics["disk"]["percent"] <= 100
    status = {s["name"]: s["status"] for s in body["services"]}
    assert status["postgres"] == status["redis"] == "online"
    assert status["go2rtc"] == "offline"  # não existe neste teste, e o painel precisa dizer isso
    history = (await admin.get("/api/v1/system/metrics/history")).json()
    assert len(history) == 1 and set(history[0]) == {"ts", "cpu", "memory", "disk", "gpu"}


async def test_warnings_from_any_process_reach_the_database(app, admin, monitor):
    from backend.system.heartbeat import Heartbeat

    beat = Heartbeat("recorder", app.state.redis, watchdog=False)
    running = asyncio.create_task(beat.run())
    await asyncio.sleep(0.1)
    logging.getLogger("teste").error("Falha ao abrir rtsp://admin:segredo@10.0.0.9/1", extra={"camera": "portão"})
    await beat._flush_logs()
    running.cancel()
    await asyncio.gather(running, return_exceptions=True)
    saver = asyncio.create_task(monitor.persist_logs())
    try:
        for _ in range(50):
            page = (await admin.get("/api/v1/system/logs", params={"service": "recorder"})).json()
            if page["items"]:
                break
            await asyncio.sleep(0.1)
    finally:
        saver.cancel()
        await asyncio.gather(saver, return_exceptions=True)
    entry = page["items"][0]
    assert entry["level"] == "ERROR"
    assert "segredo" not in json.dumps(entry)
    assert entry["context"]["camera"] == "portão"
    async with app.state.db.session() as session:
        assert await session.scalar(select(SystemLog.id)) is not None


async def test_settings_are_validated_and_persisted(admin):
    bad = await admin.put("/api/v1/system/settings/general", json={"site_name": "", "timezone": "Marte/Base"})
    assert bad.status_code == 422
    assert set(bad.json()["error"]["fields"]) == {"site_name", "timezone"}
    unknown = await admin.put("/api/v1/system/settings/general", json={"site_name": "A", "extra": 1})
    assert unknown.json()["error"]["fields"] == {"extra": "Campo desconhecido."}
    broken = await admin.put(
        "/api/v1/system/settings/general", content="{", headers={"content-type": "application/json"}
    )
    assert broken.status_code == 422
    assert broken.json()["error"]["message"] == "O conteúdo enviado não é um JSON válido."
    good = await admin.put(
        "/api/v1/system/settings/general", json={"site_name": "Sítio", "timezone": "America/Bahia"}
    )
    assert good.status_code == 200
    assert (await admin.get("/api/v1/auth/me")).json()["site_name"] == "Sítio"


async def test_realtime_respects_permissions_and_slow_clients(app, admin):
    class Fake:
        def __init__(self, allowed):
            self.allowed = allowed

        def can(self, permission):
            return permission.value in self.allowed

    hub: Hub = app.state.hub
    viewer, outsider = Client(Fake({"system.view"})), Client(Fake(set()))
    hub.clients.update({viewer, outsider})
    try:
        await app.state.bus.publish("system.metrics", {"cpu": 1})
        message = json.loads(await asyncio.wait_for(viewer.queue.get(), 5))
        assert message["type"] == "system.metrics" and message["data"] == {"cpu": 1}
        await app.state.bus.publish("tipo.desconhecido", {"x": 1})
        for _ in range(250):
            hub.dispatch('{"type":"system.metrics","data":{}}')
        assert viewer.queue.qsize() < 200
        first = json.loads(viewer.queue.get_nowait())
        assert first["type"] == "resync"
        assert outsider.queue.empty()
    finally:
        hub.clients.clear()
