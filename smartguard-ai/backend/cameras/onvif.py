"""Cliente ONVIF: o suficiente para identificar o equipamento e descobrir os endereços de vídeo."""

import base64
import hashlib
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from xml.etree.ElementTree import Element, ParseError
from xml.sax.saxutils import escape

import httpx
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

from backend.core.clock import utcnow

NS = {
    "s": "http://www.w3.org/2003/05/soap-envelope",
    "tds": "http://www.onvif.org/ver10/device/wsdl",
    "trt": "http://www.onvif.org/ver10/media/wsdl",
    "tt": "http://www.onvif.org/ver10/schema",
}
_XMLNS = " ".join(f'xmlns:{prefix}="{uri}"' for prefix, uri in NS.items())
COMMON_PORTS = (80, 8000, 8080, 8899, 2020, 5000)
_WSSE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss"
_MAX_RESPONSE = 2_000_000


class OnvifError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(slots=True)
class Profile:
    token: str
    name: str
    source: str
    codec: str = ""
    width: int = 0
    height: int = 0
    fps: float | None = None


@dataclass(slots=True)
class Channel:
    """Uma imagem do equipamento. Câmera comum tem um canal; NVR, um por câmera ligada nele."""

    number: int
    name: str
    main_url: str
    sub_url: str | None = None
    main: dict[str, Any] = field(default_factory=dict)
    sub: dict[str, Any] | None = None


def _text(node: Element | None, path: str) -> str:
    found = node.find(path, NS) if node is not None else None
    return (found.text or "").strip() if found is not None else ""


def _number(text: str) -> float:
    try:
        return float(text)
    except ValueError:
        return 0


class OnvifClient:
    def __init__(self, host: str, port: int, username: str = "", password: str = "", path: str = "") -> None:
        self.host = host
        netloc = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
        self.device_url = f"http://{netloc}{path or '/onvif/device_service'}"
        self.media_url = ""
        self.username = username
        self.password = password
        self._offset = timedelta()
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(8, connect=4), verify=False)  # noqa: S501
        # Sem verificar o certificado: câmeras usam certificados próprios e a rede é local.

    async def close(self) -> None:
        await self._http.aclose()

    def _security(self) -> str:
        """Usuário e resumo da senha (WS-UsernameToken). O horário acompanha o relógio do equipamento."""
        if not self.username:
            return ""
        nonce = secrets.token_bytes(16)
        created = (utcnow() + self._offset).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        digest = base64.b64encode(
            hashlib.sha1(nonce + created.encode() + self.password.encode()).digest()  # noqa: S324  exigido pelo ONVIF
        ).decode()
        return (
            f'<s:Header><Security s:mustUnderstand="1" xmlns="{_WSSE}-wssecurity-secext-1.0.xsd"><UsernameToken>'
            f"<Username>{escape(self.username)}</Username>"
            f'<Password Type="{_WSSE}-username-token-profile-1.0#PasswordDigest">{digest}</Password>'
            f'<Nonce EncodingType="{_WSSE}-soap-message-security-1.0#Base64Binary">'
            f"{base64.b64encode(nonce).decode()}</Nonce>"
            f'<Created xmlns="{_WSSE}-wssecurity-utility-1.0.xsd">{created}</Created>'
            "</UsernameToken></Security></s:Header>"
        )

    async def _call(self, url: str, body: str, *, secured: bool = True) -> Element:
        envelope = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f"<s:Envelope {_XMLNS}>"
            f"{self._security() if secured else ''}<s:Body>{body}</s:Body></s:Envelope>"
        )
        headers = {"Content-Type": "application/soap+xml; charset=utf-8"}
        try:
            response = await self._http.post(url, content=envelope, headers=headers)
            if response.status_code == 401 and self.username:
                digest = httpx.DigestAuth(self.username, self.password)
                response = await self._http.post(url, content=envelope, headers=headers, auth=digest)
        except httpx.TimeoutException as exc:
            raise OnvifError("timeout", "O equipamento não respondeu a tempo.") from exc
        except httpx.HTTPError as exc:
            raise OnvifError("refused", "O equipamento não aceitou a conexão nesta porta.") from exc
        if response.status_code == 401:
            raise OnvifError("credentials", "Usuário ou senha incorretos.")
        if len(response.content) > _MAX_RESPONSE:
            raise OnvifError("protocol", "A resposta do equipamento não é ONVIF.")
        try:
            root = fromstring(response.content)
        except (ParseError, DefusedXmlException, ValueError) as exc:
            raise OnvifError("protocol", "A resposta do equipamento não é ONVIF.") from exc
        content = root.find("s:Body", NS)
        if content is None or not len(content):
            raise OnvifError("protocol", "A resposta do equipamento não é ONVIF.")
        if content[0].tag == f"{{{NS['s']}}}Fault":
            detail = "".join(content[0].itertext()).lower()
            if any(word in detail for word in ("notauthorized", "not authorized", "unauthorized", "authority")):
                raise OnvifError("credentials", "Usuário ou senha incorretos.")
            raise OnvifError("fault", "O equipamento recusou a consulta.")
        return content[0]

    def _local(self, url: str) -> str:
        """Usa sempre o IP pelo qual chegamos: muitos equipamentos informam um endereço interno errado."""
        parts = urlsplit(url)
        host = f"[{self.host}]" if ":" in self.host else self.host
        netloc = f"{host}:{parts.port}" if parts.port else host
        return urlunsplit((parts.scheme or "http", netloc, parts.path, parts.query, ""))

    async def connect(self) -> None:
        """Acerta o relógio (a senha é rejeitada com horário diferente) e localiza o serviço de mídia."""
        try:
            answer = await self._call(self.device_url, "<tds:GetSystemDateAndTime/>", secured=False)
            utc = answer.find(".//tt:UTCDateTime", NS)
            if utc is not None:
                device_time = datetime(
                    *(int(_text(utc, f"tt:Date/tt:{p}")) for p in ("Year", "Month", "Day")),  # type: ignore[arg-type]
                    *(int(_text(utc, f"tt:Time/tt:{p}")) for p in ("Hour", "Minute", "Second")),
                    tzinfo=utcnow().tzinfo,
                )
                self._offset = device_time - utcnow()
        except (ValueError, OnvifError) as exc:
            if isinstance(exc, OnvifError) and exc.code in ("timeout", "refused", "protocol"):
                raise
        answer = await self._call(
            self.device_url, "<tds:GetCapabilities><tds:Category>All</tds:Category></tds:GetCapabilities>"
        )
        media = _text(answer, ".//tt:Media/tt:XAddr")
        self.media_url = self._local(media) if media else self.device_url.replace("device_service", "media_service")

    async def identity(self) -> dict[str, str]:
        answer = await self._call(self.device_url, "<tds:GetDeviceInformation/>")
        return {
            "manufacturer": _text(answer, "tds:Manufacturer")[:80],
            "model": _text(answer, "tds:Model")[:80],
            "firmware": _text(answer, "tds:FirmwareVersion")[:80],
        }

    async def profiles(self) -> list[Profile]:
        answer = await self._call(self.media_url, "<trt:GetProfiles/>")
        found = []
        for node in answer.findall("trt:Profiles", NS):
            encoder = node.find("tt:VideoEncoderConfiguration", NS)
            if encoder is None or not node.get("token"):
                continue
            found.append(
                Profile(
                    token=node.get("token", ""),
                    name=_text(node, "tt:Name"),
                    source=_text(node, "tt:VideoSourceConfiguration/tt:SourceToken") or "1",
                    codec=_text(encoder, "tt:Encoding").lower(),
                    width=int(_number(_text(encoder, "tt:Resolution/tt:Width"))),
                    height=int(_number(_text(encoder, "tt:Resolution/tt:Height"))),
                    fps=_number(_text(encoder, "tt:RateControl/tt:FrameRateLimit")) or None,
                )
            )
        return found

    async def stream_url(self, token: str) -> str:
        answer = await self._call(
            self.media_url,
            "<trt:GetStreamUri><trt:StreamSetup><tt:Stream>RTP-Unicast</tt:Stream>"
            "<tt:Transport><tt:Protocol>RTSP</tt:Protocol></tt:Transport></trt:StreamSetup>"
            f"<trt:ProfileToken>{escape(token)}</trt:ProfileToken></trt:GetStreamUri>",
        )
        url = _text(answer, ".//tt:Uri")
        if not url:
            raise OnvifError("fault", "O equipamento não informou o endereço do vídeo.")
        return self._local(url)

    async def channels(self) -> list[Channel]:
        """Junta os perfis de cada imagem: o de maior resolução vira principal e o mais leve, secundário."""
        groups: dict[str, list[Profile]] = {}
        for profile in await self.profiles():
            if profile.codec != "jpeg":
                groups.setdefault(profile.source, []).append(profile)
        result = []
        for number, profiles in enumerate(groups.values(), 1):
            profiles.sort(key=lambda p: p.width * p.height, reverse=True)
            main = profiles[0]
            lighter = [p for p in profiles[1:] if p.width * p.height < main.width * main.height]
            # O mais leve que ainda serve para a análise de imagem.
            sub = next((p for p in reversed(lighter) if p.width >= 320), lighter[-1] if lighter else None)
            result.append(
                Channel(
                    number=number,
                    name=main.name,
                    main_url=await self.stream_url(main.token),
                    sub_url=await self.stream_url(sub.token) if sub else None,
                    main=_facts(main),
                    sub=_facts(sub) if sub else None,
                )
            )
        return result


def _facts(profile: Profile) -> dict[str, Any]:
    return {"codec": profile.codec, "width": profile.width, "height": profile.height, "fps": profile.fps}


async def inspect(host: str, ports: list[int], username: str, password: str, path: str = "") -> dict[str, Any]:
    """Identifica o equipamento e lista os canais, tentando as portas indicadas em ordem."""
    last = OnvifError("refused", "Este equipamento não respondeu como ONVIF em nenhuma porta conhecida.")
    for port in ports:
        client = OnvifClient(host, port, username, password, path)
        try:
            await client.connect()
            identity = await client.identity()
            channels = await client.channels()
            if not channels:
                raise OnvifError("fault", "O equipamento não oferece nenhum vídeo por ONVIF.")
            return {**identity, "port": port, "channels": channels}
        except OnvifError as exc:
            if exc.code == "credentials":
                raise
            last = exc if exc.code != "refused" or len(ports) == 1 else last
        finally:
            await client.close()
    raise last
