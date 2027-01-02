"""Home Assistant de mentira, para os testes: fala o mesmo protocolo, com sensores inventados.

``python -m tests.fakes.home_assistant`` sobe a casa de ``tests/home-assistant/configuration.yaml`` sem precisar
baixar o Home Assistant. O de verdade é usado na conferência das fases 6 e 10, descrita em ``docs/ROADMAP.md``.
"""

import argparse
import asyncio
import json
import re
import ssl
import unicodedata
import uuid
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiomqtt
import uvicorn
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, PlainTextResponse

TOKEN = "token-de-teste"
VERSION = "2026.12.3"
# O formulário da ligação MQTT, copiado do Home Assistant 2026.12.4.
FORM = json.loads(
    (Path(__file__).parent.parent / "data/home-assistant-mqtt-2026.12.json").read_text(encoding="utf-8")
)
_FLOW = "/api/config/config_entries/flow"


def item(entity_id: str, state: str, name: str | None = None, **attributes) -> dict:
    return {
        "entity_id": entity_id, "state": state, "last_changed": datetime.now(UTC).isoformat(),
        "attributes": {"friendly_name": name or entity_id, **attributes},
    }  # fmt: skip


class FakeHome:
    def __init__(self) -> None:
        self.states: dict[str, dict] = {}
        self.token = TOKEN
        # A conta do token é administradora.
        self.admin = True
        # Com o Supervisor, a ligação MQTT começa por um menu.
        self.supervised = False
        # Quantas vezes alguém tentou entrar, e quem está ouvindo as mudanças.
        self.logins = 0
        self.listening: dict[WebSocket, int] = {}
        # Uma mudança que acontece entre o pedido dos avisos e a resposta com a lista.
        self.between: dict | None = None
        # As integrações instaladas, os formulários abertos e os itens criados por MQTT, pelo tópico de cada um.
        self.entries: list[dict[str, Any]] = []
        self.flows: dict[str, str] = {}
        self.created: dict[str, dict[str, Any]] = {}
        self.port = 0
        self.app = self._routes()
        self._server: uvicorn.Server | None = None
        self._tasks: list[asyncio.Task[None]] = []

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def put(self, *items: dict) -> None:
        for state in items:
            self.states[state["entity_id"]] = state

    async def start(self, *, tls: ssl.SSLContext | None = None, host: str = "127.0.0.1") -> None:
        config = uvicorn.Config(self.app, host=host, port=self.port, lifespan="off", log_config=None)
        config.load()
        config.ssl = tls
        self._server = uvicorn.Server(config)
        self._tasks = [asyncio.create_task(self._server.serve())]
        while not self._server.started:
            await asyncio.sleep(0.01)
        self.port = self._server.servers[0].sockets[0].getsockname()[1]

    def freeze(self) -> None:
        """Trava: as conexões continuam abertas, mas nada mais é lido nem respondido."""
        assert self._server is not None
        for connection in self._server.server_state.connections:
            connection.transport.pause_reading()

    async def stop(self) -> None:
        if self._server is not None:
            for connection in [*self._server.server_state.connections]:
                if not connection.transport.is_reading():
                    connection.transport.abort()
            self._server.should_exit = True
            await self._tasks.pop(0)
            self._server = None
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        self.listening.clear()

    async def change(self, state: dict | None, entity_id: str = "") -> None:
        """Um sensor mudou, ou deixou de existir."""
        entity_id = state["entity_id"] if state else entity_id
        old = self.states.pop(entity_id, None)
        if state:
            self.states[entity_id] = state
        data = {"entity_id": entity_id, "old_state": old, "new_state": state}
        event = {"event_type": "state_changed", "data": data}
        for client, number in [*self.listening.items()]:
            await client.send_json({"id": number, "type": "event", "event": event})

    # ------------------------------------------------------------ rotas

    def _routes(self) -> FastAPI:
        app = FastAPI()
        app.add_api_websocket_route("/api/websocket", self._talk)
        app.add_api_route(_FLOW, self._open_flow, methods=["POST"])
        app.add_api_route(f"{_FLOW}/{{flow}}", self._step, methods=["POST"])
        app.add_api_route(f"{_FLOW}/{{flow}}", self._drop_flow, methods=["DELETE"])
        return app

    async def _talk(self, client: WebSocket) -> None:
        await client.accept()
        with suppress(WebSocketDisconnect):
            await client.send_json({"type": "auth_required", "ha_version": VERSION})
            self.logins += 1
            if await client.receive_json() != {"type": "auth", "access_token": self.token}:
                await client.send_json({"type": "auth_invalid", "message": "Invalid access token"})
                await client.close()
                return
            await client.send_json({"type": "auth_ok", "ha_version": VERSION})
            while True:
                await self._answer(client, await client.receive_json())
        self.listening.pop(client, None)

    async def _answer(self, client: WebSocket, ask: dict) -> None:
        result: Any = None
        match ask["type"]:
            case "subscribe_events":
                self.listening[client] = ask["id"]
            case "get_states":
                result = [*self.states.values()]
                if self.between is not None:
                    await self.change(self.between)
            case "call_service":
                target = ask.get("target", {}).get("entity_id", "")
                await self.call(ask["service"], target, ask.get("service_data", {}))
            case "auth/current_user":
                result = {"id": "1", "name": "SmartGuard", "is_owner": False, "is_admin": self.admin}
            case "config_entries/get":
                result = [entry for entry in self.entries if entry["domain"] == ask.get("domain", entry["domain"])]
            case "config/entity_registry/list":
                result = [*self.created.values()]
        await client.send_json({"id": ask["id"], "type": "result", "success": True, "result": result})

    async def call(self, service: str, entity_id: str, data: dict) -> None:
        """Um comando para um equipamento. A casa de mentira só tem os da casa de testes."""

    # ------------------------------------------------------------ adicionar a integração MQTT

    def _refused(self, request: Request) -> PlainTextResponse | None:
        """Um token errado e um de conta comum recebem a mesma resposta."""
        allowed = self.admin and request.headers.get("authorization") == f"Bearer {self.token}"
        return None if allowed else PlainTextResponse("401: Unauthorized", status_code=401)

    async def _open_flow(self, request: Request) -> Any:
        if refused := self._refused(request):
            return refused
        assert await request.json() == {"handler": "mqtt"}
        if self.entries:
            return {"type": "abort", "flow_id": uuid.uuid4().hex, "reason": "single_instance_allowed"}
        flow = uuid.uuid4().hex
        self.flows[flow] = "user" if self.supervised else "broker"
        if self.supervised:
            return {"type": "menu", "flow_id": flow, "step_id": "user", "menu_options": ["addon", "broker"]}
        return self._form(flow)

    @staticmethod
    def _form(flow: str, **errors: str) -> dict[str, Any]:
        return {"type": "form", "flow_id": flow, "step_id": "broker", "data_schema": FORM, "errors": errors}

    async def _step(self, flow: str, request: Request) -> Any:
        if refused := self._refused(request):
            return refused
        if flow not in self.flows:
            return JSONResponse({"message": "Invalid flow specified"}, 404)
        answer = await request.json()
        if self.flows[flow] == "user":
            self.flows[flow] = answer["next_step_id"]
            return self._form(flow)
        if problems := _problems(FORM, answer):
            return JSONResponse({"errors": problems}, 400)
        joined = asyncio.Event()
        task = asyncio.create_task(self._discover(answer, joined))
        with suppress(TimeoutError):
            async with asyncio.timeout(5):
                while not joined.is_set() and not task.done():
                    await asyncio.sleep(0.01)
        if not joined.is_set():
            task.cancel()
            return self._form(flow, base="cannot_connect")
        self._tasks.append(task)
        del self.flows[flow]
        self.entries.append({"domain": "mqtt", "title": answer["broker"], "state": "loaded"})
        return {"type": "create_entry", "flow_id": flow, "title": answer["broker"]}

    async def _drop_flow(self, flow: str, request: Request) -> Any:
        return self._refused(request) or {"message": "Flow aborted" if self.flows.pop(flow, None) else "?"}

    async def _discover(self, server: dict[str, Any], joined: asyncio.Event) -> None:
        """Cria os itens que aparecem no servidor MQTT, como o de verdade."""
        with suppress(aiomqtt.MqttError):
            async with aiomqtt.Client(
                server["broker"], server["port"], username=server.get("username"), password=server.get("password")
            ) as client:
                await client.subscribe("homeassistant/#")
                joined.set()
                async for message in client.messages:
                    topic = message.topic.value
                    if not topic.endswith("/config"):
                        continue
                    if not message.payload:
                        self.created.pop(topic, None)
                        continue
                    about = json.loads(bytes(message.payload))  # type: ignore[arg-type]
                    device = about["device"]
                    self.created[topic] = {
                        "entity_id": f"{topic.split('/')[1]}.{_slug(device['name'] + ' ' + about['name'])}",
                        "unique_id": about["unique_id"], "platform": "mqtt", "device_id": _slug(device["name"]),
                    }  # fmt: skip


def _slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", plain).strip("_")


def _problems(schema: list[dict[str, Any]], answer: dict[str, Any]) -> dict[str, str]:
    """Os mesmos motivos do Home Assistant para recusar um formulário."""
    found = {name: "extra keys not allowed" for name in answer.keys() - {field["name"] for field in schema}}
    for field in schema:
        name = field["name"]
        if name not in answer:
            if field.get("required") and "default" not in field:
                found[name] = "required key not provided"
        elif field.get("type") == "expandable":
            found |= {f"{name}.{inner}": text for inner, text in _problems(field["schema"], answer[name]).items()}
    return found


class House(FakeHome):
    """A casa de testes: cada sensor segue um interruptor virtual, com os mesmos nomes do Home Assistant real."""

    def __init__(self) -> None:
        super().__init__()
        self.battery = True
        self.put(
            item("binary_sensor.fumaca_cozinha", "off", "Fumaça da cozinha", device_class="smoke"),
            item("binary_sensor.agua_lavanderia", "off", "Vazamento na lavanderia", device_class="moisture"),
            item("binary_sensor.gas_cozinha", "off", "Gás na cozinha", device_class="gas"),
            item("sensor.temperatura_forno", "28.0", "Temperatura do forno", device_class="temperature",
                 unit_of_measurement="°C"),
        )  # fmt: skip
        self.smoke = "off"

    async def call(self, service: str, entity_id: str, data: dict) -> None:
        name = entity_id.partition(".")[2]
        if name == "temperatura_forno":
            target, state = f"sensor.{name}", str(float(data["value"]))
        elif name == "pilha_cozinha":
            self.battery = service == "turn_off"
            target, state = "binary_sensor.fumaca_cozinha", self.smoke if self.battery else "unavailable"
        else:
            target, state = f"binary_sensor.{name}", service.removeprefix("turn_")
            if name == "fumaca_cozinha":
                self.smoke, state = state, state if self.battery else "unavailable"
        old = self.states[target]
        if old["state"] != state:
            await self.change(old | {"state": state, "last_changed": datetime.now(UTC).isoformat()})


async def _main(port: int, token: str) -> None:
    house = House()
    house.port, house.token = port, token
    await house.start(host="0.0.0.0")
    print(f"Casa de testes na porta {port}. Os sensores são inventados.", flush=True)
    await asyncio.Event().wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Home Assistant de mentira, com uma casa de testes.")
    parser.add_argument("--port", type=int, default=8123)
    parser.add_argument("--token", default=TOKEN)
    options = parser.parse_args()
    asyncio.run(_main(options.port, options.token))
