"""A foto do momento, tirada da gravação que ainda está em andamento.

O vídeo de um acontecimento só fica pronto quando o momento inteiro termina, quase um minuto depois. A foto não pode
esperar tanto: é ela que mostra, na lista e na mensagem de alerta, o que está acontecendo agora.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import timedelta
from pathlib import Path

from backend.core.bus import EventBus
from backend.database.models import Clip
from backend.database.session import Database
from backend.recorder import index, mpegts
from backend.recorder.clips import photograph
from backend.recorder.files import AFTERWARDS, clip_folder

logger = logging.getLogger(__name__)

# O gravador pode receber o instante um pouco depois da análise: espera por ele antes de desistir.
_WAITS = (0.0, 0.4, 0.6, 1.0, 1.5)
# Pedidos à espera. Em uma avalanche, perde-se a foto adiantada, e nunca a do vídeo.
_MOST_WAITING = 200


class Glance:
    """``open_files`` diz onde estão os pedaços abertos de uma câmera. ``live`` tira uma foto da câmera agora."""

    def __init__(
        self,
        db: Database,
        bus: EventBus,
        data_dir: Path,
        open_files: Callable[[uuid.UUID], list[Path]],
        live: Callable[[uuid.UUID], Awaitable[bytes | None]],
    ) -> None:
        self.db = db
        self.bus = bus
        self.data_dir = data_dir
        self.open_files = open_files
        self.live = live
        self._wanted: asyncio.Queue[uuid.UUID] = asyncio.Queue(_MOST_WAITING)

    def want(self, clip_id: str) -> None:
        with suppress(asyncio.QueueFull, ValueError):
            self._wanted.put_nowait(uuid.UUID(clip_id))

    async def run(self) -> None:
        while True:
            clip_id = await self._wanted.get()
            try:
                await self.look(clip_id)
            except Exception as exc:
                # A foto definitiva sai junto com o vídeo.
                logger.warning("A foto adiantada não foi feita: %s", exc)

    async def look(self, clip_id: uuid.UUID) -> bool:
        async with self.db.session() as session:
            clip = await session.get(Clip, clip_id)
        if clip is None or clip.camera_id is None or clip.status != "waiting" or clip.kind == "export":
            return False
        folder = self.data_dir / clip_folder(clip.id, clip.created_at)
        folder.mkdir(parents=True, exist_ok=True)
        if not await self._from_recording(clip, folder) and not await self._from_camera(clip, folder):
            return False
        data = {"id": clip.id, "camera_id": clip.camera_id, "kind": clip.kind, "status": clip.status, "photo": True}
        await self.bus.publish("recording.clip", data)
        return True

    async def _from_recording(self, clip: Clip, folder: Path) -> bool:
        for wait in _WAITS:
            await asyncio.sleep(wait)
            found = await self._find(clip)
            # O pedaço pode ser concluído, e mudar de lugar, entre ser achado e ser lido.
            if found is not None:
                file, offset = found
                if await photograph(file, folder, offset, indexed=False):
                    (folder / AFTERWARDS).unlink(missing_ok=True)
                    return True
        return False

    async def _find(self, clip: Clip) -> tuple[Path, float] | None:
        """O arquivo que tem o instante do acontecimento, e a posição dele lá dentro."""
        assert clip.camera_id is not None
        moment = clip.occurred_at.timestamp()
        for file in self.open_files(clip.camera_id):
            with suppress(OSError):
                period = await asyncio.to_thread(mpegts.period, file, moment)
                if period and period[0] <= moment <= period[1]:
                    return file, moment - period[0]
        near = timedelta(seconds=1)
        async with self.db.session() as session:
            segments = await index.between(
                session, clip.camera_id, clip.occurred_at - near, clip.occurred_at + near
            )
        for segment in segments:
            if segment.started_at <= clip.occurred_at <= segment.ended_at:
                return self.data_dir / segment.path, (clip.occurred_at - segment.started_at).total_seconds()
        return None

    async def _from_camera(self, clip: Clip, folder: Path) -> bool:
        """Sem gravação do instante, serve a imagem de agora: melhor atrasada do que nenhuma."""
        assert clip.camera_id is not None
        image = await self.live(clip.camera_id)
        if not image:
            return False
        source = folder / f"{uuid.uuid4().hex}.jpg"
        source.write_bytes(image)
        try:
            # Quem estava em cena já pode ter mudado de lugar: não serve para apontar ninguém.
            (folder / AFTERWARDS).touch()
            return await photograph(source, folder, 0)
        finally:
            source.unlink(missing_ok=True)
