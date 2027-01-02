"""Onde ficam as fotos das passagens.

tracks/<AAAA-MM-DD>/<câmera>/<identificador>.jpg   (data em UTC)
"""

import uuid
from datetime import datetime
from pathlib import PurePosixPath

TRACKS = "tracks"


def photo_path(track_id: uuid.UUID, camera_id: uuid.UUID, started_at: datetime) -> PurePosixPath:
    """Caminho a partir da pasta de dados."""
    return PurePosixPath(TRACKS, f"{started_at:%Y-%m-%d}", str(camera_id), f"{track_id}.jpg")
