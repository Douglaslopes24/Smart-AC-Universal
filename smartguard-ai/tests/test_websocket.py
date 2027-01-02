import asyncio
import json

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

pytestmark = pytest.mark.integration


def _url(server: str) -> str:
    return f"ws://{server}/api/v1/ws"


async def _close_code(server: str, **headers) -> int:
    async with connect(_url(server), additional_headers=headers) as ws:
        with pytest.raises(ConnectionClosed) as closed:
            await asyncio.wait_for(ws.recv(), 5)
        return closed.value.rcvd.code


async def test_channel_requires_login_and_same_origin(live_server, admin):
    cookie = f"sg_session={admin.cookies['sg_session']}"
    assert await _close_code(live_server) == 4401
    assert await _close_code(live_server, Cookie="sg_session=falso") == 4401
    assert await _close_code(live_server, Cookie=cookie, Origin="https://site-malicioso.example") == 4403


async def test_channel_delivers_events_and_survives_redis_drop(app, live_server, admin):
    cookie = f"sg_session={admin.cookies['sg_session']}"
    async with connect(
        _url(live_server), additional_headers={"Cookie": cookie, "Origin": f"http://{live_server}"}
    ) as ws:
        await asyncio.sleep(0.2)
        await app.state.bus.publish("system.metrics", {"n": 1})
        assert json.loads(await asyncio.wait_for(ws.recv(), 5))["data"] == {"n": 1}

        # Derruba as conexões do Redis, como em um reinício do serviço.
        await app.state.redis.client_kill_filter(_type="pubsub")
        for attempt in range(40):
            await app.state.bus.publish("system.metrics", {"n": 2, "attempt": attempt})
            try:
                message = json.loads(await asyncio.wait_for(ws.recv(), 0.25))
            except TimeoutError:
                continue
            assert message["data"]["n"] == 2
            break
        else:
            pytest.fail("O canal não voltou depois da queda do Redis")


async def test_logout_closes_the_channel(app, live_server, admin, monkeypatch):
    monkeypatch.setattr("backend.api.websocket._RECHECK_SECONDS", 0.2)
    cookie = f"sg_session={admin.cookies['sg_session']}"
    async with connect(_url(live_server), additional_headers={"Cookie": cookie}) as ws:
        await admin.post("/api/v1/auth/logout")
        with pytest.raises(ConnectionClosed) as closed:
            while True:
                await asyncio.wait_for(ws.recv(), 5)
        assert closed.value.rcvd.code == 4401
