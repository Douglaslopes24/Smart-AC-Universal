"""Medição e fotografia de streams, sempre pela central de vídeo."""

import asyncio
import json
import logging
import time
from dataclasses import asdict, dataclass
from typing import Any

from backend.cameras.go2rtc import CameraUnreachableError, Go2rtc
from backend.core.ids import uuid7
from backend.core.process import ProcessTimeoutError, run

logger = logging.getLogger(__name__)

PROBE_PREFIX = "probe-"
_FAILED = CameraUnreachableError("closed", "A câmera conectou, mas não enviou imagem a tempo.")


@dataclass(slots=True)
class StreamInfo:
    codec: str
    width: int
    height: int
    fps: float | None
    kbps: int | None
    audio: str | None = None
    # Quantas imagens chegam antes da sua vez ("quadros B"). Câmera de segurança não deveria usar: dá atraso.
    reorder: int = 0

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _rate(text: str | None) -> float | None:
    try:
        top, _, bottom = (text or "").partition("/")
        value = float(top) / float(bottom or 1)
    except (ValueError, ZeroDivisionError):
        return None
    return round(value, 1) if 0.1 <= value <= 240 else None


def parse_measurement(raw: bytes) -> StreamInfo | None:
    """Lê a saída do ffprobe. A taxa de quadros é contada, porque muitas câmeras declaram um valor errado."""
    data = json.loads(raw or b"{}")
    videos = [s for s in data.get("streams", []) if s.get("codec_type") == "video"]
    if not videos or not videos[0].get("width"):
        return None
    video = videos[0]
    audio = next((s.get("codec_name") for s in data["streams"] if s.get("codec_type") == "audio"), None)
    packets = [p for p in data.get("packets", []) if p.get("stream_index") == video.get("index")]
    times = sorted(float(p["pts_time"]) for p in packets if p.get("pts_time") not in (None, "N/A"))
    fps, kbps = _rate(video.get("avg_frame_rate")) or _rate(video.get("r_frame_rate")), None
    if len(times) >= 8 and (span := times[-1] - times[0]) > 0.5:
        fps = round((len(times) - 1) / span, 1)
        kbps = round(sum(int(p.get("size", 0)) for p in packets) * 8 / span / 1000)
    reorder = int(video.get("has_b_frames") or 0)
    return StreamInfo(video["codec_name"], int(video["width"]), int(video["height"]), fps, kbps, audio, reorder)


async def measure(rtsp_base: str, name: str, seconds: float = 4) -> StreamInfo:
    """Abre o stream por alguns segundos e mede resolução, quadros por segundo e taxa."""
    try:
        code, out, err = await run(
            "ffprobe", "-v", "error", "-rtsp_transport", "tcp", "-timeout", "10000000",
            "-show_entries", "stream=index,codec_type,codec_name,width,height,avg_frame_rate,r_frame_rate"
            ",has_b_frames:packet=stream_index,pts_time,size",
            "-read_intervals", f"%+{seconds}", "-of", "json", f"{rtsp_base}/{name}",
            seconds=seconds + 14,
        )  # fmt: skip
        info = parse_measurement(out) if code == 0 else None
    except (ProcessTimeoutError, ValueError, KeyError) as exc:
        logger.info("Medição de %s falhou: %s", name, exc)
        raise _FAILED from exc
    if info is None:
        logger.info("Medição de %s falhou: %s", name, err.strip())
        raise _FAILED
    return info


async def snapshot(rtsp_base: str, name: str, *, width: int = 1280, seconds: float = 12) -> bytes:
    """Um quadro em JPEG."""
    try:
        code, out, err = await run(
            "ffmpeg", "-v", "error", "-rtsp_transport", "tcp", "-timeout", "10000000", "-i", f"{rtsp_base}/{name}",
            "-frames:v", "1", "-vf", f"scale='min({width},iw)':-2", "-q:v", "4", "-c:v", "mjpeg",
            "-f", "image2pipe", "-",
            seconds=seconds,
        )  # fmt: skip
    except ProcessTimeoutError as exc:
        raise _FAILED from exc
    if code != 0 or not out:
        logger.info("Foto de %s falhou: %s", name, err.strip())
        raise _FAILED
    return out


async def try_source(hub: Go2rtc, rtsp_base: str, url: str) -> tuple[StreamInfo, bytes]:
    """Testa um endereço que ainda não foi salvo e devolve características e foto."""
    name = f"{PROBE_PREFIX}{int(time.time())}-{uuid7().hex[-12:]}"
    await hub.put(name, url)
    try:
        await hub.probe(name, 12)
        info, image = await asyncio.gather(measure(rtsp_base, name, 3), snapshot(rtsp_base, name, width=960))
        return info, image
    finally:
        await hub.delete(name)
