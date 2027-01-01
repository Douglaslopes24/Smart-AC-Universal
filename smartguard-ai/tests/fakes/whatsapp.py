"""WhatsApp de mentira: a Cloud API da Meta, com os limites da documentação oficial e uma conta inventada.

Serve para testar sem conta e sem internet. Nada do que passa por aqui chega a um celular.
"""

import json
import re
import time
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from tests.fakes.forms import jpeg_size, mp4_boxes, read_form

TOKEN = "EAAG-token-de-teste-do-smartguard-0123456789"
PHONE_ID, ACCOUNT_ID, APP_ID = "106540352242922", "102290129340398", "634974688087057"
_NUMBERED = re.compile(r"\{\{(\d+)\}\}")


class Refused(Exception):
    def __init__(self, status: int, code: int, message: str, **more: Any) -> None:
        super().__init__(message)
        self.status = status
        self.error = {"message": message, "type": "OAuthException", "code": code, "fbtrace_id": "teste", **more}


def _invalid(message: str, **more: Any) -> Refused:
    return Refused(400, 100, f"(#100) {message}", error_data={"details": message}, **more)


class FakeWhatsApp:
    def __init__(self, version: str = "v26.0") -> None:
        self.token = TOKEN
        # Quando o token vence, em segundos desde 1970. Zero: nunca.
        self.expires_at = 0
        # Quem escreveu para o número nas últimas 24 horas: só a eles uma mensagem livre chega de verdade.
        self.talking: set[str] = set()
        self.messages: list[dict[str, Any]] = []
        self.delivered: list[dict[str, Any]] = []
        self.media: dict[str, tuple[str, bytes]] = {}
        self.templates: dict[str, dict[str, Any]] = {}
        self.calls: list[tuple[str, str]] = []
        self._uploads: dict[str, dict[str, str]] = {}
        self._failures: list[tuple[str, Refused]] = []
        path = f"/{version}/{{path:path}}"
        self.app = Starlette(routes=[Route(path, self._serve, methods=["GET", "POST"])])

    def fail(self, path: str, status: int, code: int, message: str = "erro", times: int = 1, **more: Any) -> None:
        self._failures += [(path, Refused(status, code, message, **more))] * times

    def approve(self, *names: str) -> None:
        for name in names or self.templates:
            self.templates[name]["status"] = "APPROVED"

    async def _serve(self, request: Request) -> JSONResponse:
        path = request.path_params["path"]
        self.calls.append((request.method, path))
        try:
            if request.headers.get("authorization") != f"Bearer {self.token}":
                raise Refused(401, 190, "Invalid OAuth access token - Cannot parse access token")
            for index, (part, failure) in enumerate(self._failures):
                if path.endswith(part):
                    del self._failures[index]
                    raise failure
            return JSONResponse(await self._do(request, path))
        except Refused as exc:
            return JSONResponse({"error": exc.error}, status_code=exc.status)

    async def _do(self, request: Request, path: str) -> Any:
        match request.method, path:
            case "GET", "debug_token":
                assert request.query_params["input_token"] == self.token
                return {"data": {"app_id": APP_ID, "is_valid": True, "expires_at": self.expires_at, "scopes": []}}
            case "GET", p if p == PHONE_ID:
                about = {"display_phone_number": "+55 11 5555-0100", "verified_name": "Casa de Teste"}
                return {"id": PHONE_ID, **about, "quality_rating": "GREEN"}
            case "GET", p if p == f"{ACCOUNT_ID}/message_templates":
                return self._list(request)
            case "POST", p if p == f"{ACCOUNT_ID}/message_templates":
                return self._create(await request.json())
            case "POST", p if p == f"{PHONE_ID}/media":
                return await self._receive(request)
            case "POST", p if p == f"{PHONE_ID}/messages":
                return self._message(await request.json())
            case "POST", p if p == f"{APP_ID}/uploads":
                number = f"upload:{len(self._uploads) + 1}"
                self._uploads[number] = dict(request.query_params)
                return {"id": number}
            case "POST", p if p in self._uploads:
                return await self._upload(request, self._uploads[p])
        raise Refused(
            400, 100, f"Unsupported {request.method.lower()} request. Object with ID '{path}' does not exist",
            error_subcode=33,
        )  # fmt: skip

    # ------------------------------------------------------------ modelos

    def _list(self, request: Request) -> Any:
        fields = request.query_params["fields"].split(",")
        items = [{name: item.get(name) for name in (*fields, "id")} for item in self.templates.values()]
        # Uma por página, para quem só olha a primeira ser pego no teste.
        start = int(request.query_params.get("after") or 0)
        more = start + 1 < len(items)
        paging = {
            "cursors": {"before": str(start), "after": str(start + 1)},
            **({"next": "https://…"} if more else {}),
        }
        return {"data": items[start : start + 1], "paging": paging if items else {}}

    async def _upload(self, request: Request, about: dict[str, str]) -> Any:
        content = await request.body()
        assert request.headers["file_offset"] == "0"
        assert int(about["file_length"]) == len(content)
        good = jpeg_size(content) if about["file_type"] == "image/jpeg" else mp4_boxes(content)[0] == "ftyp"
        assert good, about
        return {"h": f"4::{about['file_type']}"}

    def _create(self, body: dict[str, Any]) -> Any:
        if not re.fullmatch(r"[a-z0-9_]{1,512}", body["name"]):
            raise _invalid("Invalid template name")
        if body["name"] in self.templates:
            raise _invalid("Message template already exists", error_subcode=2388024)
        assert body["category"] in ("UTILITY", "MARKETING", "AUTHENTICATION")
        for part in body["components"]:
            if part["type"] == "BODY":
                self._check_body(part)
            elif part["type"] == "HEADER" and part["format"] in ("IMAGE", "VIDEO"):
                (handle,) = part["example"]["header_handle"]
                wanted = {"IMAGE": "4::image/jpeg", "VIDEO": "4::video/mp4"}[part["format"]]
                if handle != wanted:
                    raise _invalid("Invalid media handle")
        self.templates[body["name"]] = {**body, "id": str(len(self.templates) + 1), "status": "PENDING"}
        return {"id": self.templates[body["name"]]["id"], "status": "PENDING", "category": body["category"]}

    @staticmethod
    def _check_body(part: dict[str, Any]) -> None:
        text = part["text"]
        numbers = [int(number) for number in _NUMBERED.findall(text)]
        words = len(_NUMBERED.sub(" ", text).split())
        edges = re.match(r"\W*\{\{\d+\}\}", text) or re.search(r"\{\{\d+\}\}\W*$", text)
        if len(text) > 1024 or edges or re.search(r"\}\}\s*\{\{", text) or "\n\n\n" in text:
            raise _invalid("Invalid template body", error_subcode=2388299)
        if numbers != list(range(1, len(numbers) + 1)) or words < 2 * len(numbers) + 1:
            raise _invalid("Too many variables for the message length", error_subcode=2388293)
        (example,) = part["example"]["body_text"]
        if len(example) != len(numbers):
            raise _invalid("Missing sample values", error_subcode=2388043)

    # ------------------------------------------------------------ mensagens

    async def _receive(self, request: Request) -> Any:
        fields, files = read_form(request.headers["content-type"], await request.body())
        name, mime, content = files["file"]
        assert fields == {"messaging_product": "whatsapp", "type": mime}, (fields, name)
        most = {"image/jpeg": 5 * 1024**2, "video/mp4": 16 * 1024**2}.get(mime)
        if most is None or len(content) > most:
            raise Refused(400, 131053, "(#131053) Media upload error")
        if mime == "image/jpeg" and not jpeg_size(content):
            raise Refused(400, 131053, "(#131053) Media upload error")
        if mime == "video/mp4":
            boxes = mp4_boxes(content)
            assert boxes.index("moov") < boxes.index("mdat")
        number = str(900_000 + len(self.media))
        self.media[number] = (mime, content)
        return {"id": number}

    def _message(self, body: dict[str, Any]) -> Any:
        assert body["messaging_product"] == "whatsapp"
        assert body["recipient_type"] == "individual"
        to, kind = body["to"], body["type"]
        if not re.fullmatch(r"[1-9]\d{7,14}", to):
            raise _invalid("Invalid recipient number")
        content = body[kind]
        if kind == "text":
            assert 1 <= len(content["body"]) <= 4096
        elif kind in ("image", "video"):
            self._check_media(kind, content)
            assert len(content.get("caption", "")) <= 1024
        elif kind == "template":
            self._check_template(content)
        else:
            raise Refused(400, 131051, "Unsupported message type")
        number = f"wamid.{len(self.messages) + 1:06d}"
        message = {"id": number, "at": time.time(), **body}
        self.messages.append(message)
        # Fora da janela de 24 horas, a recusa só é contada depois, por um aviso que este sistema não recebe.
        if kind == "template" or to in self.talking:
            self.delivered.append(message)
        return {
            "messaging_product": "whatsapp", "contacts": [{"input": to, "wa_id": to}],
            "messages": [{"id": number, "message_status": "accepted"}],
        }  # fmt: skip

    def _check_media(self, kind: str, content: dict[str, Any]) -> None:
        if content["id"] not in self.media:
            raise Refused(400, 131009, "(#131009) Parameter value is not valid")
        assert self.media[content["id"]][0].startswith(kind)

    def _check_template(self, content: dict[str, Any]) -> None:
        known = self.templates.get(content["name"])
        if known is None or known["language"] != content["language"]["code"]:
            raise Refused(404, 132001, "(#132001) Template name does not exist in the translation")
        if known["status"] != "APPROVED":
            raise Refused(400, 132015, "(#132015) Template is paused")
        parts = {part["type"]: part["parameters"] for part in content["components"]}
        for part in known["components"]:
            given = parts.pop(part["type"].lower(), [])
            if part["type"] == "HEADER":
                (media,) = given
                assert media["type"] == part["format"].lower()
                self._check_media(media["type"], media[media["type"]])
                continue
            if len(given) != len(_NUMBERED.findall(part["text"])):
                raise Refused(400, 132000, "(#132000) Number of parameters does not match the expected number")
            for value in given:
                if re.search(r"[\n\t]| {5,}", value["text"]) or not value["text"]:
                    raise Refused(400, 132018, "(#132018) There's an issue with the parameters in your template")
            whole = _NUMBERED.sub(lambda m, values=given: values[int(m[1]) - 1]["text"], part["text"])
            if len(whole) > 1024:
                raise Refused(400, 132005, "(#132005) Translated text too long")
        assert not parts, f"partes que o modelo não tem: {json.dumps(parts)}"
