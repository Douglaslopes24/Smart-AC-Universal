"""Onde está, na gravação, a imagem de um instante. Vale também para o pedaço que ainda está sendo gravado."""

import asyncio
import uuid
from contextlib import suppress
from datetime import datetime, timedelta
from pathlib import Path

from backend.database.session import Database
from backend.recorder import index, mpegts
from backend.recorder.files import open_pieces

_NEAR = timedelta(seconds=1)
# O último quadro vale até o próximo chegar, e um arquivo pode acabar antes disso. Câmera lenta faz um por segundo.
_BACK = (0.05, 0.25, 1.1)


def starts(offset: float) -> list[str]:
    """De onde procurar a imagem de um instante do vídeo. Se dali em diante não há nenhuma, tenta um pouco antes."""
    return [f"{max(0.0, offset - back):.3f}" for back in _BACK]


async def find(db: Database, data_dir: Path, camera_id: uuid.UUID, at: datetime) -> tuple[Path, float] | None:
    """O arquivo que tem o instante, e a posição dele lá dentro, em segundos. Nulo enquanto não chegou ao disco."""
    moment = at.timestamp()
    for file in await asyncio.to_thread(open_pieces, data_dir, camera_id):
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
