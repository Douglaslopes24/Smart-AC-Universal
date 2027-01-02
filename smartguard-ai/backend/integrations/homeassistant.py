"""Conversa com o Home Assistant: quais sensores existem lá e o que cada um marca.

Usa a conexão WebSocket dele, com o endereço e um token que a pessoa cria no próprio perfil. Nada precisa ser
configurado do outro lado. Aqui só se lê: nenhum equipamento da casa é comandado.
"""

import asyncio
import json
import socket
import ssl
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from types import TracebackType
from typing import Any, Literal, Self
from urllib.parse import urlsplit

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI, WebSocketException

from backend.core.hosts import InvalidAddressError, check_host
from backend.environmental.catalog import SensorKey

KEY = "home_assistant"
# Finalidade da chave que cifra o token.
PURPOSE = "integration.home_assistant"
DEFAULT_PORT = 8123

_OPEN_SECONDS = 10
_ANSWER_SECONDS = 20
# Uma conexão travada não se despede. Um sensor de fumaça mudo precisa ser notado em menos de meio minuto: são dois
# destes, mais o tempo de desistir de uma despedida que não vem.
_PULSE_SECONDS = 12
_FAREWELL_SECONDS = 2
# A lista de uma casa com milhares de itens passa de alguns megabytes.
_MAX_MESSAGE = 32 * 1024 * 1024

# Classe do item no Home Assistant e tipo de sensor no SmartGuard.
_BINARY: dict[str, SensorKey] = {
    "smoke": "smoke", "heat": "heat", "gas": "gas", "carbon_monoxide": "co", "moisture": "leak",
}  # fmt: skip

State = Literal["on", "off", ""]


class HomeAssistantError(RuntimeError):
    """O motivo, em palavras para quem configura."""


class TokenRefusedError(HomeAssistantError):
    """Insistir não adianta, e cada tentativa vira um aviso de invasão na casa da pessoa."""


@dataclass(frozen=True, slots=True)
class Link:
    """Por onde falar com o Home Assistant."""

    address: str
    token: str = field(repr=False)
    verify_tls: bool = True

    def context(self) -> ssl.SSLContext | None:
        if not self.address.startswith("https:"):
            return None
        context = ssl.create_default_context()
        if not self.verify_tls:
            context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
        return context


@dataclass(frozen=True, slots=True)
class Entity:
    """Um item do Home Assistant que pode ser um sensor de segurança."""

    external_id: str
    name: str
    # Nulo quando ele não diz de que tipo é: quem cadastra escolhe.
    kind: SensorKey | None
    # Vazio quando o sensor não está respondendo.
    state: State = ""
    value: float | None = None
    unit: str | None = None
    changed_at: str | None = None

    @property
    def numeric(self) -> bool:
        return self.external_id.startswith("sensor.")

    @property
    def answering(self) -> bool:
        return self.value is not None if self.numeric else self.state != ""


def normalize(address: str) -> str:
    """Aceita o que a pessoa vê no navegador, ou só o IP. Devolve ``http://endereço:porta``."""
    address = address.strip()
    if "://" not in address:
        address = f"http://{address}"
    try:
        parts = urlsplit(address)
        port = parts.port
    except ValueError as exc:
        raise InvalidAddressError("Endereço inválido. Confira o IP e a porta.") from exc
    if parts.scheme.lower() not in ("http", "https"):
        raise InvalidAddressError("Use um endereço que comece com http:// ou https://.")
    if parts.username or parts.password:
        raise InvalidAddressError("Informe só o endereço, sem usuário nem senha.")
    host, secure = check_host(parts.hostname or "", "um Home Assistant"), parts.scheme.lower() == "https"
    if ":" in host:
        host = f"[{host}]"
    # Sem porta em um endereço https, vale a porta comum: é assim que ele costuma ficar atrás de um proxy.
    return f"{parts.scheme.lower()}://{host}:{port or (443 if secure else DEFAULT_PORT)}"


def read(state: dict[str, Any]) -> Entity | None:
    """Um item do Home Assistant, se ele puder ser um sensor de segurança."""
    external_id, attributes = str(state.get("entity_id", "")), state.get("attributes") or {}
    domain, kind = external_id.partition(".")[0], attributes.get("device_class")
    raw = str(state.get("state", ""))
    name = " ".join(str(attributes.get("friendly_name") or external_id).split())[:80]
    changed = _moment(state.get("last_changed"))
    if domain == "binary_sensor" and (kind is None or kind in _BINARY):
        answer: State = raw if raw in ("on", "off") else ""  # type: ignore[assignment]
        return Entity(external_id, name, _BINARY.get(kind or ""), answer, changed_at=changed)
    if domain == "sensor" and kind == "temperature":
        unit = attributes.get("unit_of_measurement")
        return Entity(
            external_id, name, "temperature", value=_number(raw), unit=str(unit)[:12] if unit else None,
            changed_at=changed,
        )  # fmt: skip
    return None


def _number(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return round(value, 2) if abs(value) < 1e6 else None


def _moment(text: Any) -> str | None:
    try:
        return datetime.fromisoformat(str(text)).isoformat()
    except ValueError:
        return None


class HomeAssistant:
    """Uma conexão aberta. ``async with HomeAssistant(link) as home``."""

    def __init__(self, link: Link) -> None:
        self.link = link
        self.version: str | None = None
        self._socket: ClientConnection | None = None
        self._last = 0

    async def __aenter__(self) -> Self:
        try:
            await self._open()
        except BaseException:
            await self.close()
            raise
        return self

    async def __aexit__(
        self, kind: type[BaseException] | None, value: BaseException | None, trace: TracebackType | None
    ) -> None:
        await self.close()

    async def close(self) -> None:
        if self._socket is not None:
            await self._socket.close()
            self._socket = None

    async def _open(self) -> None:
        url = "ws" + self.link.address.removeprefix("http") + "/api/websocket"
        try:
            # Ele está na rede local: um proxy configurado no servidor não faz parte do caminho.
            self._socket = await connect(
                url, ssl=self.link.context(), proxy=None, open_timeout=_OPEN_SECONDS, max_size=_MAX_MESSAGE,
                compression=None, ping_interval=_PULSE_SECONDS, ping_timeout=_PULSE_SECONDS,
                close_timeout=_FAREWELL_SECONDS,
            )  # fmt: skip
            hello = await self._receive()
            if hello.get("type") != "auth_required":
                raise HomeAssistantError("O endereço respondeu, mas não parece ser um Home Assistant.")
            await self._socket.send(json.dumps({"type": "auth", "access_token": self.link.token}))
            answer = await self._receive()
        except HomeAssistantError:
            raise
        except (OSError, WebSocketException, TimeoutError, ValueError) as exc:
            raise HomeAssistantError(explain(exc)) from exc
        if answer.get("type") == "auth_invalid":
            raise TokenRefusedError("O Home Assistant recusou o token. Crie outro no seu perfil e cole aqui.")
        if answer.get("type") != "auth_ok":
            raise HomeAssistantError("O Home Assistant respondeu de um jeito que não conhecemos.")
        self.version = str(answer.get("ha_version") or hello.get("ha_version") or "") or None

    async def ask(self, **command: Any) -> Any:
        """Uma pergunta, e a resposta dela. Não se mistura com ``follow``, que passa a ouvir tudo."""
        try:
            number = await self._ask(**command)
            async with asyncio.timeout(_ANSWER_SECONDS):
                while (answer := await self._receive()).get("id") != number:
                    pass
        except (OSError, WebSocketException, TimeoutError, ValueError) as exc:
            raise HomeAssistantError(explain(exc)) from exc
        if not answer.get("success"):
            raise HomeAssistantError("O Home Assistant não respondeu a esta pergunta com este token.")
        return answer.get("result")

    async def follow(self) -> AsyncIterator[list[Entity] | Entity | str]:
        """Primeiro a lista completa. Depois, cada item que muda, ou o nome de um que deixou de existir."""
        try:
            # Pede os avisos antes da lista: assim nada do que mudar entre um e outro se perde.
            await self._ask(type="subscribe_events", event_type="state_changed")
            listing = await self._ask(type="get_states")
            waiting: list[dict[str, Any]] = []
            async with asyncio.timeout(_ANSWER_SECONDS):
                while (answer := await self._receive()).get("id") != listing or answer.get("type") != "result":
                    waiting.append(answer)
            if not answer.get("success"):
                raise HomeAssistantError("O Home Assistant não quis listar os sensores para este token.")
            yield [entity for state in answer["result"] if (entity := read(state)) is not None]
            for message in waiting:
                if (change := _changed(message)) is not None:
                    yield change
            while True:
                if (change := _changed(await self._receive())) is not None:
                    yield change
        except (OSError, WebSocketException, TimeoutError, ValueError, KeyError, TypeError) as exc:
            raise HomeAssistantError(explain(exc)) from exc

    async def _ask(self, **command: Any) -> int:
        assert self._socket is not None
        self._last += 1
        await self._socket.send(json.dumps({"id": self._last, **command}))
        return self._last

    async def _receive(self) -> dict[str, Any]:
        assert self._socket is not None
        message = json.loads(await self._socket.recv())
        if not isinstance(message, dict):
            raise ValueError("Mensagem inesperada")
        return message


def _changed(message: dict[str, Any]) -> Entity | str | None:
    """O que mudou, se for algo que interessa."""
    event = message.get("event") if message.get("type") == "event" else None
    data = event.get("data") if isinstance(event, dict) else None
    if not isinstance(data, dict):
        return None
    new = data.get("new_state")
    return read(new) if isinstance(new, dict) else str(data.get("entity_id", "")) or None


def explain(error: BaseException) -> str:
    """O motivo de uma falha, sem termos técnicos."""
    match error:
        case ssl.SSLCertVerificationError():
            return (
                "O certificado deste endereço não é reconhecido. Se foi você quem o criou, "
                "marque a opção de aceitar certificado próprio."
            )
        case ssl.SSLError():
            return "Este endereço não aceita conexão segura. Experimente com http://."
        case socket.gaierror():
            return "Este nome não foi encontrado na rede. Experimente com o número de IP."
        case ConnectionRefusedError():
            return "O computador respondeu, mas não há Home Assistant nesta porta. A mais comum é a 8123."
        case TimeoutError():
            return "O Home Assistant não respondeu. Confira o endereço e se ele está ligado."
        case ConnectionClosed():
            return "O Home Assistant encerrou a conexão. Ele pode estar reiniciando."
        case InvalidHandshake() | InvalidURI() | ValueError() | KeyError() | TypeError():
            return "O endereço respondeu, mas não parece ser um Home Assistant."
        case OSError():
            return "Não há caminho até este endereço. Confira se ele está na mesma rede."
    return "A conexão com o Home Assistant falhou."
