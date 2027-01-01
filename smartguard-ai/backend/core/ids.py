"""Identificadores UUIDv7 (RFC 9562): únicos e ordenáveis pelo momento de criação."""

import hashlib
import os
import threading
import time
import uuid

_lock = threading.Lock()
_last_ms = 0
_seq = 0


def uuid7() -> uuid.UUID:
    global _last_ms, _seq
    with _lock:
        now = time.time_ns() // 1_000_000
        if now > _last_ms:
            _last_ms = now
            _seq = int.from_bytes(os.urandom(2)) & 0x7FF
        else:
            _seq += 1
            if _seq > 0xFFF:
                _last_ms += 1
                _seq = 0
        ms, seq = _last_ms, _seq
    rand = int.from_bytes(os.urandom(8)) & ((1 << 62) - 1)
    return uuid.UUID(int=(ms << 80) | (0x7 << 76) | (seq << 64) | (0b10 << 62) | rand)


def named_uuid7(seconds: float, *name: object) -> uuid.UUID:
    """O mesmo acontecimento dá sempre o mesmo identificador: processado de novo, ele não é gravado duas vezes."""
    digest = int.from_bytes(hashlib.sha256("\0".join(map(str, name)).encode()).digest()[:10])
    high, low = (digest >> 62) & 0xFFF, digest & ((1 << 62) - 1)
    return uuid.UUID(int=(round(seconds * 1000) << 80) | (0x7 << 76) | (high << 64) | (0b10 << 62) | low)
