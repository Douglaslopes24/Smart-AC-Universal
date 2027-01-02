"""Fila de análise. Cada câmera tem no máximo uma imagem esperando: a mais nova.

Quando o computador não dá conta, todas as câmeras perdem imagens por igual, e nenhuma fica com atraso.
"""

import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Hashable

logger = logging.getLogger(__name__)
Job = Callable[[], None]


class AnalysisPool:
    def __init__(self, workers: int) -> None:
        self.workers = workers
        self._waiting: OrderedDict[Hashable, Job] = OrderedDict()
        self._busy: set[Hashable] = set()
        self._ready = threading.Condition()
        self._closed = False
        self._spent = 0.0
        self._measured_at = time.monotonic()
        self._threads = [
            threading.Thread(target=self._work, name=f"análise {number + 1}", daemon=True)
            for number in range(workers)
        ]
        for thread in self._threads:
            thread.start()

    def submit(self, key: Hashable, job: Job) -> bool:
        """Devolve ``False`` quando a imagem anterior desta câmera foi descartada sem ser analisada."""
        with self._ready:
            fresh = key not in self._waiting
            # A substituição mantém o lugar na fila.
            self._waiting[key] = job
            self._ready.notify()
            return fresh

    def forget(self, key: Hashable) -> None:
        with self._ready:
            self._waiting.pop(key, None)

    def run_alone(self, key: Hashable, job: Job, seconds: float = 10) -> bool:
        """Executa aqui mesmo, com a garantia de que nenhuma análise desta câmera está em andamento."""
        with self._ready:
            self._waiting.pop(key, None)
            if not self._ready.wait_for(lambda: key not in self._busy, seconds):
                return False
            self._busy.add(key)
        try:
            job()
        finally:
            self._release(key)
        return True

    def load(self) -> float:
        """Parte do tempo em que as linhas de análise ficaram ocupadas desde a última consulta, de 0 a 1."""
        with self._ready:
            now = time.monotonic()
            elapsed, self._measured_at = now - self._measured_at, now
            spent, self._spent = self._spent, 0.0
        return min(1.0, spent / max(elapsed * self.workers, 1e-6))

    def close(self) -> None:
        with self._ready:
            self._closed = True
            self._waiting.clear()
            self._ready.notify_all()
        for thread in self._threads:
            thread.join(timeout=10)

    def _take(self) -> tuple[Hashable, Job] | None:
        with self._ready:
            while True:
                if self._closed:
                    return None
                key = next((key for key in self._waiting if key not in self._busy), None)
                if key is not None:
                    self._busy.add(key)
                    return key, self._waiting.pop(key)
                self._ready.wait()

    def _release(self, key: Hashable) -> None:
        with self._ready:
            self._busy.discard(key)
            self._ready.notify_all()

    def _work(self) -> None:
        while (taken := self._take()) is not None:
            key, job = taken
            began = time.monotonic()
            try:
                job()
            except Exception:
                # A câmera que causou o erro registra o próprio estado. Aqui só não se pode perder a linha.
                logger.exception("Falha na análise de uma imagem")
            finally:
                with self._ready:
                    self._spent += time.monotonic() - began
                self._release(key)
