"""Telegram de mentira: a mesma API dos robôs, com os limites da documentação oficial e conversas inventadas.

Serve para testar sem conta e sem internet. Nada do que passa por aqui chega a um celular.
"""

import asyncio
import json
import re
import time
from collections.abc import Callable
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlsplit

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from tests.fakes.forms import jpeg_size, mp4_boxes, read_form

TOKEN = "123456789:AAE-token-de-teste-do-smartguard_123"
_TAGS = {"b", "strong", "i", "em", "u", "s", "code", "pre", "a", "tg-spoiler", "blockquote"}


class Refused(Exception):
    def __init__(self, code: int, description: str, **parameters: Any) -> None:
        super().__init__(description)
        self.code, self.description, self.parameters = code, description, parameters


class _Visible(HTMLParser):
    """O texto sem a formatação. O Telegram recusa marcações desconhecidas ou mal fechadas."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text, self.open = "", []

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag not in _TAGS:
            raise Refused(400, f'Bad Request: can\'t parse entities: Unsupported start tag "{tag}"')
        self.open.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if not self.open or self.open.pop() != tag:
            raise Refused(400, "Bad Request: can't parse entities: Unexpected end tag")

    def handle_data(self, data: str) -> None:
        self.text += data


def visible(text: str, mode: str | None) -> str:
    if mode is None:
        return text
    assert mode == "HTML", mode
    parser = _Visible()
    parser.feed(text)
    parser.close()
    if parser.open:
        raise Refused(400, f"Bad Request: can't parse entities: Can't find end tag for \"{parser.open[-1]}\"")
    return parser.text


def _units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


class FakeTelegram:
    def __init__(self) -> None:
        self.token = TOKEN
        self.bot = {"id": 123456789, "is_bot": True, "first_name": "Casa de Teste", "username": "casa_de_teste_bot"}
        # Conversas que já falaram com o robô, pelo número.
        self.chats: dict[int, dict[str, Any]] = {}
        self.blocked: set[int] = set()
        # O que cada conversa mostra agora, pelo número da mensagem.
        self.messages: dict[int, dict[str, Any]] = {}
        self.answers: list[dict[str, Any]] = []
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.webhook = ""
        # Quantas vezes um arquivo foi mesmo enviado, sem contar os repetidos pelo número dele.
        self.uploads = 0
        self.files: dict[str, tuple[str, bytes]] = {}
        # Segundos entre duas mensagens para a mesma conversa. Zero não cobra.
        self.pace = 0.0
        self._last: dict[int, float] = {}
        self._failures: list[tuple[str, Refused]] = []
        self._updates: list[dict[str, Any]] = []
        self._news = asyncio.Event()
        self._number = 100
        self._update = 5000
        self._polls = 0
        self.app = Starlette(routes=[Route("/bot{token}/{method}", self._serve, methods=["GET", "POST"])])

    # ------------------------------------------------------------ o que as pessoas fazem

    def _push(self, **content: Any) -> None:
        self._update += 1
        self._updates.append({"update_id": self._update, **content})
        self._news.set()

    def write(self, chat_id: int, text: str, name: str = "Ana", *, group: str = "", username: str = "") -> None:
        """Alguém escreve para o robô, ou em um grupo em que ele está."""
        person = {"id": abs(chat_id), "is_bot": False, "first_name": name}
        if username:
            person["username"] = username
        chat = {"id": chat_id, "type": "private", "first_name": name}
        if group:
            chat = {"id": chat_id, "type": "group", "title": group}
        self.chats[chat_id] = chat
        self.blocked.discard(chat_id)
        self._number += 1
        message = {"message_id": self._number, "from": person, "chat": chat, "date": int(time.time()), "text": text}
        self._push(message=message)

    def press(self, number: int, label: str, name: str = "Ana") -> None:
        """Alguém toca em um botão. Só dá para tocar no que está na tela."""
        message = self.messages[number]
        buttons = [b for row in message["reply_markup"]["inline_keyboard"] for b in row if label in b["text"]]
        self.press_data(number, buttons[0]["callback_data"], name)

    def press_data(self, number: int, data: str, name: str = "Ana") -> None:
        message = self.messages[number]
        person = {"id": abs(message["chat"]["id"]), "is_bot": False, "first_name": name}
        self._update += 1
        query = {"id": f"q{self._update}", "from": person, "message": message, "data": data, "chat_instance": "1"}
        self._updates.append({"update_id": self._update, "callback_query": query})
        self._news.set()

    def block(self, chat_id: int, *, unblock: bool = False) -> None:
        (self.blocked.discard if unblock else self.blocked.add)(chat_id)
        old, new = ("kicked", "member") if unblock else ("member", "kicked")
        chat = self.chats[chat_id]
        member = {"chat": chat, "from": {"id": abs(chat_id), "is_bot": False, "first_name": "Ana"}, "date": 1}
        self._push(
            my_chat_member={**member, "old_chat_member": {"status": old}, "new_chat_member": {"status": new}}
        )

    def upgrade(self, chat_id: int, new: int) -> None:
        """O grupo cresceu e mudou de número."""
        self.chats[new] = {**self.chats.pop(chat_id), "id": new, "type": "supergroup"}
        self.chats[chat_id] = {"moved": new}

    def fail(self, method: str, code: int, description: str, times: int = 1, **parameters: Any) -> None:
        self._failures += [(method, Refused(code, description, **parameters))] * times

    def sent(self, chat_id: int) -> list[dict[str, Any]]:
        return [message for message in self.messages.values() if message["chat"]["id"] == chat_id]

    # ------------------------------------------------------------ servidor

    async def _serve(self, request: Request) -> JSONResponse:
        try:
            token = request.path_params["token"]
            if not re.fullmatch(r"\d+:[\w-]{30,}", token):
                raise Refused(404, "Not Found")
            if token != self.token:
                raise Refused(401, "Unauthorized")
            return JSONResponse({"ok": True, "result": await self._do(request)})
        except Refused as exc:
            body = {"ok": False, "error_code": exc.code, "description": exc.description}
            if exc.parameters:
                body["parameters"] = exc.parameters
            return JSONResponse(body, status_code=exc.code)

    async def _do(self, request: Request) -> Any:
        method, kind, body = (
            request.path_params["method"],
            request.headers.get("content-type", ""),
            await request.body(),
        )
        files: dict[str, tuple[str, str, bytes]] = {}
        if kind.startswith("multipart/form-data"):
            values, files = read_form(kind, body)
            # Em um formulário, tudo chega como texto.
            values = {key: _loaded(key, value) for key, value in values.items()}
        else:
            values = json.loads(body) if body else {}
        self.calls.append((method, values))
        for index, (name, failure) in enumerate(self._failures):
            if name == method:
                del self._failures[index]
                raise failure
        action: Callable[..., Any] | None = getattr(
            self, f"_{re.sub('[A-Z]', lambda m: '_' + m[0].lower(), method)}", None
        )
        if action is None:
            raise Refused(404, "Not Found: method not found")
        return await action(values, files)

    async def _get_me(self, *_: Any) -> Any:
        return self.bot

    async def _get_webhook_info(self, *_: Any) -> Any:
        return {"url": self.webhook, "has_custom_certificate": False, "pending_update_count": 0}

    async def _get_updates(self, values: dict[str, Any], _: Any) -> Any:
        if self.webhook:
            raise Refused(
                409, "Conflict: can't use getUpdates method while webhook is active; use deleteWebhook first"
            )
        self._polls += 1
        mine = self._polls
        self._news.set()  # quem estava esperando antes é dispensado
        if (offset := values.get("offset")) is not None:
            self._updates = [update for update in self._updates if update["update_id"] >= offset]
        ends = time.monotonic() + values.get("timeout", 0)
        allowed = set(values.get("allowed_updates") or ())
        while True:
            if mine != self._polls:
                text = "terminated by other getUpdates request; make sure that only one bot instance is running"
                raise Refused(409, f"Conflict: {text}")
            found = [u for u in self._updates if not allowed or allowed & u.keys()]
            left = ends - time.monotonic()
            if found or left <= 0:
                return found[:100]
            self._news.clear()
            try:
                async with asyncio.timeout(left):
                    await self._news.wait()
            except TimeoutError:
                continue

    def _chat(self, values: dict[str, Any]) -> dict[str, Any]:
        chat_id = int(values["chat_id"])
        chat = self.chats.get(chat_id)
        if chat is None:
            raise Refused(400, "Bad Request: chat not found")
        if moved := chat.get("moved"):
            raise Refused(
                400, "Bad Request: group chat was upgraded to a supergroup chat", migrate_to_chat_id=moved
            )
        if chat_id in self.blocked:
            what = "was kicked from the group chat" if chat_id < 0 else "was blocked by the user"
            raise Refused(403, f"Forbidden: bot {what}")
        now = time.monotonic()
        if self.pace and now - self._last.get(chat_id, -100) < self.pace:
            raise Refused(429, "Too Many Requests: retry after 1", retry_after=1)
        self._last[chat_id] = now
        return chat

    @staticmethod
    def _keyboard(values: dict[str, Any]) -> dict[str, Any] | None:
        markup = values.get("reply_markup")
        if not markup:
            return None
        for row in markup["inline_keyboard"]:
            for button in row:
                assert button["text"], "botão sem texto"
                kinds = {"url", "callback_data"} & button.keys()
                if len(kinds) != 1:
                    raise Refused(
                        400, "Bad Request: can't parse inline keyboard button: Text buttons are unallowed"
                    )
                if "callback_data" in kinds and not 1 <= len(button["callback_data"].encode()) <= 64:
                    raise Refused(400, "Bad Request: BUTTON_DATA_INVALID")
                if "url" in kinds and "." not in (urlsplit(button["url"]).hostname or ""):
                    url = button["url"]
                    raise Refused(
                        400, f"Bad Request: inline keyboard button URL '{url}' is invalid: Wrong HTTP URL"
                    )
        return markup

    def _keep(self, chat: dict[str, Any], values: dict[str, Any], **content: Any) -> dict[str, Any]:
        self._number += 1
        message = {
            "message_id": self._number, "from": self.bot, "chat": chat, "date": int(time.time()),
            "silent": bool(values.get("disable_notification")), **content,
        }  # fmt: skip
        if markup := self._keyboard(values):
            message["reply_markup"] = markup
        if reply := values.get("reply_parameters"):
            if reply["message_id"] in self.messages:
                message["reply_to_message"] = {"message_id": reply["message_id"]}
            elif not reply.get("allow_sending_without_reply"):
                raise Refused(400, "Bad Request: message to be replied not found")
        self.messages[self._number] = message
        return message

    @staticmethod
    def _text(values: dict[str, Any], key: str, limit: int) -> str:
        text = visible(values.get(key) or "", values.get("parse_mode"))
        if _units(text) > limit:
            raise Refused(400, f"Bad Request: {'message caption' if key == 'caption' else 'message'} is too long")
        return text.strip()

    async def _send_message(self, values: dict[str, Any], _: Any) -> Any:
        chat, text = self._chat(values), self._text(values, "text", 4096)
        if not text:
            raise Refused(400, "Bad Request: message text is empty")
        return self._keep(chat, values, text=text)

    def _file(self, values: dict[str, Any], files: dict[str, Any], name: str, most: int) -> tuple[str, bytes]:
        if name not in files:
            number = values.get(name)
            if number not in self.files or self.files[number][0] != name:
                raise Refused(400, "Bad Request: wrong file identifier/HTTP URL specified")
            return number, self.files[number][1]
        content = files[name][2]
        if len(content) > most:
            raise Refused(413, "Request Entity Too Large")
        self.uploads += 1
        number = f"arquivo-{name}-{self.uploads}"
        self.files[number] = (name, content)
        return number, content

    async def _send_photo(self, values: dict[str, Any], files: dict[str, Any]) -> Any:
        chat, caption = self._chat(values), self._text(values, "caption", 1024)
        number, content = self._file(values, files, "photo", 10 * 1024**2)
        size = jpeg_size(content)
        if size is None:
            raise Refused(400, "Bad Request: IMAGE_PROCESS_FAILED")
        if sum(size) > 10_000 or max(size) > 20 * min(size):
            raise Refused(400, "Bad Request: PHOTO_INVALID_DIMENSIONS")
        sizes = [
            {"file_id": f"{number}-pequena", "width": 90, "height": 51},
            {"file_id": number, "width": size[0], "height": size[1]},
        ]
        return self._keep(chat, values, caption=caption, photo=sizes)

    async def _send_video(self, values: dict[str, Any], files: dict[str, Any]) -> Any:
        chat, caption = self._chat(values), self._text(values, "caption", 1024)
        number, content = self._file(values, files, "video", 50 * 1024**2)
        boxes = mp4_boxes(content)
        assert boxes[0] == "ftyp", "não é um MP4"
        assert boxes.index("moov") < boxes.index("mdat"), "o vídeo só abriria depois de baixado inteiro"
        if thumb := files.get("thumbnail"):
            size = jpeg_size(thumb[2])
            assert size is not None
            assert max(size) <= 320, size
            assert len(thumb[2]) <= 200_000, len(thumb[2])
        about = {key: int(values[key]) for key in ("duration", "width", "height")}
        return self._keep(chat, values, caption=caption, video={"file_id": number, **about})

    def _edited(self, values: dict[str, Any], key: str, limit: int) -> Any:
        message = self.messages.get(int(values["message_id"]))
        if message is None or message["chat"]["id"] != int(values["chat_id"]):
            raise Refused(400, "Bad Request: message to edit not found")
        if key not in message:
            raise Refused(
                400, f"Bad Request: there is no {'text' if key == 'text' else 'caption'} in the message to edit"
            )
        text, markup = self._text(values, key, limit), self._keyboard(values)
        markup = markup if markup and markup["inline_keyboard"] else None
        if (message[key], message.get("reply_markup")) == (text, markup):
            raise Refused(
                400,
                "Bad Request: message is not modified: specified new message content and reply markup are "
                "exactly the same as a current content and reply markup of the message",
            )
        message[key] = text
        message.pop("reply_markup", None)
        if markup:
            message["reply_markup"] = markup
        return message

    async def _edit_message_text(self, values: dict[str, Any], _: Any) -> Any:
        return self._edited(values, "text", 4096)

    async def _edit_message_caption(self, values: dict[str, Any], _: Any) -> Any:
        return self._edited(values, "caption", 1024)

    async def _answer_callback_query(self, values: dict[str, Any], _: Any) -> Any:
        assert len(values.get("text") or "") <= 200
        self.answers.append(values)
        return True


def _loaded(key: str, value: str) -> Any:
    if key in ("reply_markup", "reply_parameters"):
        return json.loads(value)
    return {"true": True, "false": False}.get(value, value)
