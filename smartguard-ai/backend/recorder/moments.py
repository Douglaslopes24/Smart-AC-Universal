"""Onde está, na gravação, a imagem de um instante. Vale também para o pedaço que ainda está sendo gravado."""

import asyncio
import uuid
from contextlib import suppress
from datetime import datetime, timedelta
from pathlib import Path

from backend.database.session import Database
from backend.recorder import index, mpegts
from backend.recorder.files import OPEN, RECORDINGS

_NEAR = timedelta(seconds=1)


def opened(data_dir: Path, camera_id: uuid.UUID) -> list[Path]:
    """O que está sendo gravado agora, do mais novo para o mais antigo."""
    files = (data_dir / RECORDINGS / OPEN).glob(f"*/{camera_id}/*.ts")
    return sorted(files, key=lambda file: file.name, reverse=True)


async def find(db: Database, data_dir: Path, camera_id: uuid.UUID, at: datetime) -> tuple[Path, float] | None:
    """O arquivo que tem o instante, e a posição dele lá dentro, em segundos. Nulo enquanto não chegou ao disco."""
    moment = at.timestamp()
    for file in await asyncio.to_thread(opened, data_dir, camera_id):
        # O pedaço pode ser concluído, e mudar de lugar, entre ser achado e ser lido.
        with suppress(OSError):
            period = await asyncio.to_thread(mpegts.period, file, moment)
            if period and period[0] <= moment <= period[1]:
                return file, moment - period[0]
    async with db.session() as session:
        segments = await index.between(session, camera_id, at - _NEAR, at + _NEAR)
    for segment in segments:
        if segment.started_at <= at <= segment.ended_at:
            return data_dir / segment.path, (at - segment.started_at).total_seconds()
    return None
