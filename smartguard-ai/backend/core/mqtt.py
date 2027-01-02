"""Conexão com um servidor MQTT. Refaz-se sozinha quando cai."""

import asyncio
import logging
import socket
import ssl
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field

import aiomqtt

from backend.core.config import Settings

logger = logging.getLogger(__name__)

_RETRY_SECONDS = (1, 2, 5, 10, 30)
# Usuário ou senha errados, ou sem permissão para entrar.
_REFUSED = (4, 5, 134, 135)


@dataclass(frozen=True, slots=True)
class MqttServer:
    """Um servidor MQTT e como entrar nele."""

    host: str
    port: int = 1883
    user: str | None = None
    password: str | None = field(default=None, repr=False)
    tls: bool = False
    # Desligado, aceita um certificado que a própria pessoa criou.
    verify_tls: bool = True

    @classmethod
    def own(cls, settings: Settings) -> "MqttServer":
        """O que vem com este sistema."""
        password = settings.mqtt_password.get_secret_value() if settings.mqtt_password else None
        return cls(settings.mqtt_host, settings.mqtt_port, settings.mqtt_user if password else None, password)

    def context(self) -> ssl.SSLContext | None:
        if not self.tls:
            return None
        context = ssl.create_default_context()
        if not self.verify_tls:
            context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        return context


class MqttLink:
    def __init__(
        self,
        server: MqttServer,
        identifier: str,
        *,
        will: aiomqtt.Will | None = None,
        tell: Callable[[str | None], Awaitable[None]] | None = None,
    ) -> None:
        """``will`` é a mensagem que o servidor MQTT envia se este programa sumir sem se despedir.

        ``tell`` recebe o motivo de cada falha, e nada quando a conexão volta.
        """
        self.server = server
        self.identifier = identifier
        self.will = will
        self.tell = tell
        self._client: aiomqtt.Client | None = None

    @property
    def connected(self) -> bool:
        return self._client is not None

    async def run(
        self,
        topics: Iterable[str],
        receive: Callable[[str, bytes, bool], None],
        greet: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        """Fica conectado até ser cancelado. ``greet`` roda a cada conexão, depois das assinaturas.

        ``receive`` recebe o tópico, o conteúdo e se a mensagem já estava guardada no servidor MQTT.
        """
        topics, failures = list(topics), 0
        context = await asyncio.to_thread(self.server.context)
        while True:
            try:
                async with self._open(context) as client:
                    for topic in topics:
                        await client.subscribe(topic, qos=1)
                    self._client, failures = client, 0
                    if self.tell is not None:
                        await self.tell(None)
                    if greet is not None:
                        await greet()
                    async for message in client.messages:
                        self._hand_over(receive, message)
            except aiomqtt.MqttError as exc:
                self._client = None
                if failures == 0:
                    logger.warning("Sem conexão com o MQTT em %s: %s", self.server.host, exc)
                failures += 1
                if self.tell is not None:
                    await self.tell(explain(exc))
            finally:
                self._client = None
            await asyncio.sleep(_RETRY_SECONDS[min(failures, len(_RETRY_SECONDS)) - 1])

    def _open(self, context: ssl.SSLContext | None) -> aiomqtt.Client:
        return aiomqtt.Client(
            self.server.host,
            self.server.port,
            username=self.server.user,
            password=self.server.password,
            identifier=self.identifier,
            will=self.will,
            keepalive=30,
            timeout=10,
            tls_context=context,
        )

    def _hand_over(self, receive: Callable[[str, bytes, bool], None], message: aiomqtt.Message) -> None:
        payload = message.payload
        try:
            content = bytes(payload) if isinstance(payload, bytes | bytearray) else b""
            receive(message.topic.value, content, message.retain)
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


def explain(error: aiomqtt.MqttError) -> str:
    """O motivo de uma falha, sem termos técnicos."""
    code = getattr(error, "rc", None)
    if getattr(code, "value", code) in _REFUSED:
        return "O servidor MQTT recusou o usuário ou a senha."
    # A biblioteca troca o erro original pelo texto dele.
    match error.__context__:
        case ssl.SSLCertVerificationError():
            return (
                "O certificado deste servidor MQTT não é reconhecido. Se foi você quem o criou, "
                "marque a opção de aceitar certificado próprio."
            )
        case ssl.SSLError():
            return "Este servidor MQTT não aceita conexão segura nesta porta. A mais comum para isso é a 8883."
        case socket.gaierror():
            return "Este nome não foi encontrado na rede. Experimente com o número de IP."
        case ConnectionRefusedError():
            return "O computador respondeu, mas não há servidor MQTT nesta porta. A mais comum é a 1883."
        case TimeoutError():
            return "O servidor MQTT não respondeu. Confira o endereço e se ele está ligado."
        case OSError():
            return "Não há caminho até este endereço. Confira se ele está na mesma rede."
    return "A conexão com o servidor MQTT caiu."
