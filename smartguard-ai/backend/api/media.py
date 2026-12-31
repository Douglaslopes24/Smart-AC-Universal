"""Entrega de vídeos e fotos guardados no disco."""

from pathlib import PurePosixPath
from urllib.parse import quote

from fastapi import Response
from fastapi.responses import FileResponse

from backend.api.errors import not_found
from backend.core.config import Settings


def send_file(
    settings: Settings, path: PurePosixPath, media_type: str, *, download: str | None = None, seconds: int = 86_400
) -> Response:
    """Em produção quem envia é o nginx, que faz isso sem ocupar a API. ``path`` é relativo à pasta de dados."""
    if not (settings.data_dir / path).is_file():
        raise not_found("Arquivo")
    headers = {"Cache-Control": f"private, max-age={seconds}"}
    if download:
        plain = download.encode("ascii", "ignore").decode().replace('"', "") or "video"
        headers["Content-Disposition"] = f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(download)}"
    if settings.environment == "production":
        return Response(
            media_type=media_type, headers={**headers, "X-Accel-Redirect": f"/_media/{quote(str(path))}"}
        )
    return FileResponse(settings.data_dir / path, media_type=media_type, headers=headers)
