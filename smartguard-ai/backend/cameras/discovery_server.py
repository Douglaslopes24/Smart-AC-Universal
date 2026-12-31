"""Serviço ``discovery``: o único na rede do host. Atende só por um arquivo de socket, sem abrir porta."""

import asyncio
import logging
import os
import sys
from contextlib import suppress
from dataclasses import asdict
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from backend import __version__
from backend.cameras import discovery, onvif
from backend.core.logging import setup_logging

SOCKET = "/run/smartguard/discovery.sock"
logger = logging.getLogger(__name__)
app = FastAPI(openapi_url=None)
_scanning = asyncio.Lock()


class ScanIn(BaseModel):
    range: str | None = Field(default=None, max_length=32)


class InspectIn(BaseModel):
    host: str
    port: int | None = None
    path: str = ""
    username: str = ""
    password: str = Field(default="", repr=False)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"version": __version__}


@app.post("/scan")
async def scan(body: ScanIn) -> Any:
    async with _scanning:  # duas buscas ao mesmo tempo só atrapalhariam uma à outra
        try:
            result = await discovery.scan(body.range)
        except discovery.InvalidRangeError as exc:
            return JSONResponse({"code": "range", "message": str(exc)}, status_code=422)
    devices = [{**asdict(d), "rtsp_port": d.rtsp_port} for d in result["devices"]]  # type: ignore[union-attr]
    logger.info("Busca na rede: %d equipamentos em %s s", len(devices), result["seconds"])
    return {**result, "devices": devices}


@app.post("/inspect")
async def inspect(body: InspectIn) -> Any:
    ports = [body.port] if body.port else list(onvif.COMMON_PORTS)
    try:
        return await onvif.inspect(body.host, ports, body.username, body.password, body.path)
    except onvif.OnvifError as exc:
        return JSONResponse({"code": exc.code, "message": exc.message}, status_code=422)


def check(path: str) -> int:
    """Verificação de saúde usada pelo Docker."""
    try:
        with httpx.Client(transport=httpx.HTTPTransport(uds=path), timeout=5) as client:
            return 0 if client.get("http://discovery/health").status_code == 200 else 1
    except httpx.HTTPError:
        return 1


def main() -> int:
    import uvicorn

    path = os.environ.get("SMARTGUARD_DISCOVERY_SOCKET", SOCKET)
    if "--check" in sys.argv:
        return check(path)
    setup_logging("discovery", os.environ.get("SMARTGUARD_LOG_LEVEL", "INFO"))
    with suppress(FileNotFoundError):
        Path(path).unlink()  # sobra de uma parada forçada
    uvicorn.run(app, uds=path, log_config=None, access_log=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
