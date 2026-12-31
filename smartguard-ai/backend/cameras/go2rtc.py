"""Cliente da API interna do go2rtc, a única peça que conecta nas câmeras."""

import re
from dataclasses import dataclass, field
from typing import Any

import httpx


class VideoHubError(RuntimeError):
    """A central de vídeo não respondeu."""


class CameraUnreachableError(RuntimeError):
    """A câmera não entregou vídeo. ``code`` permite reagir ao motivo e a mensagem já vem para a tela."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


_REASONS: tuple[tuple[str, str, str], ...] = (
    (r"wrong user/pass|401|unauthorized", "credentials", "Usuário ou senha incorretos."),
    (r"no such host|server misbehaving", "host", "Nome não encontrado na rede. Use o IP da câmera."),
    (
        r"connection refused",
        "refused",
        "O equipamento recusou a conexão. Confira a porta e se o RTSP está ligado nele.",
    ),
    (
        r"no route to host|network is unreachable|host is down",
        "route",
        "Nenhum equipamento neste endereço. Confira o IP e se ele está ligado.",
    ),
    (r"timeout|deadline exceeded", "timeout", "Sem resposta. Confira o IP e se o equipamento está ligado."),
    (
        r"wrong response on DESCRIBE|404|not found",
        "path",
        "O equipamento respondeu, mas este endereço de vídeo não existe nele.",
    ),
    (r"codecs? not match", "codec", "O equipamento respondeu, mas sem um vídeo que o sistema consiga ler."),
    (
        r"\bEOF\b|reset by peer|broken pipe",
        "closed",
        "O equipamento encerrou a conexão. Ele pode ter atingido o limite de acessos.",
    ),
)


def explain(text: str) -> CameraUnreachableError:
    for pattern, code, message in _REASONS:
        if re.search(pattern, text, re.IGNORECASE):
            return CameraUnreachableError(code, message)
    return CameraUnreachableError("unknown", "Não foi possível abrir o vídeo desta câmera.")


@dataclass(slots=True)
class StreamState:
    """Retrato de um stream: se há conexão com a câmera agora e quantos bytes já chegaram."""

    connected: bool
    bytes_received: int = 0
    producer_id: int | None = None
    consumers: int = 0
    video: dict[str, Any] = field(default_factory=dict)
    audio: str | None = None


def _describe(raw: dict[str, Any]) -> StreamState:
    state = StreamState(connected=False, consumers=len(raw.get("consumers") or []))
    for producer in raw.get("producers") or []:
        if "id" not in producer:
            continue
        state.connected = True
        state.producer_id = producer["id"]
        state.bytes_received += producer.get("bytes_recv", 0)
        for receiver in producer.get("receivers") or []:
            codec = receiver.get("codec", {})
            if codec.get("codec_type") == "video":
                state.video = codec
            elif codec.get("codec_type") == "audio":
                state.audio = codec.get("codec_name")
    return state


class Go2rtc:
    def __init__(self, base_url: str, http: httpx.AsyncClient | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.http = http or httpx.AsyncClient(timeout=5)

    async def close(self) -> None:
        await self.http.aclose()

    async def _request(
        self, method: str, params: dict[str, str] | None = None, seconds: float = 5
    ) -> httpx.Response:
        try:
            return await self.http.request(method, f"{self.base_url}/api/streams", params=params, timeout=seconds)
        except httpx.TimeoutException as exc:
            raise CameraUnreachableError(
                "timeout", "Sem resposta. Confira o IP e se o equipamento está ligado."
            ) from exc
        except httpx.HTTPError as exc:
            raise VideoHubError("A central de vídeo não está respondendo.") from exc

    async def streams(self) -> dict[str, StreamState]:
        response = await self._request("GET")
        if response.status_code != 200:
            raise VideoHubError("A central de vídeo respondeu com erro.")
        return {name: _describe(raw) for name, raw in response.json().items()}

    async def put(self, name: str, url: str) -> None:
        """Cadastra ou troca um stream, só em memória. A senha nunca vai para um arquivo do go2rtc."""
        # "backchannel=0": sem áudio de volta, que ocupa uma conexão e trava alguns modelos.
        source = f"{url}#backchannel=0" if url.startswith("rtsp") else url
        response = await self._request("PATCH", {"name": name, "src": source})
        if response.status_code != 200:
            raise VideoHubError("A central de vídeo recusou este endereço.")

    async def delete(self, name: str) -> None:
        # O código de resposta não serve aqui: o go2rtc remove e ainda assim devolve 400 (arquivo só de leitura).
        await self._request("DELETE", {"src": name})

    async def probe(self, name: str, seconds: float = 15) -> StreamState:
        """Conecta na câmera por um instante e devolve o que ela oferece."""
        response = await self._request("GET", {"src": name, "video": "all", "audio": "all"}, seconds)
        if response.status_code == 404:
            raise VideoHubError("Stream não cadastrado na central de vídeo.")
        if response.status_code != 200:
            raise explain(response.text)
        state = _describe(response.json())
        if not state.video:
            raise explain("codecs not match")
        return state
