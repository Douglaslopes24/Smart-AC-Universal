"""Regras do cadastro de câmeras, gravadores e ambientes."""

import uuid
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.cameras import urls
from backend.cameras.sources import Kind, camera_url
from backend.core.config import Settings
from backend.core.crypto import SecretUnreadableError, decrypt, encrypt
from backend.core.hosts import InvalidAddressError
from backend.database.models import Camera, Environment

# Nome do serviço de simulação no Docker Compose.
SIMULATOR_HOST = "simulador"


class FieldError(ValueError):
    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


def says_simulator(manufacturer: str | None) -> bool:
    """O gravador simulado se identifica como tal. O que vem dele precisa levar o selo."""
    return (manufacturer or "").strip().lower() == "simulador"


def seal(value: str) -> str | None:
    return encrypt(value, "camera") if value else None


def visible_url(camera: Camera, kind: Kind) -> str | None:
    """Endereço salvo, sem usuário e senha, para mostrar no formulário."""
    stored = camera.main_url_encrypted if kind == "main" else camera.sub_url_encrypted
    if not stored:
        return None
    try:
        return urls.display(decrypt(stored, "camera"))
    except SecretUnreadableError:
        return None


def apply_source(
    camera: Camera,
    *,
    main_url: str | None = None,
    sub_url: str | None = None,
    username: str | None = None,
    password: str | None = None,
) -> None:
    """Grava os endereços informados. ``None`` mantém o que está salvo; texto vazio apaga.

    O formulário mostra o endereço com a senha escondida. Se ele voltar igual, nada muda.
    """
    for kind, value in (("main", main_url), ("sub", sub_url)):
        if value is None or (value and value == visible_url(camera, kind)):  # type: ignore[arg-type]
            continue
        field = f"{kind}_url"
        if not value.strip():
            if kind == "main":
                raise FieldError(field, "Informe o endereço do vídeo.")
            camera.sub_url_encrypted = None
            continue
        if urls.MASK in value:
            raise FieldError(field, "Digite o endereço completo, com a senha no lugar dos pontos.")
        try:
            clean, user, secret = urls.parse(value)
        except InvalidAddressError as exc:
            raise FieldError(field, str(exc)) from exc
        setattr(camera, f"{field}_encrypted", seal(clean))
        # Credenciais coladas junto com o endereço vão para os campos próprios.
        if user and not username:
            username = user
        if secret and not password:
            password = secret
        if kind == "main":
            camera.is_simulation = camera.is_simulation or urls.host_of(clean) == SIMULATOR_HOST
    if username is not None:
        camera.username = username.strip()
    if password is not None:
        camera.password_encrypted = seal(password)


def test_urls(camera: Camera | None, body: dict[str, Any]) -> dict[Kind, str]:
    """Endereços completos para o teste de conexão, usando a senha salva quando ela não foi digitada."""
    draft = Camera(username="", streams={})
    if camera is not None:
        draft.main_url_encrypted, draft.sub_url_encrypted = camera.main_url_encrypted, camera.sub_url_encrypted
        draft.username, draft.password_encrypted = camera.username, camera.password_encrypted
    apply_source(draft, **{key: body.get(key) for key in ("main_url", "sub_url", "username", "password")})
    found: dict[Kind, str] = {}
    for kind in ("main", "sub"):
        if url := camera_url(draft, kind):  # type: ignore[arg-type]
            found[kind] = url  # type: ignore[index]
    if "main" not in found:
        raise FieldError("main_url", "Informe o endereço do vídeo.")
    return found


async def next_position(session: AsyncSession, model: type[Camera] | type[Environment]) -> int:
    return (await session.scalar(select(func.coalesce(func.max(model.position), -1)))) + 1


async def check_environment(session: AsyncSession, environment_id: uuid.UUID | None) -> None:
    if environment_id is not None and await session.get(Environment, environment_id) is None:
        raise FieldError("environment_id", "Este ambiente não existe mais.")


class DiscoveryUnavailableError(RuntimeError):
    pass


async def ask_discovery(settings: Settings, path: str, body: dict[str, Any], seconds: float) -> dict[str, Any]:
    """Consulta o serviço ``discovery``. Erros previstos voltam como ``{"code", "message"}``."""
    transport = httpx.AsyncHTTPTransport(uds=str(settings.discovery_socket))
    async with httpx.AsyncClient(transport=transport, base_url="http://discovery", timeout=seconds) as client:
        try:
            response = await client.post(path, json=body)
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise DiscoveryUnavailableError("O serviço de busca na rede não está respondendo.") from exc
