"""A foto e o vídeo como vão para o celular: menores, e com quem interessa em destaque."""

import asyncio
import json
import logging
import shutil
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime
from pathlib import Path

from backend.cameras.media import CameraUnreachableError
from backend.core.process import ProcessTimeoutError, run
from backend.database.models import BehaviorEvent, Clip, ObjectTrack
from backend.notifications.delivery import Video
from backend.recorder import moments
from backend.recorder.files import AFTERWARDS, SAME_MOMENT, clip_folder
from backend.tracking.files import photo_path

logger = logging.getLogger(__name__)

_WIDTH = 1280
# O que o WhatsApp aceita é 16 MB. Uma folga, porque o tamanho final de um vídeo é uma previsão.
_VIDEO_BYTES = 14 * 1024**2
# Um acontecimento longo é enviado do começo. O vídeo inteiro fica no painel.
_BEFORE, LONGEST = 15.0, 120.0
_KEEP_SECONDS = 3600
# A pasta temporária fica na memória do servidor.
_MOST_BYTES = 120 * 1024**2
_COLORS = {"critical": "0xE5484D", "suspect": "0xE8833A", "attention": "0xE2B53E", "info": "0x5B8DEF"}
# A partir de quantas vezes vale mostrar a pessoa ampliada. Mais do que três só borra.
_WORTH, _MOST_ZOOM = 1.5, 3.0
# Diz onde está, na gravação de uma câmera, a imagem de um instante: o arquivo e a posição dentro dele.
type Find = Callable[[uuid.UUID, datetime], Awaitable[tuple[Path, float] | None]]


class MediaDesk:
    """Prepara os arquivos em uma pasta temporária, uma vez para todos os destinatários."""

    def __init__(self, data_dir: Path, work: Path, find: Find) -> None:
        self.data_dir = data_dir
        self.work = work
        self.find = find
        self._making: dict[str, asyncio.Lock] = {}

    def folder(self, clip: Clip) -> Path:
        return self.data_dir / clip_folder(clip.id, clip.created_at)

    async def scene(self, event: BehaviorEvent, clip: Clip | None) -> Path | None:
        """A câmera inteira no instante do acontecimento, com quem interessa marcado e ampliado.

        Nula enquanto a imagem não chegou ao disco.
        """
        picture = await self._moment(event, clip)
        if picture is None:
            return None
        name = f"{event.id}-{picture.stat().st_mtime_ns}.jpg"
        return await self._once(name, lambda path: self._mark(picture, path, event.box, event.level))

    async def around(
        self, event: BehaviorEvent, clip: Clip | None, track: ObjectTrack | None,
        live: Callable[[], Awaitable[Path | None]],
    ) -> Path | None:  # fmt: skip
        """Sem gravação do instante: o lugar perto dele ou agora, e em um canto quem foi visto."""
        alone = self.data_dir / photo_path(track.id, track.camera_id, track.started_at) if track else None
        if alone is not None and not alone.exists():
            alone = None
        place = self.folder(clip) / "photo.jpg" if clip else None
        if place is None or not place.exists():
            place = await live()
        if place is None:
            return alone
        # De outro instante: não aponta ninguém.
        name = f"{event.id}-{place.stat().st_mtime_ns}-other.jpg"
        return await self._once(name, lambda path: self._mark(place, path, None, event.level, alone)) or alone

    async def _moment(self, event: BehaviorEvent, clip: Clip | None) -> Path | None:
        """A imagem sem marcas. O vídeo pode ser dividido com outro acontecimento, e a foto dele é daquela hora."""
        at, name = event.occurred_at, f"{event.id}-scene.jpg"
        if clip is not None:
            folder = self.folder(clip)
            if abs(at - clip.occurred_at) <= SAME_MOMENT:
                photo = folder / "photo.jpg"
                if photo.exists() and not (folder / AFTERWARDS).exists():
                    return photo
            elif clip.status == "ready" and not clip.missing_ms:
                offset = (at - clip.started_at).total_seconds()
                return await self._once(name, lambda path: _still(folder / "video.mp4", path, offset))
        # O vídeo do acontecimento demora quase um minuto, mas este instante já pode estar na gravação.
        found = await self.find(event.camera_id, at) if event.camera_id else None
        if found is None:
            return None
        return await self._once(name, lambda path: _still(found[0], path, found[1], indexed=False))

    async def live(self, name: str, take: Callable[[], Awaitable[bytes]]) -> Path | None:
        """Uma foto de agora, direto da câmera. ``name`` muda a cada vez que ela precisa ser nova."""

        async def save(path: Path) -> bool:
            await asyncio.to_thread(path.write_bytes, await take())
            return True

        try:
            return await self._once(f"{name}.jpg", save)
        except CameraUnreachableError:
            return None

    async def _once(self, name: str, make: Callable[[Path], Awaitable[bool]]) -> Path | None:
        """O mesmo arquivo serve a todos. Quem chega junto espera o primeiro terminar."""
        target = self.work / name
        async with self._making.setdefault(name, asyncio.Lock()):
            if not target.exists():
                self.work.mkdir(parents=True, exist_ok=True)
                partial = self.work / f".{uuid.uuid4().hex}{target.suffix}"
                try:
                    if await make(partial):
                        partial.replace(target)
                except ProcessTimeoutError as exc:
                    logger.warning("A mídia do alerta não ficou pronta: %s", exc)
                finally:
                    partial.unlink(missing_ok=True)
        return target if target.exists() else None

    async def _mark(
        self, scene: Path, target: Path, box: Sequence[float] | None, level: str, alone: Path | None = None
    ) -> bool:
        """``alone`` é uma foto só da pessoa, que vai para um canto da imagem."""
        size, other = await _size(scene), await _size(alone) if alone else None
        if size is None:
            return False
        color = _COLORS[level]
        pictures, steps = [scene], marked(size, box, color)
        if alone and other:
            pictures, steps = [scene, alone], beside(size, other, color)
        sources = [part for picture in pictures for part in ("-i", str(picture))]
        code, _, err = await _ffmpeg(
            *sources, "-filter_complex", steps, "-frames:v", "1", "-q:v", "4", str(target), seconds=20
        )
        if code != 0:
            logger.warning("A foto do alerta não pôde ser preparada: %s", err.strip())
            return False
        return True

    async def video(self, event: BehaviorEvent, clip: Clip) -> Video | None:
        folder = self.folder(clip)
        source = folder / "video.mp4"
        skip = max(0.0, (event.occurred_at - clip.started_at).total_seconds() - _BEFORE)
        length = min(LONGEST, (clip.duration_ms or 0) / 1000 - skip)
        if length <= 0 or not source.exists():
            return None
        self.tidy()
        name = f"{clip.id}-{round(skip)}"
        video = await self._once(f"{name}.mp4", lambda path: self._shrink(source, path, skip, length))
        if video is None:
            return None
        # A capa que aparece antes de o vídeo ser baixado.
        thumb = await self._once(f"{name}.jpg", lambda path: _cover(folder / "thumb.jpg", path))
        info = await _probe(video)
        if info is None:
            return None
        width, height, seconds = info
        return Video(video, thumb, seconds, width, height)

    async def _shrink(self, source: Path, target: Path, skip: float, length: float) -> bool:
        """H.264 sem quadros B, que todo celular e os dois aplicativos abrem."""
        rate = min(1_800_000, round(_VIDEO_BYTES * 8 / length * 0.9))
        width = _WIDTH if rate > 900_000 else 854
        code, _, err = await _ffmpeg(
            "-ss", f"{skip:.3f}", "-i", str(source), "-t", f"{length:.3f}",
            "-map", "0:v:0", "-map", "0:a:0?", "-vf", f"scale='min({width},iw)':-2,fps='min(15,source_fps)'",
            "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "main", "-bf", "0", "-pix_fmt", "yuv420p",
            "-crf", "27", "-maxrate", str(rate), "-bufsize", str(rate), "-g", "45", "-threads", "2",
            "-c:a", "aac", "-b:a", "48k", "-ac", "1", "-map_metadata", "-1", "-movflags", "+faststart", str(target),
            seconds=60 + length * 4,
        )  # fmt: skip
        if code != 0:
            logger.warning("O vídeo do alerta não pôde ser preparado: %s", err.strip())
            return False
        return True

    def clear(self) -> None:
        shutil.rmtree(self.work, ignore_errors=True)

    def tidy(self) -> None:
        """Apaga o que já foi enviado, e antes disso o mais antigo, se a pasta cresceu demais."""
        limit, total = time.time() - _KEEP_SECONDS, 0
        files = [(file.stat().st_mtime, file.stat().st_size, file) for file in self.work.glob("*")]
        for changed, size, file in sorted(files, reverse=True):
            total += size
            if changed < limit or total > _MOST_BYTES:
                file.unlink(missing_ok=True)
                self._making.pop(file.name, None)


def _fit(size: tuple[int, int]) -> tuple[int, int, int]:
    """Largura, altura e espessura do contorno na imagem que vai para o celular."""
    width, height = size
    wide = min(_WIDTH, width) // 2 * 2
    return wide, round(height * wide / width / 2) * 2, max(2, round(wide / 400))


def _enlarge(zoom: float, across: int, down: int, line: int, color: str) -> str:
    return (
        f"scale={across * zoom:.0f}:{down * zoom:.0f}:flags=lanczos,"
        f"pad=iw+{2 * line}:ih+{2 * line}:{line}:{line}:{color}"
    )


def beside(size: tuple[int, int], alone: tuple[int, int], color: str) -> str:
    """Os passos do FFmpeg para pôr a foto de quem foi visto no canto de uma imagem do lugar."""
    wide, tall, line = _fit(size)
    zoom = min(_MOST_ZOOM, 0.56 * tall / alone[1], 0.36 * wide / alone[0])
    return (
        f"[0]scale={wide}:{tall}[place];[1]{_enlarge(zoom, *alone, line, color)}[person];"
        f"[place][person]overlay=W-w-{2 * line}:H-h-{2 * line}"
    )


def marked(size: tuple[int, int], box: Sequence[float] | None, color: str) -> str:
    """Os passos do FFmpeg: um contorno em quem interessa e, se aparece pequeno, ele ampliado em um canto."""
    width, height = size
    wide, tall, line = _fit(size)
    shrink = f"scale={wide}:{tall}"
    if not box:
        return shrink
    x, y, w, h = (value * side for value, side in zip(box, (wide, tall) * 2, strict=True))
    outline = f"{shrink},drawbox={x:.0f}:{y:.0f}:{max(w, 8):.0f}:{max(h, 8):.0f}:{color}:{line}"

    # O recorte sai da imagem original, que pode ter bem mais detalhe do que a que vai na mensagem.
    left, top, right, bottom = (
        min(max(round((value + margin) * side), 0), side)
        for value, margin, side in (
            (box[0], -0.12 * box[3] * height / width, width), (box[1], -0.12 * box[3], height),
            (box[0] + box[2], 0.12 * box[3] * height / width, width), (box[1] + box[3], 0.12 * box[3], height),
        )
    )  # fmt: skip
    across, down = max(right - left, 8), max(bottom - top, 8)
    left, top = min(left, width - across), min(top, height - down)
    # Quantas vezes o tamanho original.
    zoom = min(_MOST_ZOOM, 0.56 * tall / down, 0.36 * wide / across)
    if zoom * width / wide < _WORTH:
        return outline
    gap = 2 * line
    # No canto mais longe da pessoa, para não cobrir o que ela faz.
    at_x = f"W-w-{gap}" if x + w / 2 < wide / 2 else gap
    at_y = f"H-h-{gap}" if y + h / 2 < tall / 2 else gap
    return (
        f"split[a][b];[b]crop={across}:{down}:{left}:{top},{_enlarge(zoom, across, down, line, color)}[zoom];"
        f"[a]{outline}[all];[all][zoom]overlay={at_x}:{at_y}"
    )


async def _ffmpeg(*args: str, seconds: float) -> tuple[int, bytes, str]:
    # Um alerta não pode tirar processador da gravação.
    return await run(
        "nice", "-n", "10", "ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y", *args, seconds=seconds
    )


async def _still(video: Path, target: Path, at: float, *, indexed: bool = True) -> bool:
    """Em um pedaço da gravação, sem índice, é preciso passar por todas as imagens até o instante."""
    source = ("-i", str(video))
    for start in moments.starts(at):
        steps = ("-ss", start, *source) if indexed else (*source, "-ss", start)
        code, _, _ = await _ffmpeg(*steps, "-frames:v", "1", "-q:v", "3", str(target), seconds=30)
        if code != 0 or await asyncio.to_thread(target.exists):
            return code == 0
    return False


async def _cover(source: Path, target: Path) -> bool:
    fit = "scale=320:320:force_original_aspect_ratio=decrease:force_divisible_by=2"
    code, _, _ = await _ffmpeg("-i", str(source), "-vf", fit, "-q:v", "5", str(target), seconds=20)
    return code == 0


async def _probe(path: Path) -> tuple[int, int, float] | None:
    _, out, _ = await run(
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-of", "json",
        "-show_entries", "stream=width,height:format=duration", str(path), seconds=20,
    )  # fmt: skip
    data = json.loads(out or b"{}")
    try:
        stream = data["streams"][0]
        width, height = int(stream["width"]), int(stream["height"])
        seconds = float(data.get("format", {}).get("duration") or 0)
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    # Um arquivo estragado ainda é reconhecido pelo nome, mas não tem tamanho.
    return (width, height, seconds) if width and height else None


async def _size(image: Path) -> tuple[int, int] | None:
    found = await _probe(image)
    return found[:2] if found else None
