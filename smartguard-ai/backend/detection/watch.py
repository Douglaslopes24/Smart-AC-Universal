"""Análise de uma câmera: recebe as imagens, decide quando chamar a IA e acompanha cada objeto em cena.

As mesmas imagens servem para observar o ambiente (fogo, fumaça e água): a câmera só é aberta uma vez.
"""

import asyncio
import logging
import time
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import replace
from typing import Any

import cv2
import numpy as np

from backend.core.clock import utcnow
from backend.detection.frames import LATE, Frame, FrameSource, explain
from backend.detection.motion import MotionDetector
from backend.detection.policy import WatchPlan
from backend.detection.pool import AnalysisPool
from backend.detection.visits import Scene, Visits
from backend.detection.yolo import Detection, Shape
from backend.environmental.lookout import Lookout
from backend.tracking import look
from backend.tracking.bytetrack import ByteTracker
from backend.tracking.ground import Ground
from backend.zones.ignored import Ignored

logger = logging.getLogger(__name__)

RETRY_SECONDS = (2, 5, 10, 20, 30)
_HEALTHY_SECONDS = 60
# Sem movimento novo, de quanto em quanto tempo a cena é conferida, conforme quem está nela.
_CHECK_PERSON = 1.0
_CHECK_OTHER = 3.0
_CHECK_EMPTY = 5.0
# Só o que se mexe sempre está se mexendo. Pode haver alguém passando na frente das folhas.
_CHECK_USUAL = 1.0
_RATE_SECONDS = 15
# Parte das imagens descartadas a partir da qual a câmera é mostrada como sobrecarregada.
_OVERLOADED = 0.35
# Certeza a partir da qual uma detecção é mesmo alguém, e não uma segunda caixa da mesma pessoa.
_SURE = 0.35

Detect = Callable[[np.ndarray, Shape, Iterable[str]], list[Detection]]


class Watch:
    def __init__(
        self,
        plan: WatchPlan,
        name: str,
        shape: Shape,
        pool: AnalysisPool,
        detect: Detect,
        deliver: Callable[[Scene], None],
        *,
        first_number: int = 1,
        ground: Ground | None = None,
        decoder: str = "",
    ) -> None:
        """``deliver`` é chamado a partir de outra linha de execução."""
        self.plan = plan
        # Quem só observa o ambiente pode dividir a câmera com o Frigate.
        self._key = plan.camera_id if plan.kinds else (plan.camera_id, "lookout")
        self.name = name
        self.shape = shape
        self.pool = pool
        self.detect = detect
        self.decoder = decoder
        # Podem ser trocados a qualquer momento, sem recomeçar a análise.
        self.ignored = Ignored()
        self.lookout: Lookout | None = None
        # Aberto somente quando a câmera está respondendo.
        self.allowed = asyncio.Event()
        self.state = "waiting"
        self.since = utcnow()
        self.detail: str | None = None
        self.tracker = ByteTracker(start_score=plan.start_score, first_number=first_number)
        self.visits = Visits(plan.camera_id, (shape.width, shape.height), deliver, ground=ground)
        self._motion = MotionDetector()
        self._analysed_at = self._followed_at = 0.0
        self._check_every = _CHECK_EMPTY
        self._source: FrameSource | None = None
        self._taken = self._dropped = self._analysed = 0
        self._milliseconds = 0.0
        self._broken = False
        self._samples: deque[tuple[float, int, int, int]] = deque()
        self._rates: dict[str, float] = {}
        self._task = asyncio.create_task(self._run(), name=f"análise {name}")

    @property
    def counts(self) -> dict[str, int]:
        return self.visits.counts

    @property
    def next_number(self) -> int:
        return self.tracker.next_number

    # ------------------------------------------------------------ situação

    def _change(self, state: str, detail: str | None = None) -> None:
        if state != self.state:
            self.state, self.since = state, utcnow()
        self.detail = detail

    def refresh(self) -> None:
        """Atualiza o ritmo e a situação. Chamado de poucos em poucos segundos."""
        now = time.monotonic()
        self._samples.append((now, self._taken, self._dropped, self._analysed))
        while len(self._samples) > 2 and now - self._samples[1][0] >= _RATE_SECONDS:
            self._samples.popleft()
        first = self._samples[0]
        elapsed = now - first[0]
        if elapsed < 1:
            return
        taken, dropped = self._taken - first[1], self._dropped - first[2]
        # Uma análise começada antes do período pode terminar dentro dele.
        analysed = min(taken, self._analysed - first[3])
        self._rates = {"fps": taken / elapsed, "analysed": analysed / elapsed}
        source = self._source
        if self.state not in ("starting", "active", "late", "error") or source is None or not source.received:
            return
        if self._broken:
            self._change("error", "A análise desta câmera está falhando. O registro do sistema tem os detalhes.")
        elif elapsed >= 8 and taken and dropped / taken > _OVERLOADED:
            self._change(
                "late",
                f"O computador está no limite: {max(1, round((taken - dropped) / elapsed))} análises por segundo, "
                f"e não {self.plan.fps}.",
            )
        else:
            self._change("active")

    def public(self) -> dict[str, Any]:
        unreachable = self.state == "waiting" and not self.allowed.is_set()
        working = self.state in ("active", "late")
        return {
            "state": self.state, "since": self.since,
            "detail": "A câmera está sem conexão." if unreachable else self.detail,
            "fps": round(self._rates.get("fps", 0), 1) if working else None,
            "analysed": round(self._rates.get("analysed", 0), 1) if working else None,
            "ms": round(self._milliseconds, 1) if working and self._milliseconds else None,
            "counts": self.counts,
        }  # fmt: skip

    # ------------------------------------------------------------ ciclo

    async def _run(self) -> None:
        failures = 0
        while True:
            await self.allowed.wait()
            began = time.monotonic()
            self._change("starting")
            self._source = FrameSource(self.plan, self.shape, self._receive, decoder=self.decoder)
            try:
                error = await self._source.run()
            except OSError as exc:
                error = exc.strerror or str(exc)
            finally:
                self._source = None
                self._samples.clear()
            await asyncio.to_thread(self.pool.run_alone, self._key, self._finish)
            failures = 1 if time.monotonic() - began > _HEALTHY_SECONDS else failures + 1
            if failures in (1, 10) or failures % 100 == 0:
                logger.warning("A análise de %s foi interrompida: %s", self.name, error)
            self._change("waiting", LATE if error == LATE else explain(error))
            await asyncio.sleep(RETRY_SECONDS[min(failures, len(RETRY_SECONDS)) - 1])

    async def stop(self) -> None:
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)
        await asyncio.to_thread(self.pool.run_alone, self._key, self._finish)

    # ------------------------------------------------------------ imagens

    def _receive(self, frame: Frame) -> None:
        """Na linha de execução que lê o vídeo: decide se esta imagem merece a IA."""
        self._taken += 1
        if frame.at < self._analysed_at:
            self._analysed_at = 0.0  # o relógio do computador foi acertado para trás
        motion = self._motion.look(frame.luma(self.shape), frame.at)
        if self.lookout is not None:
            self.lookout.receive(frame, self._motion.change)
        if not self.plan.kinds:
            return
        wait = min(self._check_every, _CHECK_USUAL) if motion == "usual" else self._check_every
        if motion != "new" and frame.at - self._analysed_at < wait:
            return
        self._analysed_at = frame.at
        if not self.pool.submit(self._key, lambda: self._analyse(frame)):
            self._dropped += 1

    def _analyse(self, frame: Frame) -> None:
        """Em uma das linhas de análise, nunca duas ao mesmo tempo para a mesma câmera."""
        try:
            began = time.perf_counter()
            image = cv2.cvtColor(frame.planes(self.shape), cv2.COLOR_YUV2RGB_I420)
            found = self.detect(image, self.shape, self.plan.kinds)
            took = (time.perf_counter() - began) * 1000
            self._milliseconds += (0.1 if self._milliseconds else 1) * (took - self._milliseconds)
            self._analysed += 1
            self.follow(found, frame.at, image)
        except Exception:
            self._broken = True
            raise
        self._broken = False

    def follow(self, found: list[Detection], at: float, image: np.ndarray | None = None) -> None:
        """Atualiza os objetos em cena com o que foi detectado."""
        if at < self._followed_at - 1:
            self._leave()  # com o relógio acertado para trás, o tempo em cena não faria sentido
        self._followed_at = at
        found = [item for item in found if not self.ignored.covers(item.kind, self.visits.foot_of(item.box), at)]
        if image is not None:
            found = dressed(found, image)
        step = self.tracker.update(found, at, (self.shape.width, self.shape.height))
        self.visits.update(step, at, image)
        people = any(track.group == "person" for track in step.tracks)
        self._check_every = (
            0.0 if self.tracker.undecided else _CHECK_PERSON if people
            else _CHECK_OTHER if step.tracks else _CHECK_EMPTY
        )  # fmt: skip

    def _finish(self) -> None:
        """A imagem acabou: ninguém mais está à vista."""
        self._leave()
        if self.lookout is not None:
            self.lookout.forget()
        self._motion = MotionDetector()
        self._analysed_at, self._check_every = 0.0, _CHECK_EMPTY

    def _leave(self) -> None:
        self.visits.leave(self.tracker.finish())


def dressed(found: list[Detection], image: np.ndarray) -> list[Detection]:
    """Acrescenta as cores da roupa de quem aparece inteiro. ``image`` em RGB."""
    people = [index for index, item in enumerate(found) if item.kind == "person" and item.score >= _SURE]
    if not people:
        return found
    boxes = np.array([found[index].box for index in people])
    clear = look.clear(boxes, (image.shape[1], image.shape[0]))
    people = [index for index, good in zip(people, clear, strict=True) if good]
    looks = look.measure(image, [found[index].box for index in people])
    result = list(found)
    for index, colors in zip(people, looks, strict=True):
        result[index] = replace(found[index], look=colors)
    return result
