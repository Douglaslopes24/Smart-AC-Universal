"""Conversa com a WhatsApp Business Cloud API, a oficial da Meta.

O WhatsApp só entrega uma mensagem livre a quem escreveu para o número nas últimas 24 horas. Fora disso, é preciso
usar um modelo de mensagem que a Meta aprovou. Os modelos deste sistema estão aqui, e são usados sozinhos depois de
aprovados. A Meta só conta se a mensagem foi entregue a quem tem um endereço público na internet, e este servidor
não tem: o que se sabe é que o WhatsApp aceitou a mensagem.
"""

import asyncio
import logging
import mimetypes
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import httpx

from backend.core.config import Settings
from backend.notifications.delivery import DeliveryError, Outgoing, Sent, size_of
from backend.notifications.message import Text, parameters, whatsapp

logger = logging.getLogger(__name__)

KEY = "whatsapp"
PURPOSE = "whatsapp"
OFFICIAL = Settings.model_fields["whatsapp_url"].default

MAX_TEXT, MAX_CAPTION = 4096, 1024
MAX_PHOTO, MAX_VIDEO = 5 * 1024**2, 16 * 1024**2
LANGUAGE = "pt_BR"
_MOST_FILES = 200

NO_CONTACT = "Sem contato com o WhatsApp. Confira a internet do servidor."
REFUSED = "O WhatsApp recusou o token. Ele venceu, foi apagado ou não tem permissão para este número."

Kind = Literal["photo", "video", "text"]


@dataclass(frozen=True, slots=True)
class Template:
    """Uma mensagem que precisa da aprovação da Meta. Os números entre chaves são preenchidos em cada envio."""

    name: str
    label: str
    body: str
    example: tuple[str, ...]
    header: Literal["IMAGE", "VIDEO"] | None = None


TEMPLATES: dict[Kind, Template] = {
    "photo": Template(
        "smartguard_alerta_foto_v1", "Alerta com foto",
        "*ALERTA SMARTGUARD AI*\n\n{{1}}\n\nOnde: {{2}}\nQuando: {{3}}\nO que houve: {{4}}\nRisco: {{5}}\n\n"
        "Abra o painel do seu sistema de segurança para ver o vídeo e dizer se aconteceu de verdade.",
        ("Possível tentativa de invasão", "Entrada principal", "02:34",
         "Uma pessoa passou por “Muro” do lado A para o lado B.", "91/100, crítico"),
        "IMAGE",
    ),
    "video": Template(
        "smartguard_alerta_video_v1", "Vídeo do alerta",
        "*VÍDEO DO ALERTA SMARTGUARD AI*\n\nAcontecimento: {{1}}\nOnde: {{2}}\nQuando: {{3}}\n\n"
        "Abra o painel do seu sistema de segurança para ver a gravação completa.",
        ("Cruzamento de perímetro: Muro", "Entrada principal", "02:34"),
        "VIDEO",
    ),
    "text": Template(
        "smartguard_aviso_v1", "Aviso sem foto",
        "*AVISO SMARTGUARD AI*\n\nAcontecimento: {{1}}\nDetalhes: {{2}}\n\n"
        "Esta é uma mensagem automática do sistema de segurança do seu imóvel.",
        ("Uma câmera está sem imagem", "Câmera: Entrada principal. Desde: 02:34."),
    ),
}  # fmt: skip


class TokenRefusedError(DeliveryError):
    def __init__(self, text: str = REFUSED) -> None:
        super().__init__(text, about="channel")


class TemplateRefusedError(DeliveryError):
    """O modelo foi pausado, apagado ou mudado do lado da Meta. Vale conferir a lista e tentar de outro jeito."""

    def __init__(self) -> None:
        super().__init__("A Meta não aceitou o modelo de mensagem.", retry=True, after=5)


class WhatsAppError(Exception):
    """A resposta de erro, como veio."""

    def __init__(self, status: int, error: Mapping[str, Any]) -> None:
        self.status = status
        self.code = int(error.get("code") or 0)
        self.subcode = int(error.get("error_subcode") or 0)
        data = error.get("error_data") or {}
        details = data.get("details") if isinstance(data, dict) else None
        self.text = str(error.get("error_user_msg") or details or error.get("message") or "sem explicação")
        self.transient = bool(error.get("is_transient"))
        super().__init__(f"{status}/{self.code}: {self.text}")


_LATER = frozenset({1, 2, 4, 80007, 130429, 131000, 131016, 131048, 131057, 131064, 133016, 135000})
_CREDENTIALS = frozenset({3, 10, 190, 131005, *range(200, 300)})
_TEMPLATE = frozenset({132000, 132001, 132005, 132007, 132008, 132012, 132015, 132016, 132068, 132069})
_MEDIA = frozenset({131051, 131052, 131053})
_ACCOUNT = {
    368: "A Meta bloqueou esta conta por desrespeitar as regras do WhatsApp.",
    130497: "Esta conta do WhatsApp não pode enviar para números deste país.",
    131031: "A conta do WhatsApp está bloqueada. Veja o motivo no painel da Meta.",
    131037: "O nome do número ainda não foi aprovado pela Meta.",
    131042: "Falta uma forma de pagamento válida na conta do WhatsApp Business.",
    131045: "O número ainda não foi registrado na API do WhatsApp.",
    133010: "O número ainda não foi registrado na API do WhatsApp.",
}
_RECIPIENT = {
    130472: "O WhatsApp não entrega esta mensagem a este número, por um teste dele mesmo.",
    131021: "O número de quem recebe é o mesmo de quem envia.",
    131026: "Este número não recebe mensagens: não tem WhatsApp, ou está com uma versão antiga.",
    131030: "Enquanto a conta é de testes, só recebem os números cadastrados no painel da Meta.",
    131047: "Passaram 24 horas desde que esta pessoa escreveu para o número. Só um modelo aprovado chega a ela.",
    131049: "O WhatsApp segurou a mensagem para não enviar demais a esta pessoa.",
    131050: "Esta pessoa pediu ao WhatsApp para não receber mensagens deste número.",
}


def explained(error: WhatsAppError) -> DeliveryError:
    """De quem é o problema e se adianta repetir."""
    code = error.code
    if code in _CREDENTIALS or error.status == 401:
        return TokenRefusedError()
    if code == 100 and error.subcode == 33:
        return TokenRefusedError(
            "O WhatsApp não encontra este número ou esta conta, ou o token não tem acesso a eles."
        )
    if text := _ACCOUNT.get(code):
        return DeliveryError(text, about="channel")
    if text := _RECIPIENT.get(code):
        return DeliveryError(text, about="recipient")
    if code in _TEMPLATE:
        return TemplateRefusedError()
    if code == 131056:
        text = "O WhatsApp pediu para esperar: muitas mensagens seguidas para este número."
        return DeliveryError(text, about="recipient", retry=True, after=30)
    if code in _LATER or error.transient or error.status == 429:
        return DeliveryError("O WhatsApp pediu para esperar.", about="channel", retry=True, after=30)
    if error.status >= 500:
        return DeliveryError("O WhatsApp está com problemas.", about="channel", retry=True)
    return DeliveryError(f"O WhatsApp recusou a mensagem: {error.text[:200]}")


@dataclass(frozen=True, slots=True)
class Account:
    # Os dois números que o painel da Meta mostra, e não o de telefone.
    phone_id: str
    account_id: str
    token: str


class WhatsAppBusiness:
    def __init__(self, account: Account, base_url: str, http: httpx.AsyncClient) -> None:
        self._account = account
        self._base = base_url.rstrip("/")
        self._http = http
        self._files: OrderedDict[str, str] = OrderedDict()
        # Modelos que já podem ser usados. Quem conhece a lista é ``templates``.
        self.approved: frozenset[str] = frozenset()

    async def call(self, method: str, path: str, *, seconds: float = 30, **options: Any) -> Any:
        headers = {"Authorization": f"Bearer {self._account.token}", **options.pop("headers", {})}
        timeout = httpx.Timeout(seconds, connect=10)
        response = await self._http.request(
            method, f"{self._base}/{path}", headers=headers, timeout=timeout, **options
        )
        try:
            answer = response.json()
        except ValueError:
            answer = {}
        if response.is_success and isinstance(answer, dict) and "error" not in answer:
            return answer
        error = answer.get("error") if isinstance(answer, dict) else None
        raise WhatsAppError(response.status_code, error if isinstance(error, dict) else {})

    async def _ask(self, method: str, path: str, **options: Any) -> Any:
        try:
            return await self.call(method, path, **options)
        except WhatsAppError as exc:
            raise explained(exc) from exc
        except httpx.HTTPError as exc:
            raise _lost(exc) from None

    # ------------------------------------------------------------ conta

    async def number(self) -> dict[str, Any]:
        """De que telefone saem as mensagens."""
        fields = "display_phone_number,verified_name,quality_rating"
        found = await self._ask("GET", self._account.phone_id, params={"fields": fields})
        return {
            "phone": found.get("display_phone_number"), "name": found.get("verified_name"),
            "quality": found.get("quality_rating"),
        }  # fmt: skip

    async def about_token(self) -> tuple[str | None, datetime | None]:
        """O aplicativo a que o token pertence, e quando ele vence. Nenhuma das respostas é essencial."""
        try:
            params = {"input_token": self._account.token}
            data = (await self.call("GET", "debug_token", params=params)).get("data") or {}
            ends = int(data.get("expires_at") or 0)
            return data.get("app_id"), datetime.fromtimestamp(ends, UTC) if ends else None
        except (WhatsAppError, httpx.HTTPError, ValueError, TypeError) as exc:
            logger.info("A validade do token não pôde ser lida: %s", type(exc).__name__)
            return None, None

    async def templates(self) -> dict[str, dict[str, Any]]:
        """A situação de cada modelo nosso que existe na conta, pelo nome."""
        names, found, after = {template.name for template in TEMPLATES.values()}, {}, None
        for _ in range(10):
            params = {"fields": "name,status,language,rejected_reason", "limit": 100, "after": after}
            answer = await self._ask(
                "GET", f"{self._account.account_id}/message_templates",
                params={key: value for key, value in params.items() if value is not None},
            )  # fmt: skip
            for item in answer.get("data") or ():
                if item.get("name") in names and item.get("language") == LANGUAGE:
                    found[item["name"]] = {"status": item.get("status"), "reason": item.get("rejected_reason")}
            paging = answer.get("paging") or {}
            after = (paging.get("cursors") or {}).get("after")
            if not after or not paging.get("next"):
                break
        self.approved = frozenset(name for name, item in found.items() if item["status"] == "APPROVED")
        return found

    async def create(self, kind: Kind, app_id: str | None, sample: Path | None) -> str:
        """Pede à Meta a aprovação de um modelo. Devolve a situação dele."""
        template = TEMPLATES[kind]
        components: list[dict[str, Any]] = [
            {"type": "BODY", "text": template.body, "example": {"body_text": [list(template.example)]}}
        ]
        if template.header:
            if not app_id or sample is None:
                raise DeliveryError("Não foi possível descobrir o aplicativo deste token. Crie o modelo à mão.")
            handle = await self._example(app_id, sample)
            header = {"type": "HEADER", "format": template.header, "example": {"header_handle": [handle]}}
            components.insert(0, header)
        body = {"name": template.name, "language": LANGUAGE, "category": "UTILITY", "components": components}
        answer = await self._ask("POST", f"{self._account.account_id}/message_templates", json=body)
        return str(answer.get("status") or "PENDING")

    async def _example(self, app_id: str, sample: Path) -> str:
        """A Meta quer ver um exemplo da foto e do vídeo antes de aprovar."""
        content, mime = await asyncio.to_thread(sample.read_bytes), _mime(sample)
        query = {"file_name": sample.name, "file_length": len(content), "file_type": mime}
        opened = await self._ask("POST", f"{app_id}/uploads", params=query)
        answer = await self._ask(
            "POST", str(opened["id"]), content=content, headers={"file_offset": "0"}, seconds=120
        )
        return str(answer["h"])

    # ------------------------------------------------------------ enviar

    async def send(self, address: str, out: Outgoing) -> Sent:
        kind, media = self._usable("video" if out.video else "photo" if out.photo else "text"), None
        if kind != "text":
            path = out.video.path if out.video else out.photo
            assert path is not None
            try:
                media = await self._upload(path, MAX_VIDEO if out.video else MAX_PHOTO)
            except DeliveryError as exc:
                if out.video or exc.about != "message":
                    raise
                logger.warning("O WhatsApp recusou a foto, e a mensagem vai sem ela: %s", exc)
                kind = self._usable("text")
        message = self._templated(kind, media, out.text) if self.approved else self._free(kind, media, out)
        answer = await self._ask(
            "POST", f"{self._account.phone_id}/messages",
            json={
                "messaging_product": "whatsapp", "recipient_type": "individual", "to": address, **message,
                **({"context": {"message_id": out.reply_to}} if out.reply_to else {}),
            },
        )  # fmt: skip
        try:
            accepted = answer["messages"][0]
            number = str(accepted["id"])
        except (KeyError, IndexError, TypeError):
            raise DeliveryError("O WhatsApp respondeu de um jeito que não entendemos.", retry=True) from None
        if accepted.get("message_status") == "paused":
            raise TemplateRefusedError
        return Sent(number, kind if kind != "text" else None)

    def _free(self, kind: Kind, media: str | None, out: Outgoing) -> dict[str, Any]:
        if kind == "text":
            body = whatsapp(out.text, MAX_TEXT, out.link)
            return {"type": "text", "text": {"body": body, "preview_url": False}}
        name = "image" if kind == "photo" else "video"
        return {"type": name, name: {"id": media, "caption": whatsapp(out.text, MAX_CAPTION, out.link)}}

    def _usable(self, kind: Kind) -> Kind:
        """Enquanto nenhum modelo está aprovado, tudo sai como mensagem livre. Depois, só o que tem modelo."""
        if not self.approved or TEMPLATES[kind].name in self.approved:
            return kind
        if kind == "photo" and TEMPLATES["text"].name in self.approved:
            return "text"
        label = TEMPLATES[kind].label.lower()
        raise DeliveryError(f"O modelo “{label}” ainda não foi aprovado pela Meta.")

    def _templated(self, kind: Kind, media: str | None, text: Text) -> dict[str, Any]:
        template = TEMPLATES[kind]
        components: list[dict[str, Any]] = []
        if template.header:
            name = template.header.lower()
            components.append({"type": "header", "parameters": [{"type": name, name: {"id": media}}]})
        values = [{"type": "text", "text": value} for value in parameters(text, len(template.example))]
        components.append({"type": "body", "parameters": values})
        content = {"name": template.name, "language": {"code": LANGUAGE}, "components": components}
        return {"type": "template", "template": content}

    async def _upload(self, path: Path, most: int) -> str:
        name = str(path)
        if known := self._files.get(name):
            return known
        if size_of(path) > most:
            raise DeliveryError("O arquivo passa do tamanho que o WhatsApp aceita.")
        mime = _mime(path)
        with path.open("rb") as file:
            answer = await self._ask(
                "POST", f"{self._account.phone_id}/media", data={"messaging_product": "whatsapp", "type": mime},
                files={"file": (path.name, file, mime)}, seconds=120,
            )  # fmt: skip
        self._files[name] = str(answer["id"])
        while len(self._files) > _MOST_FILES:
            self._files.popitem(last=False)
        return self._files[name]


def _mime(path: Path) -> str:
    return mimetypes.guess_type(path.name)[0] or "application/octet-stream"


def _lost(error: httpx.HTTPError) -> DeliveryError:
    logger.info("Sem contato com o WhatsApp: %s", type(error).__name__)
    return DeliveryError(NO_CONTACT, about="channel", retry=True)
