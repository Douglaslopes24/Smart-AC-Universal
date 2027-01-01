"""Imagens de uma câmera para análise: um FFmpeg abre o vídeo, reduz e entrega pela memória."""

import asyncio
import fcntl
import logging
import os
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass

import numpy as np

from backend.detection.policy import WatchPlan
from backend.detection.yolo import Shape

logger = logging.getLogger(__name__)

# Sem nenhuma imagem por este tempo, a conexão é refeita.
STALL_SECONDS = 20
_PROGRESS_SECONDS = 2
# Atraso acumulado que obriga a recomeçar. Uma análise atrasada é pior do que uma análise interrompida por 2 s.
MAX_LAG_SECONDS = 5
_PIPE_BYTES = 1 << 20

LATE = "O computador não está conseguindo abrir o vídeo desta câmera a tempo."
_REASONS = (
    (r"Connection refused|not known|Temporary failure|unreachable", "A central de vídeo não está respondendo."),
    (r"404|Not Found|Invalid data|does not contain", "A câmera não entregou vídeo."),
    (r"timed out|End of file", "A câmera parou de enviar vídeo."),
)


@dataclass(frozen=True, slots=True)
class Frame:
    """Imagem no formato do próprio vídeo (I420): brilho primeiro e cor com metade da resolução."""

    data: np.ndarray
    # Quando a imagem chegou da câmera, e não quando terminou de ser aberta.
    at: float

    def planes(self, shape: Shape) -> np.ndarray:
        return self.data.reshape(shape.height * 3 // 2, shape.width)

    def luma(self, shape: Shape) -> np.ndarray:
        return self.data[: shape.height * shape.width].reshape(shape.height, shape.width)


class LagMeter:
    """Compara o relógio do vídeo com o da parede. Se o vídeo anda mais devagar, há imagens acumuladas na fila."""

    # Relógios de câmera variam um pouco. Até 2 % não é atraso.
    _TOLERANCE = 0.02

    def __init__(self) -> None:
        self.seconds = 0.0
        self._last: tuple[float, float] | None = None

    def update(self, video: float, wall: float) -> float:
        last, self._last = self._last, (video, wall)
        if last is None:
            return 0.0
        passed, real = video - last[0], wall - last[1]
        # Horário parado ou aos saltos é defeito da câmera, e não atraso: não dá para medir por ele.
        if real > 0 and 0.2 * real <= passed <= 1.5 * real:
            self.seconds = max(0.0, self.seconds + real * (1 - self._TOLERANCE) - passed)
        return self.seconds


class Pace:
    """Escolhe quais imagens usar para chegar à cadência pedida, pelo relógio de parede."""

    def __init__(self, fps: float) -> None:
        self.period = 1 / fps
        self._due = 0.0

    def take(self, at: float) -> bool:
        # Meia folga: a 15 imagens por segundo, 5 por segundo é exatamente uma a cada três. Espera longa demais
        # significa que o relógio do computador foi acertado para trás.
        if 0.25 * self.period < self._due - at <= 2 * self.period:
            return False
        late = self._due - at > 2 * self.period
        self._due = at + self.period if late else max(self._due + self.period, at + 0.5 * self.period)
        return True


def explain(error: str) -> str:
    for pattern, message in _REASONS:
        if re.search(pattern, error, re.IGNORECASE):
            return message
    return "A análise foi interrompida e vai recomeçar."


def command(plan: WatchPlan, shape: Shape, decoder: str = "") -> list[str]:
    hardware = ["-hwaccel", decoder] if decoder else []
    if decoder == "vaapi":
        hardware += ["-hwaccel_device", "/dev/dri/renderD128"]
    filters = [f"scale={shape.width}:{shape.height}:flags=bilinear", "format=yuv420p"]
    if plan.step > 1:
        filters.insert(0, f"framestep={plan.step}")
    return [
        "ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-loglevel", "error",
        "-progress", "pipe:2", "-stats_period", str(_PROGRESS_SECONDS),
        *hardware, "-threads", str(plan.threads), "-flags", "low_delay", "-fflags", "+discardcorrupt",
        "-rtsp_transport", "tcp", "-timeout", "10000000", "-i", plan.address,
        # Nenhuma imagem é repetida nem descartada pelo horário: muitas câmeras informam horários errados.
        "-map", "0:v:0", "-an", "-vf", ",".join(filters), "-fps_mode", "passthrough",
        # Uma linha de execução também na saída. Com várias, o FFmpeg segura uma imagem em cada uma: em um
        # computador de 16 núcleos a análise ficaria 3 segundos atrasada.
        "-threads", "1", "-f", "rawvideo", "pipe:1",
    ]  # fmt: skip


class FrameSource:
    """Uma conexão com a câmera. ``run`` termina quando o vídeo acaba e devolve o motivo."""

    def __init__(
        self, plan: WatchPlan, shape: Shape, deliver: Callable[[Frame], None], *, decoder: str = ""
    ) -> None:
        self.plan = plan
        self.shape = shape
        self.deliver = deliver
        self.decoder = decoder
        self.received = 0
        self.lag = LagMeter()
        self._process: asyncio.subprocess.Process | None = None

    async def run(self) -> str:
        reading, writing = os.pipe()
        with suppress(OSError):  # acima do limite do sistema, o tamanho comum também serve
            fcntl.fcntl(writing, fcntl.F_SETPIPE_SZ, _PIPE_BYTES)
        try:
            self._process = process = await asyncio.create_subprocess_exec(
                *command(self.plan, self.shape, self.decoder),
                stdin=asyncio.subprocess.DEVNULL, stdout=writing, stderr=asyncio.subprocess.PIPE,
            )  # fmt: skip
        except BaseException:
            os.close(reading)
            raise
        finally:
            os.close(writing)
        reader = threading.Thread(target=self._read, args=(reading,), name="imagens", daemon=True)
        reader.start()
        errors: deque[str] = deque(maxlen=8)
        watch = asyncio.create_task(self._watch(process, errors))
        try:
            async for line in process.stderr:  # type: ignore[union-attr]
                self._note(line.decode(errors="replace").strip(), errors)
            await process.wait()
        finally:
            watch.cancel()
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.kill()
                await process.wait()
            self._process = None
            # Com o programa encerrado, a leitura chega ao fim sozinha.
            await asyncio.to_thread(reader.join, 5)
        return errors[-1] if errors else "End of file"

    def _note(self, line: str, errors: deque[str]) -> None:
        name, _, value = line.partition("=")
        if name == "out_time_us":
            with suppress(ValueError):  # "N/A" antes da primeira imagem
                self.lag.update(int(value) / 1e6, time.monotonic())
        elif line and not re.fullmatch(r"[a-z_0-9]+", name):
            errors.append(line[:300])

    async def _watch(self, process: asyncio.subprocess.Process, errors: deque[str]) -> None:
        """Derruba a conexão que parou ou que ficou para trás."""
        seen, since = -1, time.monotonic()
        while True:
            await asyncio.sleep(1)
            if self.received != seen:
                seen, since = self.received, time.monotonic()
            late = self.lag.seconds > MAX_LAG_SECONDS
            if late or time.monotonic() - since > STALL_SECONDS:
                errors.append(LATE if late else "timed out")
                with suppress(ProcessLookupError):
                    process.kill()
                return

    def _read(self, descriptor: int) -> None:
        size = self.shape.width * self.shape.height * 3 // 2
        pace = Pace(self.plan.fps)
        data = np.empty(size, np.uint8)
        with open(descriptor, "rb", buffering=0) as pipe:
            while True:
                view, filled = memoryview(data), 0
                while filled < size:
                    count = pipe.readinto(view[filled:])
                    if not count:
                        return
                    filled += count
                self.received += 1
                at = time.time() - self.plan.held
                if pace.take(at):
                    try:
                        self.deliver(Frame(data, at))
                    except Exception:
                        logger.exception("Falha ao receber uma imagem")
                    # A imagem entregue passa a ser de quem recebeu.
                    data = np.empty(size, np.uint8)
