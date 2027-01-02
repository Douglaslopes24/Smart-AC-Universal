"""Execução de programas externos (FFmpeg) sem bloquear e sem deixar processos órfãos."""

import asyncio
from contextlib import suppress


class ProcessTimeoutError(RuntimeError):
    pass


async def run(*args: str, seconds: float) -> tuple[int, bytes, str]:
    """Executa e devolve ``(código, saída, erros)``. Passou do tempo: o processo é encerrado à força."""
    process = await asyncio.create_subprocess_exec(
        *args, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        async with asyncio.timeout(seconds):
            out, err = await process.communicate()
    except TimeoutError as exc:
        raise ProcessTimeoutError(f"{args[0]} passou de {seconds:.0f} s") from exc
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            await process.wait()
    return process.returncode or 0, out, err.decode(errors="replace")[-2000:]
