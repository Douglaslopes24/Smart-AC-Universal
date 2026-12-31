"""Captura contínua: um FFmpeg por câmera, copiando o vídeo sem recodificar em pedaços de cerca de 10 segundos."""

import asyncio
import fcntl
import logging
import os
import re
import shutil
import signal
import time
import uuid
from collections import deque
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.core.clock import utcnow
from backend.core.ids import uuid7
from backend.recorder import mpegts
from backend.recorder.files import OPEN, RECORDINGS, Segment, from_seconds

logger = logging.getLogger(__name__)

SEGMENT_SECONDS = 10
RETRY_SECONDS = (2, 5, 10, 20, 30)
# De quanto em quanto tempo confere se o arquivo aberto continua crescendo.
CHECK_SECONDS = 20
STOP_SECONDS = 8
# Um FFmpeg que funcionou por este tempo não carrega as falhas anteriores.
_HEALTHY_SECONDS = 60
_MAX_SEGMENT_SECONDS = 3600
# Em algumas conexões o FFmpeg entrega o primeiro quadro sem horário, e ele iria para o arquivo com horário zero.
# O quadro não pode ser descartado, porque os seguintes dependem dele: recebe o horário do próximo menos 1/30 s.
FIRST_FRAME_TIME = "setts=pts='if(eq(PTS,NOPTS),NEXT_PTS-1/30/TB,PTS)':dts='if(eq(PTS,NOPTS),NEXT_DTS-1/30/TB,DTS)'"
_NAME_FORMAT = "%Y%m%dT%H%M%SZ"


@dataclass(frozen=True, slots=True)
class Plan:
    """O que muda aqui obriga a reabrir a captura."""

    camera_id: uuid.UUID
    input: tuple[str, ...]
    audio: bool = False
    # H.264 e H.265 são copiados como chegam. Formatos antigos (MJPEG) não cabem no arquivo e são convertidos.
    convert: bool = False


def rtsp_input(url: str, *, audio: bool) -> tuple[str, ...]:
    """O horário usado é o de chegada no servidor: muitas câmeras têm relógio errado ou que atrasa."""
    return (
        "-rtsp_transport", "tcp", "-timeout", "10000000", "-use_wallclock_as_timestamps", "1",
        "-fflags", "+genpts+discardcorrupt", "-i", f"{url}?video{'&audio' if audio else ''}",
    )  # fmt: skip


def command(plan: Plan, folder: Path, seconds: int = SEGMENT_SECONDS) -> list[str]:
    # As câmeras costumam enviar áudio G.711, que os navegadores não abrem. AAC mono custa quase nada.
    sound = (
        ["-map", "0:a:0?", "-c:a", "aac", "-b:a", "48k", "-ac", "1", "-ar", "44100", "-af", "aresample=async=1000"]
        if plan.audio
        else ["-an"]
    )
    video = (
        ["-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency", "-pix_fmt", "yuv420p", "-g", "50"]
        if plan.convert
        else ["-c:v", "copy"]
    )
    return [
        "ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "warning", *plan.input,
        "-map", "0:v:0", *video, "-bsf:v", FIRST_FRAME_TIME, *sound,
        # "copytb" impede que o filtro arredonde os horários para a cadência nominal da câmera.
        "-copyts", "-copytb", "1", "-muxdelay", "0", "-muxpreload", "0",
        # Cada quadro vai para o arquivo na hora: uma queda perde só o que ainda não chegou.
        "-f", "segment", "-segment_format", "mpegts", "-segment_format_options", "flush_packets=1",
        "-segment_time", str(seconds), "-segment_atclocktime", "1",
        "-strftime", "1", "-segment_list", "pipe:1", "-segment_list_type", "csv", f"{folder}/{_NAME_FORMAT}.ts",
    ]  # fmt: skip


_STALLED = "a câmera parou de enviar vídeo"
_REASONS = (
    (r"No space left", "O disco está cheio."),
    (r"Read-only file system|Permission denied", "O disco das gravações não aceita novos arquivos."),
    (r"Connection refused|not known|Temporary failure|unreachable", "A central de vídeo não está respondendo."),
    (r"404|Not Found|Invalid data|does not contain", "A câmera não entregou vídeo."),
    (rf"{_STALLED}|timed out|End of file", "A câmera parou de enviar vídeo."),
)


def explain(error: str) -> str:
    """Motivo em poucas palavras, para o painel. O texto do FFmpeg fica no registro do serviço."""
    for pattern, message in _REASONS:
        if re.search(pattern, error, re.IGNORECASE):
            return message
    return "A gravação foi interrompida e vai recomeçar."


def seal(data_dir: Path, camera_id: uuid.UUID, file: Path, start: float, end: float) -> Segment | None:
    """Move um pedaço terminado para o lugar definitivo, já garantido em disco."""
    size = file.stat().st_size
    length = round((end - start) * 1000)
    if size == 0 or not 0 < length <= _MAX_SEGMENT_SECONDS * 1000:
        if size:
            logger.warning("Trecho de %s descartado: %d bytes com duração de %d ms", camera_id, size, length)
        file.unlink()
        return None
    segment = Segment(camera_id, from_seconds(start), length, size)
    target = data_dir / segment.path
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(file, os.O_RDONLY)
    try:
        os.fdatasync(descriptor)
    finally:
        os.close(descriptor)
    file.rename(target)
    return segment


def rescue(data_dir: Path, camera_id: uuid.UUID, file: Path) -> Segment | None:
    """Aproveita um pedaço que ficou aberto quando o gravador ou a energia caiu."""
    found = mpegts.period(file, near=file.stat().st_mtime)
    if found is None:
        file.unlink()
        return None
    return seal(data_dir, camera_id, file, *found)


def opened_at(file: Path) -> float:
    """Horário em que o arquivo foi aberto, tirado do nome. Fica até 2 s depois da primeira imagem."""
    return datetime.strptime(file.stem, _NAME_FORMAT).replace(tzinfo=UTC).timestamp()


class OpenFolder:
    """Pasta dos pedaços em andamento deste processo, com uma trava que o sistema solta se o processo morrer."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.root = data_dir / RECORDINGS / OPEN
        self.path = self.root / uuid7().hex
        self.path.mkdir(parents=True)
        self._lock = os.open(self.path / ".lock", os.O_CREAT | os.O_RDWR, 0o640)
        fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def rescue_abandoned(self) -> list[Segment]:
        """Recolhe o que outros gravadores deixaram para trás. Um gravador ainda vivo não é tocado."""
        found = []
        for folder in self.root.iterdir():
            if folder == self.path or not folder.is_dir():
                continue
            descriptor = os.open(folder / ".lock", os.O_CREAT | os.O_RDWR, 0o640)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                continue
            finally:
                os.close(descriptor)
            for file in folder.glob("*/*.ts"):
                try:
                    segment = rescue(self.data_dir, uuid.UUID(file.parent.name[:36]), file)
                except (OSError, ValueError) as exc:
                    logger.warning("Um trecho interrompido não pôde ser recuperado: %s", exc)
                    continue
                if segment:
                    found.append(segment)
            shutil.rmtree(folder, ignore_errors=True)
        return found

    def close(self) -> None:
        shutil.rmtree(self.path, ignore_errors=True)
        os.close(self._lock)


def _kill(process: asyncio.subprocess.Process) -> None:
    with suppress(ProcessLookupError):  # terminou neste instante
        process.kill()


class Capture:
    """Grava uma câmera até ser parada, recomeçando sempre que o vídeo cair."""

    def __init__(
        self,
        plan: Plan,
        name: str,
        folder: OpenFolder,
        deliver: Callable[[Segment], None],
        *,
        seconds: int = SEGMENT_SECONDS,
    ) -> None:
        self.plan = plan
        self.name = name
        # Pasta só desta captura: ao trocar de endereço, a anterior ainda está fechando o último pedaço.
        self.folder = folder.path / f"{plan.camera_id}_{uuid7().hex[-8:]}"
        self.data_dir = folder.data_dir
        self.deliver = deliver
        self.seconds = seconds
        # Aberto somente quando há chance de haver vídeo: insistir com senha errada bloquearia a câmera.
        self.allowed = asyncio.Event()
        self.state = "waiting"
        self.since = utcnow()
        self.detail: str | None = None
        self.last_at: datetime | None = None
        self.kbps: int | None = None
        self._stopping = False
        self._process: asyncio.subprocess.Process | None = None
        self._task = asyncio.create_task(self._run(), name=f"captura {name}")

    # ------------------------------------------------------------ situação

    def _change(self, state: str, detail: str | None = None) -> None:
        if state != self.state:
            self.state, self.since = state, utcnow()
        self.detail = detail

    def refresh(self) -> None:
        """Passa a "gravando" assim que o primeiro arquivo recebe vídeo, sem esperar o pedaço fechar."""
        if self.state == "starting" and self._open_bytes():
            self._change("recording")

    def public(self) -> dict[str, Any]:
        unreachable = self.state == "waiting" and not self.allowed.is_set()
        return {
            "state": self.state, "since": self.since, "last_at": self.last_at,
            "detail": "A câmera está sem conexão." if unreachable else self.detail,
            "kbps": self.kbps if self.state == "recording" else None,
        }  # fmt: skip

    # ------------------------------------------------------------ ciclo

    async def _run(self) -> None:
        failures = 0
        while not self._stopping:
            await self.allowed.wait()
            if self._stopping:
                return
            began = time.monotonic()
            self._change("starting")
            try:
                error = await self._record()
            except OSError as exc:
                error = exc.strerror or str(exc)
            except Exception as exc:
                logger.exception("Falha inesperada na gravação de %s", self.name)
                error = str(exc)
            if self._stopping:
                return
            failures = 1 if time.monotonic() - began > _HEALTHY_SECONDS else failures + 1
            if failures in (1, 10) or failures % 100 == 0:
                logger.warning("A gravação de %s foi interrompida: %s", self.name, error)
            self._change("waiting", explain(error))
            await asyncio.sleep(RETRY_SECONDS[min(failures, len(RETRY_SECONDS)) - 1])

    async def _record(self) -> str:
        """Roda o FFmpeg até ele terminar e devolve o motivo."""
        self.folder.mkdir(parents=True, exist_ok=True)
        await self._rescue()
        process = self._process = await asyncio.create_subprocess_exec(
            *command(self.plan, self.folder, self.seconds),
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env={**os.environ, "TZ": "UTC"},
        )  # fmt: skip
        if self._stopping:  # a parada chegou enquanto o programa abria
            process.send_signal(signal.SIGINT)
        errors: deque[str] = deque(maxlen=8)
        drain = asyncio.create_task(self._drain(process, errors))
        written = -1
        try:
            while True:
                try:
                    async with asyncio.timeout(CHECK_SECONDS):
                        line = await process.stdout.readline()  # type: ignore[union-attr]
                except TimeoutError:
                    # Um pedaço pode demorar a fechar se a câmera manda poucos quadros-chave. Parado é outra coisa.
                    before, written = written, self._open_bytes()
                    if written != before:
                        continue
                    errors.append(_STALLED)
                    _kill(process)
                    break
                if not line:
                    break
                written = -1
                await self._close(line.decode())
        finally:
            # Quando a saída fecha, o programa já está terminando. Só é forçado se não terminar.
            with suppress(TimeoutError):
                async with asyncio.timeout(2):
                    await process.wait()
            if process.returncode is None:
                _kill(process)
                await process.wait()
            drain.cancel()
            self._process = None
        await self._rescue()
        return errors[-1] if errors else _STALLED

    def _open_bytes(self) -> int:
        with suppress(FileNotFoundError):  # o pedaço pode ser concluído neste instante
            return sum(file.stat().st_size for file in self.folder.glob("*.ts"))
        return 0

    @staticmethod
    async def _drain(process: asyncio.subprocess.Process, errors: deque[str]) -> None:
        async for line in process.stderr:  # type: ignore[union-attr]
            errors.append(line.decode(errors="replace").strip()[:300])

    async def _close(self, line: str) -> None:
        """Uma linha por pedaço terminado: ``arquivo,início,fim``."""
        name, start, end = line.strip().rsplit(",", 2)
        file = self.folder / Path(name.strip('"')).name
        begin, finish = float(start), float(end)
        if begin == 0:  # no primeiro pedaço de cada execução o FFmpeg não informa o início
            found = await asyncio.to_thread(mpegts.period, file, finish)
            begin = found[0] if found else opened_at(file)
        await self._deliver(await asyncio.to_thread(seal, self.data_dir, self.plan.camera_id, file, begin, finish))

    async def _rescue(self) -> None:
        for file in sorted(self.folder.glob("*.ts")):
            await self._deliver(await asyncio.to_thread(rescue, self.data_dir, self.plan.camera_id, file))

    async def _deliver(self, segment: Segment | None) -> None:
        if segment is None:
            return
        self.last_at = segment.ended_at
        self.kbps = round(segment.size * 8 / segment.duration_ms)
        if self.state == "starting":
            self._change("recording")
        self.deliver(segment)

    async def stop(self) -> None:
        """Encerra sem perder o pedaço em andamento."""
        self._stopping = True
        self.allowed.set()
        if self._process is not None:
            with suppress(ProcessLookupError):
                self._process.send_signal(signal.SIGINT)
            await asyncio.wait({self._task}, timeout=STOP_SECONDS)
        self._task.cancel()
        with suppress(asyncio.CancelledError):
            await self._task
        with suppress(OSError):
            await self._rescue()
            self.folder.rmdir()
        self._change("off")
