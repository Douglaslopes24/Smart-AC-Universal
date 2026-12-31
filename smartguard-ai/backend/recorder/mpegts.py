"""Leitura dos horários dentro de um arquivo MPEG-TS, sem abrir outro programa.

Cada quadro leva o horário em que foi recebido. Isso permite saber quando começou e terminou um pedaço que ficou
aberto por uma queda de energia, porque o MPEG-TS continua legível até o último pacote escrito.
"""

from collections.abc import Iterator
from pathlib import Path

PACKET = 188
SYNC = 0x47
# O horário tem 33 bits a 90 kHz: volta a zero a cada 26,5 horas.
WRAP_SECONDS = 2**33 / 90_000
_HEAD_BYTES = 512 * 1024
_TAIL_BYTES = 6 * 1024 * 1024
_LONGEST_SECONDS = 3600


def video_frames(data: bytes) -> Iterator[tuple[float, bool]]:
    """Horário de cada quadro de vídeo (em segundos, dentro da volta de 26,5 horas) e se ele é um quadro-chave."""
    offset = _sync(data, 0)
    while 0 <= offset <= len(data) - PACKET:
        if data[offset] != SYNC:
            offset = _sync(data, offset)
            continue
        starts, control, header, key = data[offset + 1] & 0x40, data[offset + 3], 4, False
        if control & 0x20:
            header += 1 + data[offset + 4]
            key = data[offset + 4] > 0 and bool(data[offset + 5] & 0x40)
        if starts and control & 0x10 and header <= PACKET - 14:
            at = offset + header
            if data[at : at + 3] == b"\x00\x00\x01" and 0xE0 <= data[at + 3] <= 0xEF and data[at + 7] & 0x80:
                b = data[at + 9 : at + 14]
                ticks = (b[0] >> 1 & 7) << 30 | b[1] << 22 | (b[2] >> 1) << 15 | b[3] << 7 | b[4] >> 1
                yield ticks / 90_000, key
        offset += PACKET


def _sync(data: bytes, start: int) -> int:
    """Primeira posição em que três pacotes seguidos começam com o byte de sincronismo."""
    for offset in range(start, len(data) - 2 * PACKET):
        if data[offset] == data[offset + PACKET] == data[offset + 2 * PACKET] == SYNC:
            return offset
    return -1


def unwrap(seconds: float, near: float) -> float:
    """Horário absoluto mais próximo de ``near`` que corresponde ao valor de 33 bits."""
    return seconds + round((near - seconds) / WRAP_SECONDS) * WRAP_SECONDS


def first_time(path: Path) -> float:
    """Horário do primeiro quadro como o FFmpeg o enxerga: perto da volta do relógio ele conta para trás."""
    with path.open("rb") as file:
        found = next(video_frames(file.read(_HEAD_BYTES)), None)
    if found is None:
        raise ValueError(f"{path.name} não tem vídeo")
    return found[0] - WRAP_SECONDS if found[0] >= WRAP_SECONDS - 60 else found[0]


def period(path: Path, near: float) -> tuple[float, float] | None:
    """Início e fim do vídeo no arquivo, em segundos desde 1970. ``near`` é um horário aproximado (até 13 h)."""
    size = path.stat().st_size
    with path.open("rb") as file:
        head = [unwrap(value, near) for value, _ in video_frames(file.read(_HEAD_BYTES))]
        if not head:
            return None
        file.seek(max(0, size - _TAIL_BYTES) // PACKET * PACKET)
        tail = [unwrap(value, near) for value, _ in video_frames(file.read())]
    end = max(tail, default=head[-1])
    # Um quadro com horário absurdo não pode definir o começo do arquivo nem o intervalo entre os quadros.
    start = next((value for value in head if 0 <= end - value <= _LONGEST_SECONDS), end)
    seen = [value for value in tail if value >= start]
    # O último quadro também dura alguma coisa: usa o intervalo médio entre os quadros vistos.
    frame = (end - min(seen)) / (len(seen) - 1) if len(seen) > 1 else 0.04
    return start, end + min(frame, 1.0)


def keyframe_before(path: Path, offset: float) -> float:
    """Posição, em segundos desde o começo do arquivo, do último quadro-chave até ``offset``.

    Um vídeo copiado sem recodificar só pode começar em um quadro-chave.
    """
    first, best = None, 0.0
    for time, key in video_frames(path.read_bytes()):
        if first is None:
            first = time
        elapsed = (time - first) % WRAP_SECONDS
        if elapsed > offset + 0.001:
            break
        if key:
            best = elapsed
    return best
