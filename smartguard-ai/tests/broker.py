"""Um servidor MQTT de verdade para os testes, e alguém escutando do outro lado, como o Home Assistant."""

import asyncio
import json
import subprocess
from contextlib import suppress
from pathlib import Path
from typing import Any, Self

import aiomqtt
from paho.mqtt.subscribeoptions import SubscribeOptions

ROOT = Path(__file__).resolve().parent.parent
IMAGE = "eclipse-mosquitto:2"
USERS = {"smartguard": "senha-do-sistema", "homeassistant": "senha-da-casa"}
# Além da configuração que vai para a casa das pessoas, uma porta com certificado próprio.
_SECURE = "\nlistener 8883\ncertfile /config/server.crt\nkeyfile /config/server.key\n"


class Broker:
    def __init__(self, name: str, folder: Path, port: int, secure_port: int) -> None:
        self.name = name
        self.folder = folder
        self.port = port
        self.secure_port = secure_port

    def _docker(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["docker", *args], check=check, capture_output=True, text=True)

    def create(self) -> None:
        ours = (ROOT / "config/mosquitto/mosquitto.conf").read_text(encoding="utf-8")
        (self.folder / "mosquitto.conf").write_text(ours + _SECURE, encoding="utf-8")
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
             "-days", "2", "-subj", "/CN=broker", "-keyout", str(self.folder / "server.key"),
             "-out", str(self.folder / "server.crt")],
            check=True, capture_output=True,
        )  # fmt: skip
        self.folder.chmod(0o755)
        for file in self.folder.iterdir():
            file.chmod(0o644)
        users = "; ".join(
            f"mosquitto_passwd -b {'-c ' if number == 0 else ''}/tmp/passwd {user} {password}"
            for number, (user, password) in enumerate(USERS.items())
        )
        self._docker(
            "run", "-d", "--name", self.name, "--user", "mosquitto", "-v", f"{self.folder}:/config:ro",
            "-p", f"127.0.0.1:{self.port}:1883", "-p", f"127.0.0.1:{self.secure_port}:8883", IMAGE,
            "sh", "-c", f"umask 077; {users}; exec mosquitto -c /config/mosquitto.conf",
        )  # fmt: skip

    def ready(self) -> bool:
        ask = ["-u", "smartguard", "-P", USERS["smartguard"], "-t", "$SYS/broker/version", "-C", "1", "-W", "2"]
        return self._docker("exec", self.name, "mosquitto_sub", *ask, check=False).returncode == 0

    def stop(self) -> None:
        self._docker("stop", "-t", "2", self.name)

    def start(self) -> None:
        self._docker("start", self.name)

    def remove(self) -> None:
        self._docker("rm", "-f", self.name, check=False)

    @property
    def inner_address(self) -> str:
        """O endereço dele na rede do Docker: um que não é o deste computador."""
        look = "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}"
        return self._docker("inspect", "-f", look, self.name).stdout.strip()

    def client(self, user: str = "homeassistant", **options: Any) -> aiomqtt.Client:
        return aiomqtt.Client(
            "127.0.0.1",
            self.port,
            username=user,
            password=USERS[user],
            protocol=aiomqtt.ProtocolVersion.V5,
            **options,
        )

    async def wipe(self) -> None:
        """Apaga tudo o que está guardado."""
        async with Ear(self) as ear:
            await ear.quiet()
            for topic in [*ear.kept]:
                await ear.say(topic, "")


class Ear:
    """Escuta tudo. ``kept`` é o que está guardado no servidor agora, e ``heard`` é cada mensagem, na ordem."""

    def __init__(self, broker: Broker) -> None:
        self.broker = broker
        self.kept: dict[str, bytes] = {}
        self.heard: list[tuple[str, bytes]] = []

    async def __aenter__(self) -> Self:
        self._client = await self.broker.client().__aenter__()
        # Com esta opção, a mensagem chega dizendo se foi publicada para ficar guardada.
        await self._client.subscribe("#", options=SubscribeOptions(qos=1, retainAsPublished=True))
        self._job = asyncio.create_task(self._listen())
        return self

    async def __aexit__(self, *_: object) -> None:
        self._job.cancel()
        await asyncio.gather(self._job, return_exceptions=True)
        with suppress(aiomqtt.MqttError):
            await self._client.__aexit__(None, None, None)

    async def _listen(self) -> None:
        async for message in self._client.messages:
            topic, payload = message.topic.value, bytes(message.payload or b"")  # type: ignore[arg-type]
            self.heard.append((topic, payload))
            if message.retain:
                if payload:
                    self.kept[topic] = payload
                else:
                    self.kept.pop(topic, None)

    async def say(self, topic: str, payload: str | bytes) -> None:
        """Publica como outro programa da casa. Vazio, apaga."""
        await self._client.publish(topic, payload, retain=True, qos=1)

    async def quiet(self, seconds: float = 0.2) -> None:
        """Espera parar de chegar coisa."""
        count = -1
        while count != len(self.heard):
            count = len(self.heard)
            await asyncio.sleep(seconds)

    def text(self, topic: str) -> str | None:
        found = self.kept.get(topic)
        return found.decode() if found is not None else None

    def about(self, topic: str) -> dict[str, Any]:
        return json.loads(self.kept[f"{topic}/details"])

    def order(self, *topics: str) -> list[str]:
        """Em que ordem chegaram, contando só estes tópicos."""
        return [topic for topic, _ in self.heard if topic in topics]
