"""Base dos processos de segundo plano."""

import asyncio
import logging
import os
import random
import signal
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from contextlib import suppress

from backend import __version__
from backend.core.bus import EventBus, create_redis
from backend.core.config import Settings, get_settings
from backend.core.logging import setup_logging
from backend.database.session import Database
from backend.system.heartbeat import Heartbeat

logger = logging.getLogger(__name__)


class Worker(ABC):
    """Processo com ciclo de vida completo: conexões, sinal de vida, tarefas periódicas e encerramento limpo."""

    name: str

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.db = Database(settings, pool_size=4)
        self.redis = create_redis(settings.redis_url)
        self.bus = EventBus(self.redis)
        self.heartbeat = Heartbeat(self.name, self.redis, watchdog=settings.environment == "production")
        self.stopping = asyncio.Event()

    @abstractmethod
    async def run(self) -> None:
        """Trabalho principal. Termina quando ``self.stopping`` é acionado ou por cancelamento."""

    async def cleanup(self) -> None:  # noqa: B027  opcional
        """Encerramento de recursos próprios do serviço."""

    async def every(
        self,
        seconds: float,
        job: Callable[[], Awaitable[object]],
        *,
        jitter: float = 0,
        slowest: float = 60,
        wake: asyncio.Event | None = None,
    ) -> None:
        """Repete ``job`` para sempre. Um erro é registrado e não interrompe as próximas execuções.

        Depois de falhas a espera aumenta até ``slowest``. ``wake`` antecipa a próxima execução.
        """
        label = getattr(job, "__name__", "tarefa")
        failures = 0
        while True:
            try:
                await job()
                if failures:
                    logger.info("%s voltou ao normal após %d falhas", label, failures)
                failures = 0
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                failures += 1
                # Só o primeiro erro da sequência vai com detalhes, para não inundar os logs.
                if failures == 1:
                    logger.exception("Falha em %s", label)
                elif failures % 20 == 0:
                    logger.error("%s continua falhando (%d vezes): %s", label, failures, exc)
            delay = min(seconds * 2 ** min(failures, 4), max(slowest, seconds)) if failures else seconds
            delay += random.uniform(0, jitter)  # noqa: S311
            if wake is None:
                await asyncio.sleep(delay)
                continue
            with suppress(TimeoutError):
                async with asyncio.timeout(delay):
                    await wake.wait()
            wake.clear()

    async def main(self) -> int:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, self.stopping.set)
        logger.info("Serviço %s iniciado, versão %s", self.name, __version__)
        beat = asyncio.create_task(self.heartbeat.run())
        work = asyncio.create_task(self.run())
        stop = asyncio.create_task(self.stopping.wait())
        code = 0
        try:
            await asyncio.wait({work, stop}, return_when=asyncio.FIRST_COMPLETED)
            if work.done() and not self.stopping.is_set():
                code = 1
                logger.critical("Serviço %s terminou de forma inesperada", self.name, exc_info=work.exception())
        finally:
            for task in (work, stop):
                task.cancel()
            await asyncio.gather(work, stop, return_exceptions=True)
            await self.cleanup()
            beat.cancel()
            await asyncio.gather(beat, return_exceptions=True)
            await self.heartbeat.goodbye()
            await self.redis.aclose()
            await self.db.close()
            logger.info("Serviço %s encerrado", self.name)
        return code


def run_worker(worker_class: type[Worker]) -> int:
    settings = get_settings()
    # Vídeos legíveis pelo serviço e pelo proxy, que está no mesmo grupo. Por mais ninguém.
    os.umask(0o027)
    setup_logging(worker_class.name, settings.log_level, settings.log_format)

    async def start() -> int:
        return await worker_class(settings).main()

    return asyncio.run(start())
