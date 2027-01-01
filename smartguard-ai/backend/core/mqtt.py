"""Conexão com o MQTT. Refaz-se sozinha quando cai."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable

import aiomqtt

from backend.core.config import Settings

logger = logging.getLogger(__name__)

_RETRY_SECONDS = (1, 2, 5, 10, 30)


class MqttLink:
    def __init__(self, settings: Settings, identifier: str, *, will: aiomqtt.Will | None = None) -> None:
        """``will`` é a mensagem que o servidor MQTT envia se este programa sumir sem se despedir."""
        self.settings = settings
        self.identifier = identifier
        self.will = will
        self._client: aiomqtt.Client | None = None

    @property
    def connected(self) -> bool:
        return self._client is not None

    async def run(
        self,
        topics: Iterable[str],
        receive: Callable[[str, bytes], None],
        greet: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        """Fica conectado até ser cancelado. ``greet`` roda a cada conexão, depois das assinaturas."""
        topics, failures = list(topics), 0
        while True:
            try:
                async with self._open() as client:
                    for topic in topics:
                        await client.subscribe(topic, qos=1)
                    self._client, failures = client, 0
                    if greet is not None:
                        await greet()
                    async for message in client.messages:
                        self._hand_over(receive, message)
            except aiomqtt.MqttError as exc:
                if failures == 0:
                    logger.warning("Sem conexão com o MQTT em %s: %s", self.settings.mqtt_host, exc)
                failures += 1
            finally:
                self._client = None
            await asyncio.sleep(_RETRY_SECONDS[min(failures, len(_RETRY_SECONDS)) - 1])

    def _open(self) -> aiomqtt.Client:
        password = self.settings.mqtt_password
        return aiomqtt.Client(
            self.settings.mqtt_host,
            self.settings.mqtt_port,
            username=self.settings.mqtt_user if password else None,
            password=password.get_secret_value() if password else None,
            identifier=self.identifier,
            will=self.will,
            keepalive=30,
            timeout=10,
        )

    def _hand_over(self, receive: Callable[[str, bytes], None], message: aiomqtt.Message) -> None:
        payload = message.payload
        try:
            receive(message.topic.value, bytes(payload) if isinstance(payload, bytes | bytearray) else b"")
        except Exception:
            # Uma mensagem estranha não pode derrubar a conexão das outras.
            logger.exception("Mensagem do MQTT recusada, tópico %s", message.topic.value)

    async def publish(self, topic: str, payload: str | bytes, *, retain: bool = False, qos: int = 0) -> bool:
        """``False`` quando não há conexão. Nada fica guardado para depois."""
        client = self._client
        if client is None:
            return False
        try:
            await client.publish(topic, payload, retain=retain, qos=qos)
        except aiomqtt.MqttError as exc:
            logger.debug("Mensagem não publicada em %s: %s", topic, exc)
            return False
        return True
