"""Vídeos de teste. O brilho de cada quadro diz em que instante ele foi feito, e dá para conferir na foto."""

import subprocess
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from backend.recorder.capture import seal
from backend.recorder.files import Segment, open_folder
from backend.recorder.mpegts import WRAP_SECONDS

FPS = 10
_BASE, _STEPS = 20, 200


def brightness_at(seconds: float) -> int:
    return _BASE + int(seconds * FPS) % _STEPS


def record(
    data_dir: Path, camera_id: uuid.UUID, start: datetime, seconds: int = 20, *, each: int = 2, gop: float = 1
) -> list[Segment]:
    """Grava ``seconds`` de vídeo em pedaços de ``each`` segundos, como o gravador faria a partir de ``start``."""
    work = data_dir / "recordings" / ".open" / uuid.uuid4().hex
    work.mkdir(parents=True)
    zero = start.timestamp()
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=gray:s=160x120:r={FPS}:d={seconds}",
            "-vf", f"geq=lum='{_BASE}+mod(N,{_STEPS})':cb=128:cr=128",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "10", "-bf", "0", "-g", str(int(gop * FPS)),
            "-keyint_min", str(int(gop * FPS)), "-sc_threshold", "0", "-muxdelay", "0", "-muxpreload", "0",
            "-output_ts_offset", f"{zero % WRAP_SECONDS:.3f}",
            "-f", "segment", "-segment_format", "mpegts", "-segment_time", str(each), str(work / "%04d.ts"),
        ],
        check=True,
    )  # fmt: skip
    found = []
    for number, file in enumerate(sorted(work.glob("*.ts"))):
        begin = zero + number * each
        segment = seal(data_dir, camera_id, file, begin, min(begin + each, zero + seconds))
        assert segment is not None
        found.append(segment)
    work.rmdir()
    return found


def reopen(data_dir: Path, segment: Segment) -> Path:
    """O pedaço volta a ser o que o gravador ainda está escrevendo."""
    folder = open_folder(segment.camera_id)
    target = data_dir / "recordings" / ".open" / "gravador" / folder / "20270101T000000Z.ts"
    target.parent.mkdir(parents=True, exist_ok=True)
    return (data_dir / segment.path).rename(target)


def brightness(image: Path) -> float:
    """Brilho médio de uma foto, na mesma escala de ``brightness_at``."""
    pixels = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(image), "-vf", "format=gray", "-f", "rawvideo", "-"],
        check=True, capture_output=True,
    ).stdout  # fmt: skip
    # A foto usa a escala de 0 a 255. O vídeo usa a de 16 a 235.
    return 16 + sum(pixels) / len(pixels) * 219 / 255


def fake_segments(
    data_dir: Path, camera_id: uuid.UUID, start: datetime, count: int, size: int = 1000
) -> list[Segment]:
    """Arquivos sem vídeo dentro, para testes que só tratam de datas e espaço."""
    found = []
    for number in range(count):
        segment = Segment(camera_id, start + timedelta(seconds=10 * number), 10_000, size)
        path = data_dir / segment.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
        found.append(segment)
    return found
