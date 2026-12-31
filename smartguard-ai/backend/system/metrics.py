"""Medições reais do servidor. O que não existe na máquina é informado como ausente, nunca estimado."""

import asyncio
import shutil
import time
from pathlib import Path
from typing import Any

import psutil

_GPU_FIELDS = (
    "index", "name", "utilization.gpu", "utilization.encoder", "utilization.decoder", "memory.used",
    "memory.total", "temperature.gpu",
)  # fmt: skip


class MetricsCollector:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self._nvidia_smi = shutil.which("nvidia-smi")
        self._net: tuple[float, int, int] | None = None
        psutil.cpu_percent()  # a primeira leitura sempre devolve zero

    async def collect(self) -> dict[str, Any]:
        gpus = await self._gpus()
        return {**await asyncio.to_thread(self._host), "gpus": gpus}

    def _host(self) -> dict[str, Any]:
        memory, load = psutil.virtual_memory(), psutil.getloadavg()
        return {
            "cpu": {
                "percent": psutil.cpu_percent(),
                "cores": psutil.cpu_count() or 1,
                "load1": round(load[0], 2),
                "temperature": self._cpu_temperature(),
            },
            "memory": {
                "total": memory.total,
                "used": memory.total - memory.available,
                "percent": round((1 - memory.available / memory.total) * 100, 1),
            },
            "disk": self._disk(),
            "network": self._network(),
            "uptime_seconds": int(time.time() - psutil.boot_time()),
        }

    def _disk(self) -> dict[str, Any] | None:
        try:
            usage = shutil.disk_usage(self.data_dir)
        except OSError:
            return None
        # O percentual considera o espaço realmente disponível para o sistema, como no comando df.
        usable = usage.used + usage.free
        return {
            "path": str(self.data_dir),
            "total": usage.total,
            "used": usage.used,
            "free": usage.free,
            "percent": round(usage.used / usable * 100, 1) if usable else 0.0,
        }

    def _network(self) -> dict[str, float] | None:
        counters, now = psutil.net_io_counters(), time.monotonic()
        if counters is None:
            return None
        previous, self._net = self._net, (now, counters.bytes_recv, counters.bytes_sent)
        if previous is None or now <= previous[0]:
            return None
        elapsed = now - previous[0]
        return {
            "recv_bps": round(max(0, counters.bytes_recv - previous[1]) * 8 / elapsed),
            "sent_bps": round(max(0, counters.bytes_sent - previous[2]) * 8 / elapsed),
        }

    @staticmethod
    def _cpu_temperature() -> float | None:
        reader = getattr(psutil, "sensors_temperatures", None)
        sensors = reader() if reader else {}
        for name in ("coretemp", "k10temp", "zenpower", "cpu_thermal"):
            if sensors.get(name):
                return round(max(entry.current for entry in sensors[name]), 1)
        return None

    async def _gpus(self) -> list[dict[str, Any]]:
        if not self._nvidia_smi:
            return []
        process = await asyncio.create_subprocess_exec(
            self._nvidia_smi, f"--query-gpu={','.join(_GPU_FIELDS)}", "--format=csv,noheader,nounits",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )  # fmt: skip
        try:
            async with asyncio.timeout(5):
                output, _ = await process.communicate()
        except TimeoutError:
            process.kill()
            await process.wait()
            return []
        return parse_nvidia_smi(output.decode(errors="replace")) if process.returncode == 0 else []


def parse_nvidia_smi(output: str) -> list[dict[str, Any]]:
    def number(raw: str) -> float | None:
        try:
            return float(raw)
        except ValueError:  # "[N/A]" em placas sem o recurso
            return None

    gpus = []
    for line in output.strip().splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) != len(_GPU_FIELDS):
            continue
        used, total = number(parts[5]), number(parts[6])
        gpus.append(
            {
                "index": int(parts[0]),
                "name": parts[1],
                "percent": number(parts[2]),
                "encoder_percent": number(parts[3]),
                "decoder_percent": number(parts[4]),
                "memory_used": int(used * 1024**2) if used is not None else None,
                "memory_total": int(total * 1024**2) if total is not None else None,
                "temperature": number(parts[7]),
            }
        )
    return gpus
