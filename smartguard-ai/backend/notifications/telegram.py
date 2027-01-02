"""Conversa com a API de robôs do Telegram.

O robô é criado pela pessoa no @BotFather e só fala com as conversas cadastradas no painel. Tudo parte daqui: as
respostas dos botões são buscadas por uma pergunta que fica aberta, e o servidor não precisa de endereço público.
"""

import json
import logging
from collections import OrderedDict
from collections.abc import Callable, Mapping
from contextlib import suppress
from pathlib import Path
from typing import Any, BinaryIO, cast

import httpx

from backend.core.config import Settings
from backend.notifications.delivery import DeliveryError, Keyboard, Outgoing, Sent, size_of
from backend.notifications.message import Text, plain, telegram

logger = logging.getLogger(__name__)

KEY = "telegram"
PURPOSE = "telegram"
OFFICIAL = Settings.model_fields["telegram_url"].default

MAX_TEXT, MAX_CAPTION = 4096, 1024
MAX_PHOTO, MAX_VIDEO = 10 * 1024**2, 50 * 1024**2
# Uma pergunta por novidades fica aberta até chegar uma, ou por este tempo.
_POLL_SECONDS = 50
# O Telegram guarda cada arquivo que recebe. A segunda pessoa a receber a mesma foto não espera outro envio.
_MOST_FILES = 200

NO_CONTACT = "Sem contato com o Telegram. Confira a internet do servidor."
REFUSED = "O Telegram recusou o token. Copie de novo no @BotFather e cole aqui."
BUSY_ELSEWHERE = (
    "As mensagens saem, mas os botões não respondem: outro programa está usando este mesmo robô. "
    "Crie um robô só para o SmartGuard."
)
WEBHOOK_ELSEWHERE = (
    "As mensagens saem, mas os botões não respondem: este robô está ligado a outro serviço na internet. "
    "Crie um robô só para o SmartGuard."
)


class TokenRefusedError(DeliveryError):
    def __init__(self) -> None:
        super().__init__(REFUSED, about="channel")


class ListenError(Exception):
    """O robô envia, mas não recebe."""


class TelegramError(Exception):
    """A resposta de erro, como veio."""

    def __init__(self, code: int, description: str, parameters: Mapping[str, Any]) -> None:
        super().__init__(f"{code}: {description}")
        self.code = code
        self.description = description
        self.parameters = parameters

    def says(self, *parts: str) -> bool:
        return any(part in self.description.lower() for part in parts)


# O que as recusas mais comuns querem dizer para quem usa o painel.
_RECIPIENT = (
    (("blocked by the user",), "Esta pessoa bloqueou o robô. Ela precisa desbloquear e tocar em Iniciar."),
    (("user is deactivated",), "Esta conta do Telegram não existe mais."),
    (("kicked", "not a member", "bot is not a participant"), "O robô foi retirado deste grupo. Coloque de novo."),
    (("can't initiate conversation",), "Esta pessoa ainda não abriu o robô. Ela precisa tocar em Iniciar."),
    (("chat not found", "peer_id_invalid"), "O Telegram não acha esta conversa. Abra o robô e toque em Iniciar."),
    (("not enough rights", "no rights to send", "chat_write_forbidden"), "O robô não pode escrever neste grupo."),
)  # fmt: skip


def explained(error: TelegramError) -> DeliveryError:
    """De quem é o problema e se adianta repetir."""
    if error.code in (401, 404):
        return TokenRefusedError()
    if error.code == 429:
        wait = float(error.parameters.get("retry_after") or 5)
        text = "O Telegram pediu para esperar: muitas mensagens em pouco tempo."
        # O limite mais fácil de atingir é o de uma conversa. As outras não precisam esperar por ela.
        return DeliveryError(text, about="recipient", retry=True, after=wait)
    if error.code >= 500:
        return DeliveryError("O Telegram está com problemas.", about="channel", retry=True)
    if moved := error.parameters.get("migrate_to_chat_id"):
        return DeliveryError("O grupo mudou de número.", about="recipient", retry=True, moved_to=str(moved))
    for parts, text in _RECIPIENT:
        if error.says(*parts):
            return DeliveryError(text, about="recipient")
    return DeliveryError(f"O Telegram recusou a mensagem: {error.description[:200]}")


def _markup(keyboard: Keyboard) -> dict[str, Any]:
    def button(item: Any) -> dict[str, str]:
        return {"text": item.text, **({"url": item.url} if item.url else {"callback_data": item.data})}

    return {"inline_keyboard": [[button(item) for item in row] for row in keyboard]}


def _without_links(keyboard: Keyboard) -> Keyboard:
    rows = (tuple(item for item in row if not item.url) for row in keyboard)
    return tuple(row for row in rows if row)


class TelegramBot:
    def __init__(self, token: str, base_url: str, http: httpx.AsyncClient) -> None:
        self._token = token
        self._base = base_url.rstrip("/")
        self._http = http
        self._files: OrderedDict[str, str] = OrderedDict()

    async def call(
        self,
        method: str,
        values: Mapping[str, Any],
        files: Mapping[str, Path] | None = None,
        *,
        seconds: float = 30,
    ) -> Any:
        """Uma chamada. ``values`` nulos não são enviados."""
        known = {key: value for key, value in values.items() if value is not None}
        timeout = httpx.Timeout(seconds, connect=10)
        opened: dict[str, BinaryIO] = {}
        try:
            if files:
                opened = {name: path.open("rb") for name, path in files.items()}
                form = {k: v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) for k, v in known.items()}
                parts = {name: (files[name].name, file) for name, file in opened.items()}
                request = self._http.post(self._url(method), data=form, files=parts, timeout=timeout)
            else:
                request = self._http.post(self._url(method), json=known, timeout=timeout)
            response = await request
        finally:
            for file in opened.values():
                file.close()
        try:
            answer = response.json()
            if answer["ok"]:
                return answer["result"]
            code, description = int(answer["error_code"]), str(answer["description"])
        except (ValueError, KeyError, TypeError):
            # Um intermediário respondeu no lugar do Telegram.
            code, description, answer = response.status_code, "resposta ilegível", {}
            if code < 400:
                code = 502
        raise TelegramError(code, description, answer.get("parameters") or {})

    def _url(self, method: str) -> str:
        return f"{self._base}/bot{self._token}/{method}"

    async def _ask(self, method: str, **values: Any) -> Any:
        try:
            return await self.call(method, values)
        except TelegramError as exc:
            raise explained(exc) from exc
        except httpx.HTTPError as exc:
            raise _lost(exc) from None

    async def me(self) -> dict[str, Any]:
        """Quem é o robô deste token."""
        return cast(dict[str, Any], await self._ask("getMe"))

    # ------------------------------------------------------------ enviar

    async def send(self, address: str, out: Outgoing) -> Sent:
        """Envia, e abre mão do que o Telegram não aceitar antes de desistir da mensagem."""
        keyboard, photo, video, formatted = out.keyboard, out.photo, out.video, True
        if photo and size_of(photo) > MAX_PHOTO:
            photo = None
        if video and size_of(video.path) > MAX_VIDEO:
            raise DeliveryError("O vídeo passa do tamanho que o Telegram aceita.")
        while True:
            values: dict[str, Any] = {
                "chat_id": address,
                "parse_mode": "HTML" if formatted else None,
                "disable_notification": out.silent or None,
                "reply_markup": _markup(keyboard) if keyboard else None,
                "reply_parameters": (
                    {"message_id": int(out.reply_to.rpartition(":")[2]), "allow_sending_without_reply": True}
                    if out.reply_to
                    else None
                ),
            }
            try:
                return await self._send(out, values, photo, telegram if formatted else _unformatted)
            except TelegramError as exc:
                if exc.code == 400 and exc.says("button_url", "button url", "wrong http url") and keyboard:
                    # O Telegram não aceita todo endereço de rede local. A mensagem vale mais que o atalho.
                    keyboard, before = _without_links(keyboard), keyboard
                    if keyboard != before:
                        continue
                if exc.code == 400 and photo and exc.says("photo", "image", "file", "media", "webpage"):
                    logger.warning("O Telegram recusou a foto, e a mensagem vai sem ela: %s", exc.description)
                    photo = None
                    continue
                if exc.code == 400 and formatted and exc.says("parse entities", "can't parse"):
                    formatted = False
                    continue
                if exc.code == 413:
                    raise DeliveryError("O arquivo passa do tamanho que o Telegram aceita.") from exc
                raise explained(exc) from exc
            except httpx.HTTPError as exc:
                raise _lost(exc) from None

    async def _send(
        self, out: Outgoing, values: dict[str, Any], photo: Path | None, write: Callable[[Text, int], str]
    ) -> Sent:
        if out.video:
            values |= {
                "caption": write(out.text, MAX_CAPTION), "duration": round(out.video.seconds),
                "width": out.video.width, "height": out.video.height, "supports_streaming": True,
            }  # fmt: skip
            extra = {"thumbnail": out.video.thumb} if out.video.thumb else {}
            return await self._media("video", values, out.video.path, extra)
        if photo:
            return await self._media("photo", {**values, "caption": write(out.text, MAX_CAPTION)}, photo, {})
        # O endereço do painel não interessa como prévia de página.
        values |= {"text": write(out.text, MAX_TEXT), "link_preview_options": {"is_disabled": True}}
        return _sent(await self.call("sendMessage", values))

    async def _media(self, kind: str, values: dict[str, Any], path: Path, extra: Mapping[str, Path]) -> Sent:
        method, name = f"send{kind.capitalize()}", str(path)
        if known := self._files.get(name):
            try:
                return _sent(await self.call(method, {**values, kind: known}), kind)
            except TelegramError as exc:
                if exc.code != 400 or not exc.says("file", "media"):
                    raise
                del self._files[name]
        # Uma internet doméstica leva minutos para subir um vídeo. O limite vale para cada pedaço.
        message = await self.call(method, values, {kind: path, **extra}, seconds=120)
        with suppress(KeyError, IndexError, TypeError):
            # Uma foto volta em vários tamanhos, e a última é a maior.
            found = message[kind][-1] if kind == "photo" else message[kind]
            self._files[name] = found["file_id"]
            while len(self._files) > _MOST_FILES:
                self._files.popitem(last=False)
        return _sent(message, kind)

    # ------------------------------------------------------------ mudar o que já foi

    async def edit(self, external_id: str, text: Text, keyboard: Keyboard, *, media: bool) -> None:
        """Troca o texto e os botões de uma mensagem. Não toca no celular de ninguém."""
        chat, _, number = external_id.rpartition(":")
        limit = MAX_CAPTION if media else MAX_TEXT
        values = {
            "chat_id": chat, "message_id": int(number), "parse_mode": "HTML",
            "reply_markup": _markup(keyboard) if keyboard else {"inline_keyboard": []},
            "caption" if media else "text": telegram(text, limit),
        }  # fmt: skip
        if not media:
            values["link_preview_options"] = {"is_disabled": True}
        try:
            await self.call("editMessageCaption" if media else "editMessageText", values)
        except TelegramError as exc:
            if exc.says("button_url", "button url", "wrong http url") and keyboard != _without_links(keyboard):
                await self.edit(external_id, text, _without_links(keyboard), media=media)
            elif not exc.says("not modified"):
                raise explained(exc) from exc
        except httpx.HTTPError as exc:
            raise _lost(exc) from None

    async def answer(self, query_id: str, text: str, *, alert: bool = False) -> None:
        """O recado que aparece para quem tocou em um botão."""
        await self._ask(
            "answerCallbackQuery", callback_query_id=query_id, text=text[:200], show_alert=alert or None
        )

    async def say(self, chat: str, text: Text, keyboard: Keyboard = ()) -> None:
        """Responde a quem escreveu para o robô."""
        await self.send(chat, Outgoing(text, keyboard=keyboard))

    # ------------------------------------------------------------ receber

    async def updates(self, offset: int | None, *, seconds: int = _POLL_SECONDS) -> list[dict[str, Any]]:
        """Novidades a partir de ``offset``. Pedir a partir de um número confirma que as anteriores foram lidas."""
        values = {
            "offset": offset, "timeout": seconds,
            "allowed_updates": ["message", "callback_query", "my_chat_member"],
        }  # fmt: skip
        try:
            return cast(list[dict[str, Any]], await self.call("getUpdates", values, seconds=seconds + 15))
        except TelegramError as exc:
            if exc.code == 409:
                raise ListenError(WEBHOOK_ELSEWHERE if exc.says("webhook") else BUSY_ELSEWHERE) from exc
            raise explained(exc) from exc
        except httpx.HTTPError as exc:
            raise _lost(exc) from None


def _unformatted(text: Text, limit: int) -> str:
    return plain(text)[:limit]


def _sent(message: Mapping[str, Any], media: str | None = None) -> Sent:
    return Sent(f"{message['chat']['id']}:{message['message_id']}", media)


def _lost(error: httpx.HTTPError) -> DeliveryError:
    # O texto do erro pode ter o endereço, e o endereço tem o token.
    logger.info("Sem contato com o Telegram: %s", type(error).__name__)
    return DeliveryError(NO_CONTACT, about="channel", retry=True)
