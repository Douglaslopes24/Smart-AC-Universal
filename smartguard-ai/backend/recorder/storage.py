"""Espaço em disco: apaga o que venceu, abre lugar para o novo e avisa antes de faltar."""

import asyncio
import logging
import re
import shutil
import uuid
from collections.abc import Collection, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import psutil
from redis.asyncio import Redis
from sqlalchemy import delete, func, or_, select, text, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.bus import EventBus, dumps
from backend.core.clock import utcnow
from backend.database.models import Camera, Clip, Recording, RecordingLock, StoragePurge
from backend.database.session import Database
from backend.recorder.files import CLIPS, RECORDINGS, Segment, clip_folder
from backend.recorder.policy import Policy, RecordingSettings
from backend.recorder.state import STORAGE_KEY

logger = logging.getLogger(__name__)

_BATCH = 500
# Mesmo com o disco cheio por outros motivos, a última hora de cada câmera nunca é apagada para abrir espaço.
_ALWAYS_KEEP = timedelta(hours=1)
_PURGE_AFTER = timedelta(seconds=30)
# Folga aberta a cada limpeza, em pontos percentuais. Evita apagar um arquivo por vez no limite exato.
_SLACK = 1
_GIB = 1024**3
_PURGEABLE = re.compile(rf"{RECORDINGS}/[0-9a-f-]{{36}}|{CLIPS}/\d{{4}}-\d{{2}}-\d{{2}}/[0-9a-f-]{{36}}")

# Pedido especial de limpeza: tudo o que está no disco e não pertence a nenhuma câmera nem clipe do cadastro.
LOST = "lost"
PURGE_REQUESTED = "storage.purge"

# Pedaço que nem um trecho protegido nem um clipe em preparo estejam usando.
_FREE = """
    NOT EXISTS (
        SELECT 1 FROM recording_locks l WHERE l.camera_id = r.camera_id
        AND l.started_at < r.started_at + r.duration_ms * interval '1 millisecond' AND l.ended_at > r.started_at
    ) AND NOT EXISTS (
        SELECT 1 FROM clips c WHERE c.camera_id = r.camera_id AND c.status IN ('waiting', 'processing')
        AND c.started_at < r.started_at + r.duration_ms * interval '1 millisecond' AND c.ended_at > r.started_at
    )
"""
_EXPIRED = text(f"""
    SELECT r.camera_id, r.started_at, r.duration_ms, r.size FROM recordings r
    WHERE r.camera_id = :camera_id AND r.started_at < :before AND {_FREE}
    ORDER BY r.started_at LIMIT {_BATCH} FOR UPDATE SKIP LOCKED
""")  # noqa: S608  só constantes
_OLDEST = text(f"""
    SELECT r.camera_id, r.started_at, r.duration_ms, r.size FROM recordings r
    WHERE r.started_at < :before AND {_FREE}
    ORDER BY r.started_at LIMIT {_BATCH} FOR UPDATE SKIP LOCKED
""")  # noqa: S608


class ProtectedError(RuntimeError):
    pass


def purgeable(data_dir: Path, path: str) -> Path | None:
    """Pasta que a limpeza pode apagar inteira: só a de uma câmera ou a de um clipe, e nunca um atalho."""
    if not _PURGEABLE.fullmatch(path):
        return None
    folder = data_dir / path
    return None if folder.is_symlink() or folder.parent.is_symlink() else folder


def _folders(data_dir: Path) -> list[str]:
    """Pastas de câmera e de clipe que existem no disco."""
    paths = [*(data_dir / RECORDINGS).glob("*"), *(data_dir / CLIPS).glob("*/*")]
    names = [path.relative_to(data_dir).as_posix() for path in paths if path.is_dir()]
    return sorted(name for name in names if purgeable(data_dir, name))


def _weigh(folder: Path) -> int:
    return sum(file.stat().st_size for file in folder.rglob("*") if file.is_file())


async def release(session: AsyncSession, camera_ids: Sequence[uuid.UUID]) -> None:
    """Antes de excluir câmeras: recusa se houver trecho protegido e encomenda a limpeza das pastas delas."""
    locked = await session.scalar(
        select(Camera.name)
        .join(RecordingLock, RecordingLock.camera_id == Camera.id)
        .where(Camera.id.in_(camera_ids))
        .limit(1)
    )
    if locked:
        raise ProtectedError(f"{locked} tem gravação protegida. Libere os trechos em Gravações antes de excluir.")
    session.add_all(StoragePurge(path=f"{RECORDINGS}/{camera_id}") for camera_id in camera_ids)


@dataclass(slots=True)
class Disk:
    total: int
    used: int
    free: int

    @property
    def capacity(self) -> int:
        """O que os programas podem usar. O sistema de arquivos reserva uma parte para o administrador."""
        return self.used + self.free

    @property
    def percent(self) -> float:
        return round(self.used / self.capacity * 100, 1) if self.capacity else 0.0

    @property
    def reserve(self) -> int:
        """Abaixo desta sobra a gravação para, antes que o banco de dados fique sem espaço."""
        return min(_GIB, self.total // 100)


def measure(path: Path) -> Disk:
    usage = psutil.disk_usage(str(path))
    return Disk(usage.total, usage.used, usage.free)


@dataclass(slots=True)
class Storage:
    """Situação do disco. ``code`` diz o motivo do aviso."""

    level: str = "ok"
    code: str | None = None
    percent: float = 0
    total: int = 0
    used: int = 0
    free: int = 0
    # ``None`` até a primeira contagem: zero quereria dizer que não há nada gravado.
    recordings: int | None = None
    clips: int | None = None
    per_day: int | None = None
    fits_days: float | None = None
    cameras: list[dict[str, Any]] = field(default_factory=list)
    # Gravações que não pertencem a nenhuma câmera do cadastro: sobram de uma instalação anterior.
    lost: dict[str, Any] | None = None


class StorageKeeper:
    def __init__(self, db: Database, redis: Redis, bus: EventBus, data_dir: Path) -> None:
        self.db = db
        self.redis = redis
        self.bus = bus
        self.data_dir = data_dir
        self.now = Storage()
        self.stopped = False
        self._recycled_at: datetime | None = None
        self._weights: dict[str, int] = {}

    # ------------------------------------------------------------ apagar

    async def _discard(self, query: Any, params: Mapping[str, Any], enough: int | None = None) -> tuple[int, int]:
        """Apaga um lote do disco e do índice. Devolve quantos pedaços e quantos bytes."""
        async with self.db.session() as session:
            rows, freed, chosen = (await session.execute(query, params)).all(), 0, []
            for row in rows:
                if enough is not None and freed >= enough:
                    break
                chosen.append(Segment(*row))
                freed += row.size
            if chosen:
                await asyncio.to_thread(self._unlink, chosen)
                key = tuple_(Recording.camera_id, Recording.started_at, Recording.duration_ms)
                await session.execute(
                    delete(Recording).where(key.in_([(s.camera_id, s.started_at, s.duration_ms) for s in chosen]))
                )
        return len(chosen), freed

    def _unlink(self, segments: Iterable[Segment]) -> None:
        # Só mexe em pastas antigas: a da hora atual pode estar recebendo um arquivo neste instante.
        settled, folders = utcnow() - timedelta(hours=2), set()
        for segment in segments:
            path = self.data_dir / segment.path
            path.unlink(missing_ok=True)
            if segment.ended_at < settled:
                folders.add(path.parent)
        for folder in folders:
            with suppress(OSError):  # ainda tem arquivos dentro
                folder.rmdir()
                folder.parent.rmdir()

    async def expire(self, policies: Mapping[uuid.UUID, Policy]) -> int:
        """Apaga as gravações que passaram do prazo de cada câmera."""
        removed, now = 0, utcnow()
        for camera_id, policy in policies.items():
            while True:
                count, _ = await self._discard(_EXPIRED, {"camera_id": camera_id, "before": now - policy.keep})
                removed += count
                if count < _BATCH:
                    break
        return removed

    async def expire_clips(self, settings: RecordingSettings) -> int:
        """Clipes seguem o prazo geral, salvo quando têm data própria. Os protegidos ficam."""
        now = utcnow()
        limit = func.coalesce(Clip.expires_at, Clip.created_at + timedelta(days=settings.clip_retention_days))
        query = select(Clip).where(~Clip.protected, Clip.status.in_(("ready", "failed")), limit < now).limit(200)
        async with self.db.session() as session:
            clips = list(await session.scalars(query.with_for_update(skip_locked=True)))
            for clip in clips:
                session.add(StoragePurge(path=str(clip_folder(clip.id, clip.created_at))))
                await session.delete(clip)
        if clips:
            logger.info("%d clipes vencidos foram apagados", len(clips))
        return len(clips)

    async def purge(self) -> int:
        """Apaga as pastas do que foi excluído no painel. Devolve quantos pedidos atendeu."""
        # O prazo deixa a captura de uma câmera recém-excluída fechar o último pedaço antes da limpeza.
        ready = or_(StoragePurge.requested_at < utcnow() - _PURGE_AFTER, StoragePurge.path == LOST)
        async with self.db.session() as session:
            rows = list(await session.scalars(select(StoragePurge).where(ready).with_for_update(skip_locked=True)))
            for row in rows:
                paths = await self._find_lost() if row.path == LOST else [row.path]
                for path in paths:
                    await self._purge(path)
                if row.path == LOST:
                    logger.info("%d pastas sem câmera nem clipe no cadastro foram apagadas", len(paths))
                await session.delete(row)
        return len(rows)

    async def _purge(self, path: str) -> None:
        folder = purgeable(self.data_dir, path)
        if folder is None:
            logger.error("Limpeza recusada: %s não é uma pasta de gravação", path)
        elif folder.is_dir():
            await asyncio.to_thread(shutil.rmtree, folder)
            if path.startswith(CLIPS):
                with suppress(OSError):
                    folder.parent.rmdir()

    async def _find_lost(self) -> list[str]:
        # O disco vem antes do banco: a pasta de uma câmera nova só aparece depois do cadastro dela.
        folders = await asyncio.to_thread(_folders, self.data_dir)
        async with self.db.session() as session:
            known = {f"{RECORDINGS}/{camera_id}" for camera_id in await session.scalars(select(Camera.id))}
            clips = await session.execute(select(Clip.id, Clip.created_at))
            known |= {str(clip_folder(clip_id, at)) for clip_id, at in clips}
            known |= set(await session.scalars(select(StoragePurge.path)))
        return [folder for folder in folders if folder not in known]

    async def _measure_lost(self) -> dict[str, Any] | None:
        lost = await self._find_lost()
        # Estas pastas não mudam mais: basta medir cada uma na primeira vez.
        self._weights = {
            path: self._weights.get(path) or await asyncio.to_thread(_weigh, self.data_dir / path) for path in lost
        }
        return {"folders": len(lost), "bytes": sum(self._weights.values())} if lost else None

    # ------------------------------------------------------------ vigiar

    async def guard(self, settings: RecordingSettings) -> None:
        """Mantém o disco abaixo do limite apagando o que há de mais antigo entre todas as câmeras."""
        disk = await asyncio.to_thread(measure, self.data_dir)
        exhausted = False
        if disk.percent >= settings.limit_percent:
            need = disk.used - round(disk.capacity * (settings.limit_percent - _SLACK) / 100)
            before, count, freed = utcnow() - _ALWAYS_KEEP, 0, 0
            while freed < need:
                removed, size = await self._discard(_OLDEST, {"before": before}, need - freed)
                if not removed:
                    exhausted = True
                    break
                count, freed = count + removed, freed + size
            if count:
                self._recycled_at = utcnow()
                logger.info("Disco no limite: %d trechos antigos apagados, %.1f GB livres", count, freed / 1e9)
            disk = await asyncio.to_thread(measure, self.data_dir)
        # Volta a gravar só com uma folga maior, para não ligar e desligar sem parar.
        self.stopped = disk.free < disk.reserve * (2 if self.stopped else 1)
        recycling = self._recycled_at is not None and utcnow() - self._recycled_at < timedelta(hours=24)
        if self.stopped:
            level, code = "critical", "stopped"
        elif exhausted and disk.percent >= settings.limit_percent:
            level, code = "critical", "full"
        elif recycling:
            level, code = "attention", "recycling"
        elif disk.percent >= settings.warn_percent:
            level, code = "attention", "filling"
        else:
            level, code = "ok", None
        await self._announce(level, code, disk)

    async def _announce(self, level: str, code: str | None, disk: Disk) -> None:
        state, changed = self.now, (level, code) != (self.now.level, self.now.code)
        state.level, state.code = level, code
        state.percent, state.total, state.used, state.free = disk.percent, disk.total, disk.used, disk.free
        await self.publish()
        if changed:
            messages = {
                "stopped": "O disco está cheio e a gravação parou",
                "full": "O disco está cheio e não há gravação antiga que possa ser apagada",
                "recycling": "O disco chegou ao limite e as gravações mais antigas são apagadas antes do prazo",
                "filling": "O disco das gravações está enchendo",
            }
            log = {"critical": logger.critical, "attention": logger.warning}.get(level, logger.info)
            log("%s (%s%% usado)", messages.get(code or "", "O disco das gravações voltou ao normal"), disk.percent)
            await self.bus.publish("system.storage", {"level": level, "code": code, "percent": disk.percent})

    async def publish(self) -> None:
        state = {name: getattr(self.now, name) for name in Storage.__slots__}
        await self.redis.set(STORAGE_KEY, dumps({**state, "checked_at": utcnow()}), ex=120)

    async def count(self, settings: RecordingSettings, active: Collection[uuid.UUID]) -> None:
        """Quanto cada câmera ocupa e quantos dias cabem no disco no ritmo da última hora.

        ``active`` são as câmeras que gravam o tempo todo: só elas fazem o disco encher.
        """
        recent = Recording.started_at > utcnow() - timedelta(hours=1)
        async with self.db.session() as session:
            rows = (
                await session.execute(
                    select(
                        Recording.camera_id, func.sum(Recording.size), func.min(Recording.started_at),
                        func.max(Recording.started_at), func.sum(Recording.size).filter(recent),
                        func.sum(Recording.duration_ms).filter(recent),
                    ).group_by(Recording.camera_id)
                )
            ).all()  # fmt: skip
            cameras = [{"id": i, "bytes": int(b), "oldest": o, "newest": n} for i, b, o, n, *_ in rows]
            pace = sum(int(size) / int(ms) for i, *_, size, ms in rows if i in active and ms)
            clips = await session.scalar(
                select(func.coalesce(func.sum(Clip.size), 0)).where(Clip.status == "ready")
            )
        state, disk = self.now, await asyncio.to_thread(measure, self.data_dir)
        state.cameras, state.clips = cameras, int(clips or 0)
        state.recordings = sum(camera["bytes"] for camera in cameras)
        state.per_day = round(pace * 86_400_000) or None
        state.lost = await self._measure_lost()
        others = max(0, disk.used - state.recordings)
        # Os vídeos salvos entram em "outros": não são apagados para dar lugar à gravação contínua.
        room = disk.capacity * settings.limit_percent / 100 - others
        state.fits_days = round(max(0.0, room) / state.per_day, 1) if state.per_day else None
        await self.publish()
