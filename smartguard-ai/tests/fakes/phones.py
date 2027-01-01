"""Celulares de mentira: o Telegram e o WhatsApp dos testes em um endereço só, com uma página para responder.

``python -m tests.fakes.phones`` abre em http://localhost:8090. Com ``SMARTGUARD_TELEGRAM_URL`` e
``SMARTGUARD_WHATSAPP_URL`` apontando para cá, o sistema inteiro funciona sem conta nenhuma, e o painel identifica
cada mensagem como simulação. Nada do que passa por aqui chega a um celular.
"""

import argparse
import re
from pathlib import Path
from typing import Any

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Mount, Route

from tests.fakes import telegram, whatsapp

_PAGE = Path(__file__).with_name("phones.html")
_NUMBERED = re.compile(r"\{\{(\d+)\}\}")


class Phones:
    def __init__(self) -> None:
        self.telegram, self.whatsapp = telegram.FakeTelegram(), whatsapp.FakeWhatsApp()
        self.app = Starlette(routes=[
            Route("/", self._page),
            Route("/state", self._state),
            Route("/files/{app}/{number}", self._file),
            Route("/do/{action}", self._act, methods=["POST"]),
            Mount("/telegram", self.telegram.app),
            Mount("/whatsapp", self.whatsapp.app),
        ])  # fmt: skip

    async def _page(self, _: Request) -> Response:
        return HTMLResponse(_PAGE.read_text("utf-8"))

    async def _file(self, request: Request) -> Response:
        app, number = request.path_params["app"], request.path_params["number"]
        if app == "telegram" and number in self.telegram.files:
            kind, content = self.telegram.files[number]
            return Response(content, media_type={"photo": "image/jpeg", "video": "video/mp4"}[kind])
        if app == "whatsapp" and number in self.whatsapp.media:
            mime, content = self.whatsapp.media[number]
            return Response(content, media_type=mime)
        return Response(status_code=404)

    # ------------------------------------------------------------ o que cada celular mostra

    def _bubble(self, message: dict[str, Any]) -> dict[str, Any]:
        media = None
        for kind in ("photo", "video"):
            if found := message.get(kind):
                number = (found[-1] if kind == "photo" else found)["file_id"]
                media = {"kind": kind, "url": f"/files/telegram/{number}"}
        return {
            "number": message["message_id"], "at": message["date"], "silent": message["silent"], "media": media,
            "text": message.get("text") or message.get("caption") or "",
            "reply_to": message.get("reply_to_message", {}).get("message_id"),
            "buttons": message.get("reply_markup", {}).get("inline_keyboard", []),
        }  # fmt: skip

    def _letter(self, message: dict[str, Any]) -> dict[str, Any]:
        kind, media, name = message["type"], None, None
        content = message[kind]
        text = content.get("body") or content.get("caption") or ""
        if kind == "template":
            name = content["name"]
            given = {part["type"]: part["parameters"] for part in content["components"]}
            values = [value["text"] for value in given.get("body", [])]
            (body,) = [p["text"] for p in self.whatsapp.templates[name]["components"] if p["type"] == "BODY"]
            text = _NUMBERED.sub(lambda found: values[int(found[1]) - 1], body)
            for header in given.get("header", []):
                media = {"kind": header["type"], "url": f"/files/whatsapp/{header[header['type']]['id']}"}
        elif kind in ("image", "video"):
            media = {"kind": kind, "url": f"/files/whatsapp/{content['id']}"}
        return {
            "number": message["id"], "to": message["to"], "at": message["at"], "text": text, "media": media,
            "template": name, "delivered": message in self.whatsapp.delivered,
        }  # fmt: skip

    async def _state(self, _: Request) -> Response:
        chats = [
            {
                "id": number, "name": chat.get("title") or chat["first_name"], "group": number < 0,
                "blocked": number in self.telegram.blocked,
                "messages": [self._bubble(message) for message in self.telegram.sent(number)],
            }
            for number, chat in self.telegram.chats.items() if "moved" not in chat
        ]  # fmt: skip
        return JSONResponse(
            {
                "telegram": {"chats": chats, "answers": [item.get("text") for item in self.telegram.answers]},
                "whatsapp": {
                    "messages": [self._letter(message) for message in self.whatsapp.messages],
                    "templates": {name: item["status"] for name, item in self.whatsapp.templates.items()},
                },
            }
        )

    # ------------------------------------------------------------ o que as pessoas fazem

    async def _act(self, request: Request) -> Response:
        body = await request.json() if int(request.headers.get("content-length") or 0) else {}
        match request.path_params["action"]:
            case "write":
                more = {key: body[key] for key in ("group", "username") if body.get(key)}
                self.telegram.write(int(body["chat"]), body["text"], body.get("name", "Ana"), **more)
            case "press":
                self.telegram.press(int(body["message"]), body["button"], body.get("name", "Ana"))
            case "block":
                self.telegram.block(int(body["chat"]), unblock=bool(body.get("unblock")))
            case "approve":
                self.whatsapp.approve()
            case "reset":
                # Como celulares novos. A numeração continua, porque o sistema lembra até onde já leu.
                talk, business = self.telegram, self.whatsapp
                for memory in (
                    talk.chats, talk.blocked, talk.messages, talk.answers, talk.files,
                    business.messages, business.delivered, business.media, business.templates,
                ):  # fmt: skip
                    memory.clear()
            case _:
                return JSONResponse({"error": "não sei fazer isso"}, status_code=404)
        return JSONResponse({"ok": True})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Telegram e WhatsApp de mentira, para testar os alertas sem conta."
    )
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--host", default="127.0.0.1")
    options = parser.parse_args()
    print(f"Celulares de mentira em http://{options.host}:{options.port}")
    print(f"  Telegram: token {telegram.TOKEN}")
    print(f"  WhatsApp: número {whatsapp.PHONE_ID}, conta {whatsapp.ACCOUNT_ID}, token {whatsapp.TOKEN}")
    uvicorn.run(Phones().app, host=options.host, port=options.port, log_level="warning")
