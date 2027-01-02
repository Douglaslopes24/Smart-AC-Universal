"""Clipes: vídeos em MP4 separados da gravação contínua, com foto e miniatura.

A tabela ``clips`` é a fila. Um pedido sobrevive a uma queda do gravador e volta a ser feito quando ele retorna.
"""

import asyncio
import hashlib
import json
import logging
import shutil
import uuid
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.bus import EventBus
from backend.core.clock import utcnow
from backend.core.process import ProcessTimeoutError, run
from backend.database.models import Camera, Clip
from backend.database.session import Database
from backend.recorder import index, moments, mpegts
from backend.recorder.files import AFTERWARDS, JOIN, Segment, clip_folder, cover
from backend.recorder.storage import measure

logger = logging.getLogger(__name__)

REQUESTED = "clip.requested"
_ATTEMPTS = 3
# Quem está preparando um clipe renova o registro. Sem renovação, outro assume o trabalho.
_LEASE = timedelta(seconds=90)
_RENEW_SECONDS = 25
# Tempo dado para o último pedaço fechar e entrar no índice. Depois disso, faz com o que houver.
_GRACE = "interval '45 seconds'"

_NEXT = text(f"""
    SELECT c.id FROM clips c
    WHERE c.status = 'waiting' AND c.ended_at <= now()
      AND c.updated_at <= now() - c.attempts * interval '20 seconds'
      AND (
        c.ended_at < now() - {_GRACE}
        OR EXISTS (
            SELECT 1 FROM recordings r WHERE r.camera_id = c.camera_id
            AND r.started_at > c.ended_at - interval '5 minutes'
            AND r.started_at + r.duration_ms * interval '1 millisecond' >= c.ended_at
        )
      )
    ORDER BY c.kind = 'export', c.ended_at LIMIT 1 FOR UPDATE SKIP LOCKED
""")  # noqa: S608  só constantes


class ClipError(RuntimeError):
    """Motivo para mostrar no painel. Não adianta tentar de novo."""


def request(
    session: AsyncSession,
    camera: Camera,
    *,
    kind: str,
    occurred_at: datetime,
    started_at: datetime,
    ended_at: datetime,
    title: str | None = None,
    expires_at: datetime | None = None,
    created_by: uuid.UUID | None = None,
    details: dict[str, Any] | None = None,
) -> Clip:
    """Encomenda um clipe. Quem chama confirma a transação e avisa com ``REQUESTED``."""
    clip = Clip(
        camera_id=camera.id, camera_name=camera.name, is_simulation=camera.is_simulation, kind=kind, title=title,
        occurred_at=occurred_at, started_at=started_at, ended_at=ended_at, expires_at=expires_at,
        created_by=created_by, details=details or {}, status="waiting", protected=False, attempts=0, missing_ms=0,
    )  # fmt: skip
    session.add(clip)
    return clip


@dataclass(frozen=True, slots=True)
class Piece:
    """Parte de um arquivo da gravação que entra no clipe. Tempos em segundos a partir do início do arquivo."""

    segment: Segment
    first: float
    last: float
    # Posição no clipe em que esta parte começa.
    at: float

    @property
    def starts(self) -> datetime:
        return self.segment.started_at + timedelta(seconds=self.first)

    @property
    def ends(self) -> datetime:
        return self.segment.started_at + timedelta(seconds=self.last)


def arrange(segments: list[Segment], start: datetime, end: datetime, data_dir: Path) -> list[Piece]:
    """Escolhe o que entra no clipe. O corte inicial recua até o quadro-chave anterior ao instante pedido."""
    chosen, pieces, position = cover([s for s in segments if s.ended_at > start and s.started_at < end]), [], 0.0
    for number, segment in enumerate(chosen):
        length = segment.duration_ms / 1000
        following = chosen[number + 1].started_at if number + 1 < len(chosen) else None
        last = min(length, (end - segment.started_at).total_seconds())
        if following is not None and abs(following - segment.ended_at) <= JOIN:
            last = (following - segment.started_at).total_seconds()  # emenda exata, sem pulo no relógio
        elif following is not None and following < segment.ended_at:
            last = min(last, (following - segment.started_at).total_seconds())  # dois gravadores ao mesmo tempo
        first = max(0.0, (start - segment.started_at).total_seconds())
        if first:
            first = mpegts.keyframe_before(data_dir / segment.path, first)
        if last <= first:
            continue
        pieces.append(Piece(segment, first, last, position))
        position += last - first
    return pieces


def gaps(pieces: list[Piece], start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """Intervalos pedidos que não têm imagem."""
    found, cursor = [], start
    for piece in pieces:
        if piece.starts > cursor + JOIN:
            found.append((cursor, piece.starts))
        cursor = max(cursor, piece.ends)
    if end > cursor + JOIN:
        found.append((cursor, end))
    return found


def offset_of(pieces: list[Piece], moment: datetime) -> float:
    """Posição do instante dentro do clipe. Se faltou imagem naquele momento, usa a mais próxima."""
    best = min(pieces, key=lambda p: max(p.starts - moment, moment - p.ends, timedelta(0)))
    inside = min(max((moment - best.starts).total_seconds(), 0), best.last - best.first)
    return best.at + inside


def _playlist(pieces: list[Piece], data_dir: Path) -> str:
    """Lista para o FFmpeg. Os pontos de corte usam o relógio de dentro do arquivo."""
    lines = ["ffconcat version 1.0"]
    for piece in pieces:
        path = data_dir / piece.segment.path
        lines.append(f"file 'file:{path}'")
        cut = piece.last < piece.segment.duration_ms / 1000 - 0.001
        if piece.first or cut:
            zero = mpegts.first_time(path)
            if piece.first:
                lines.append(f"inpoint {zero + piece.first:.6f}")
            if cut:
                lines.append(f"outpoint {zero + piece.last:.6f}")
        lines.append(f"duration {piece.last - piece.first:.6f}")
    return "\n".join(lines) + "\n"


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


async def photograph(source: Path, folder: Path, offset: float | None = None, *, indexed: bool = True) -> bool:
    """Guarda em ``folder`` a foto e a miniatura do instante ``offset``, em segundos desde o começo do vídeo.

    Sem ``offset``, a origem já é uma foto: o FFmpeg não sabe pular dentro dela, nem para o começo.
    Um MP4 tem índice. Em um pedaço da gravação, pular direto para o instante cairia no quadro-chave seguinte: é
    preciso passar por todas as imagens até ele.
    """
    names = ("photo.jpg", "thumb.jpg")
    # Trocadas de uma vez: quem está vendo a foto antiga não recebe metade da nova.
    photo, thumb = (folder / f"{uuid.uuid4().hex}.{name}" for name in names)
    skips = [()] if offset is None else [("-ss", start) for start in moments.starts(offset)]
    try:
        for skip in skips:
            jump, walk = (skip, ()) if indexed else ((), skip)
            code, _, err = await run(
                "ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y", *jump, "-i", str(source),
                "-map", "0:v:0", *walk, "-frames:v", "1", "-q:v", "3", str(photo),
                "-map", "0:v:0", *walk, "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "5", str(thumb),
                seconds=60,
            )  # fmt: skip
            if code != 0:
                break
            if photo.exists() and thumb.exists():
                photo.replace(folder / names[0])
                thumb.replace(folder / names[1])
                return True
        logger.warning("Foto do clipe não foi feita: %s", err.strip() or "não há imagem neste instante")
        return False
    finally:
        photo.unlink(missing_ok=True)
        thumb.unlink(missing_ok=True)


class ClipMaker:
    def __init__(self, db: Database, bus: EventBus, data_dir: Path) -> None:
        self.db = db
        self.bus = bus
        self.data_dir = data_dir
        self.wake = asyncio.Event()

    async def work(self) -> None:
        """Faz um clipe da fila, se houver. Chamado em repetição pelo serviço."""
        while (clip := await self._take()) is not None:
            await self._make(clip)

    async def _take(self) -> Clip | None:
        async with self.db.session() as session:
            await session.execute(
                update(Clip)
                .where(Clip.status == "processing", Clip.updated_at < utcnow() - _LEASE)
                .values(status="waiting", updated_at=Clip.updated_at)
            )
            clip_id = await session.scalar(_NEXT)
            if clip_id is None:
                return None
            clip = await session.get_one(Clip, clip_id)
            clip.status, clip.attempts, clip.updated_at = "processing", clip.attempts + 1, utcnow()
        return clip

    async def _make(self, clip: Clip) -> None:
        await self._announce(clip)
        renewing = asyncio.create_task(self._renew(clip.id))
        try:
            values = {**await self._build(clip), "status": "ready", "error": None}
            logger.info("Clipe de %s pronto", clip.camera_name)
        except ClipError as exc:
            values = {"status": "failed", "error": str(exc)}
        except (OSError, RuntimeError, ValueError) as exc:
            logger.warning("Clipe de %s falhou na tentativa %d: %s", clip.camera_name, clip.attempts, exc)
            again = clip.attempts < _ATTEMPTS
            values = {"status": "waiting" if again else "failed", "error": "O vídeo não pôde ser montado."}
        finally:
            renewing.cancel()
        async with self.db.session() as session:
            result = await session.execute(
                update(Clip).where(Clip.id == clip.id).values(**values, updated_at=utcnow())
            )
        if not result.rowcount:  # excluído no painel enquanto era preparado
            await asyncio.to_thread(shutil.rmtree, self._folder(clip), True)
            return
        clip.status = values["status"]
        await self._announce(clip)

    async def _renew(self, clip_id: uuid.UUID) -> None:
        while True:
            await asyncio.sleep(_RENEW_SECONDS)
            with suppress(Exception):
                async with self.db.session() as session:
                    await session.execute(update(Clip).where(Clip.id == clip_id).values(updated_at=utcnow()))

    async def _announce(self, clip: Clip) -> None:
        await self.bus.publish(
            "recording.clip", {"id": clip.id, "camera_id": clip.camera_id, "kind": clip.kind, "status": clip.status}
        )

    def _folder(self, clip: Clip) -> Path:
        return self.data_dir / clip_folder(clip.id, clip.created_at)

    async def _build(self, clip: Clip) -> dict[str, Any]:
        if clip.camera_id is None:
            raise ClipError("A câmera foi excluída antes de o clipe ficar pronto.")
        async with self.db.session() as session:
            segments = await index.between(session, clip.camera_id, clip.started_at, clip.ended_at)
        pieces = await asyncio.to_thread(arrange, segments, clip.started_at, clip.ended_at, self.data_dir)
        if not pieces:
            raise ClipError("Não há gravação neste período.")
        disk = await asyncio.to_thread(measure, self.data_dir)
        if sum(piece.segment.size for piece in pieces) > disk.free - 2 * disk.reserve:
            raise ClipError("Não há espaço no disco para este vídeo.")

        folder = self._folder(clip)
        folder.mkdir(parents=True, exist_ok=True)
        video, partial, listing = folder / "video.mp4", folder / "video.part", folder / "list.txt"
        listing.write_text(await asyncio.to_thread(_playlist, pieces, self.data_dir))
        try:
            await self._remux(clip, pieces, listing, partial)
            info = await self._inspect(partial)
            if await photograph(partial, folder, offset_of(pieces, clip.occurred_at)):
                (folder / AFTERWARDS).unlink(missing_ok=True)
            digest = await asyncio.to_thread(_sha256, partial)
            partial.rename(video)
        finally:
            for leftover in (listing, partial):
                leftover.unlink(missing_ok=True)
        missing = gaps(pieces, clip.started_at, clip.ended_at)
        details = {
            **clip.details, "sha256": digest,
            "requested": {"from": clip.started_at.isoformat(), "to": clip.ended_at.isoformat()},
            "gaps": [{"from": a.isoformat(), "to": b.isoformat()} for a, b in missing[:100]],
        }  # fmt: skip
        return {
            **info, "size": video.stat().st_size, "started_at": pieces[0].starts, "ended_at": pieces[-1].ends,
            "missing_ms": round(sum((b - a).total_seconds() for a, b in missing) * 1000), "details": details,
        }  # fmt: skip

    async def _remux(self, clip: Clip, pieces: list[Piece], listing: Path, target: Path) -> None:
        began = pieces[0].starts
        simulated = "Simulação. " if clip.is_simulation else ""
        # Copia sem recodificar: o clipe tem a mesma qualidade da câmera e custa pouco processamento.
        code, _, err = await run(
            "ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
            "-f", "concat", "-safe", "0", "-i", str(listing),
            "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy",
            "-metadata", f"title={clip.camera_name}{f': {clip.title}' if clip.title else ''}",
            "-metadata", f"creation_time={began:%Y-%m-%dT%H:%M:%S}.{began.microsecond // 1000:03d}Z",
            "-metadata", f"comment={simulated}SmartGuard AI. Início em {began:%Y-%m-%d %H:%M:%S} UTC.",
            *(("-tag:v", "hvc1") if await self._is_hevc(pieces[0]) else ()),
            "-movflags", "+faststart", "-f", "mp4", str(target),
            seconds=60 + len(pieces) * 3,
        )  # fmt: skip
        if code != 0:
            raise RuntimeError(err.strip() or "o FFmpeg não terminou")

    async def _is_hevc(self, piece: Piece) -> bool:
        info = await self._probe(self.data_dir / piece.segment.path)
        return info["codec_name"] == "hevc"

    @staticmethod
    async def _probe(path: Path) -> dict[str, Any]:
        try:
            _, out, err = await run(
                "ffprobe", "-v", "error", "-select_streams", "v:0", "-of", "json",
                "-show_entries", "stream=codec_name,width,height:format=duration", str(path), seconds=30,
            )  # fmt: skip
        except ProcessTimeoutError as exc:
            raise RuntimeError(str(exc)) from exc
        data = json.loads(out or b"{}")
        if not data.get("streams"):
            raise RuntimeError(err.strip() or "vídeo ilegível")
        return {**data["streams"][0], "duration": float(data.get("format", {}).get("duration") or 0)}

    async def _inspect(self, video: Path) -> dict[str, Any]:
        info = await self._probe(video)
        return {
            "codec": info["codec_name"], "width": info["width"], "height": info["height"],
            "duration_ms": round(info["duration"] * 1000),
        }  # fmt: skip
