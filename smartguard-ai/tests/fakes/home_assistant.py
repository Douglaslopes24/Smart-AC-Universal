"""Home Assistant de mentira, para os testes: fala o mesmo protocolo, com sensores inventados.

``python -m tests.fakes.home_assistant`` sobe a casa de ``tests/home-assistant/configuration.yaml`` sem precisar
baixar o Home Assistant. O de verdade é usado na conferência da fase 6, descrita em ``docs/ROADMAP.md``.
"""

import argparse
import asyncio
import json
import ssl
from contextlib import suppress
from datetime import UTC, datetime

from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.exceptions import ConnectionClosed

TOKEN = "token-de-teste"


def item(entity_id: str, state: str, name: str | None = None, **attributes) -> dict:
    return {
        "entity_id": entity_id, "state": state, "last_changed": datetime.now(UTC).isoformat(),
        "attributes": {"friendly_name": name or entity_id, **attributes},
    }  # fmt: skip


class FakeHome:
    def __init__(self) -> None:
        self.states: dict[str, dict] = {}
        self.token = TOKEN
        # Quantas vezes alguém tentou entrar, e quem está ouvindo as mudanças.
        self.logins = 0
        self.listening: dict[ServerConnection, int] = {}
        self.frozen: list[ServerConnection] = []
        # Uma mudança que acontece entre o pedido dos avisos e a resposta com a lista.
        self.between: dict | None = None
        self.port = 0
        self._server: Server | None = None

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def put(self, *items: dict) -> None:
        for state in items:
            self.states[state["entity_id"]] = state

    async def start(self, *, tls: ssl.SSLContext | None = None, host: str = "127.0.0.1") -> None:
        self._server = await serve(self._talk, host, self.port, ssl=tls)
        self.port = self._server.sockets[0].getsockname()[1]

    def freeze(self) -> None:
        """Trava: as conexões continuam abertas, mas nada mais é lido nem respondido."""
        for client in self.listening:
            client.transport.pause_reading()
            self.frozen.append(client)

    async def stop(self) -> None:
        for client in self.frozen:
            client.transport.abort()
        self.frozen.clear()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        self.listening.clear()

    async def change(self, state: dict | None, entity_id: str = "") -> None:
        """Um sensor mudou, ou deixou de existir."""
        entity_id = state["entity_id"] if state else entity_id
        old = self.states.pop(entity_id, None)
        if state:
            self.states[entity_id] = state
        for client, number in [*self.listening.items()]:
            await client.send(self._event(number, entity_id, old, state))

    @staticmethod
    def _event(number: int, entity_id: str, old: dict | None, new: dict | None) -> str:
        data = {"entity_id": entity_id, "old_state": old, "new_state": new}
        return json.dumps({"id": number, "type": "event", "event": {"event_type": "state_changed", "data": data}})

    async def _talk(self, client: ServerConnection) -> None:
        with suppress(ConnectionClosed):
            await client.send(json.dumps({"type": "auth_required", "ha_version": "2026.12.3"}))
            self.logins += 1
            if json.loads(await client.recv()) != {"type": "auth", "access_token": self.token}:
                await client.send(json.dumps({"type": "auth_invalid", "message": "Invalid access token"}))
                return
            await client.send(json.dumps({"type": "auth_ok", "ha_version": "2026.12.3"}))
            async for raw in client:
                await self._answer(client, json.loads(raw))
        self.listening.pop(client, None)

    async def _answer(self, client: ServerConnection, ask: dict) -> None:
        result = None
        if ask["type"] == "subscribe_events":
            self.listening[client] = ask["id"]
        elif ask["type"] == "get_states":
            result = [*self.states.values()]
            if self.between is not None:
                await self.change(self.between)
        elif ask["type"] == "call_service":
            await self.call(ask["service"], ask.get("target", {}).get("entity_id", ""), ask.get("service_data", {}))
        await client.send(json.dumps({"id": ask["id"], "type": "result", "success": True, "result": result}))

    async def call(self, service: str, entity_id: str, data: dict) -> None:
        """Um comando para um equipamento. A casa de mentira só tem os da casa de testes."""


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
