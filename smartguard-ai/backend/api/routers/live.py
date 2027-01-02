"""Autorização do vídeo ao vivo. O proxy pergunta aqui antes de ligar o navegador à central de vídeo."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response

from backend.api.deps import DbSession, resolve_principal
from backend.api.errors import ApiError
from backend.api.websocket import origin_allowed
from backend.auth.permissions import Permission
from backend.cameras.sources import best_source, camera_sources
from backend.core.crypto import SecretUnreadableError
from backend.database.models import Camera

router = APIRouter(prefix="/api/v1/live", tags=["ao vivo"])


@router.get("/authorize/{camera_id}/{stream}", status_code=204)
async def authorize(
    camera_id: UUID, stream: Literal["main", "sub"], request: Request, response: Response, session: DbSession
) -> None:
    """Devolve no cabeçalho o nome interno do stream. Sem ele, o proxy não abre a conexão."""
    principal = await resolve_principal(request, session)
    if principal is None or principal.user.must_change_password:
        raise ApiError(401, "unauthenticated", "Entre na sua conta para continuar.")
    if not principal.can(Permission.LIVE_VIEW) or not origin_allowed(request):
        raise ApiError(403, "forbidden", "Seu perfil não tem permissão para isso.")
    camera = await session.get(Camera, camera_id)
    # O nginx só entende 401 e 403 nesta consulta; qualquer outro código viraria erro 500.
    if camera is None or not camera.enabled:
        raise ApiError(403, "forbidden", "Câmera indisponível.")
    try:
        response.headers["X-Stream"] = best_source(camera_sources(camera), stream).name
    except (KeyError, SecretUnreadableError) as exc:
        raise ApiError(403, "forbidden", "Câmera indisponível.") from exc
