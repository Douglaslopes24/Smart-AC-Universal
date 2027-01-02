"""O que um aplicativo de mensagens recebe para enviar, o que ele responde e de que jeitos pode falhar."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from backend.notifications.message import Text


@dataclass(frozen=True, slots=True)
class Video:
    path: Path
    thumb: Path | None
    seconds: float
    width: int
    height: int


def size_of(path: Path) -> int:
    """Um arquivo apagado pelo prazo enquanto a mensagem esperava não tem tamanho."""
    try:
        return path.stat().st_size
    except OSError as exc:
        raise DeliveryError("O arquivo não existe mais.") from exc


@dataclass(frozen=True, slots=True)
class Button:
    """Abre um endereço, ou manda uma resposta de até 64 bytes."""

    text: str
    data: str = ""
    url: str = ""


Keyboard = tuple[tuple[Button, ...], ...]


@dataclass(frozen=True, slots=True)
class Outgoing:
    text: Text
    photo: Path | None = None
    video: Video | None = None
    # Endereço do painel, para quem não tem botões.
    link: str = ""
    keyboard: Keyboard = ()
    # Número da mensagem a que esta responde.
    reply_to: str | None = None
    # Chega sem tocar.
    silent: bool = False


@dataclass(frozen=True, slots=True)
class Sent:
    external_id: str
    # O que foi junto: "photo", "video" ou nada.
    media: str | None = None


# De quem é o problema: só desta mensagem, desta conversa, ou do canal inteiro.
About = Literal["message", "recipient", "channel"]


class DeliveryError(Exception):
    """Por que não saiu, em português, e se adianta tentar de novo."""

    def __init__(
        self,
        text: str,
        *,
        about: About = "message",
        retry: bool = False,
        after: float | None = None,
        moved_to: str | None = None,
    ) -> None:
        super().__init__(text)
        self.about = about
        self.retry = retry
        # O outro lado disse quanto esperar, em segundos.
        self.after = after
        # A conversa mudou de número.
        self.moved_to = moved_to


class Messenger(Protocol):
    """Um aplicativo de mensagens pronto para enviar."""

    async def send(self, address: str, out: Outgoing) -> Sent: ...
