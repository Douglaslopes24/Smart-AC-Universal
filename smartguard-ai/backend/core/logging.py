"""Logs estruturados. Senhas e tokens são removidos antes de qualquer escrita."""

import json
import logging
import re
import sys
from collections.abc import Callable
from datetime import UTC, datetime

_REDACTIONS: list[tuple[re.Pattern[str], str]] = [
    # rtsp://usuario:senha@host
    (re.compile(r"(?P<s>[a-z][a-z0-9+.\-]*://)[^/\s:@]*:[^/\s]*@(?=[^/\s@]+)", re.I), r"\g<s>***:***@"),
    # ?password=123 e o formato dos DVRs XMEye: user=admin_password=123_channel=1
    (
        re.compile(
            r"(?i)(pass(?:word|wd)?|pwd|senha|token|secret|api_?key)(=|%3D)"
            r"[^&\s\"'/]+?(?=_(?:channel|stream)=|[&\s\"'/]|$)"
        ),
        r"\1\2***",
    ),
    (re.compile(r'(?i)("(?:[a-z_]*(?:password|senha|token|secret)|api_?key)"\s*:\s*)"[^"]*"'), r'\1"***"'),
    # https://api.telegram.org/bot123456:ABC-DEF/sendMessage
    (re.compile(r"\bbot\d{5,}:[A-Za-z0-9_\-]{20,}"), "bot***"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=\-]{8,}"), r"\1 ***"),
]
_SENSITIVE_KEY = re.compile(r"(?i)(pass(word|wd)?|senha|token|secret|authorization|cookie|api_?key)")
_STANDARD = set(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName", "color_message"}


def redact(text: str) -> str:
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


def _clean(value: object) -> object:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {str(k): _clean_item(str(k), v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [_clean(v) for v in value]
    if isinstance(value, int | float | bool) or value is None:
        return value
    return redact(str(value))


def _clean_item(key: str, value: object) -> object:
    if isinstance(value, str) and value and _SENSITIVE_KEY.search(key):
        return "***"
    return _clean(value)


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def to_dict(self, record: logging.LogRecord) -> dict[str, object]:
        data: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "service": self.service,
            "logger": record.name,
            "message": redact(record.getMessage()),
        }
        extra = {
            k: _clean_item(k, v) for k, v in vars(record).items() if k not in _STANDARD and not k.startswith("_")
        }
        if extra:
            data["context"] = extra
        if record.exc_info:
            data["exception"] = redact(self.formatException(record.exc_info))
        return data

    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(self.to_dict(record), ensure_ascii=False, default=str)


class TextFormatter(JsonFormatter):
    def format(self, record: logging.LogRecord) -> str:
        data = self.to_dict(record)
        ctx = " ".join(f"{k}={v}" for k, v in data.get("context", {}).items())  # type: ignore[union-attr]
        line = f"{data['ts']} {data['level']:<7} {data['service']}: {data['message']} {ctx}".rstrip()
        return f"{line}\n{data['exception']}" if "exception" in data else line


class ForwardHandler(logging.Handler):
    """Entrega avisos e erros para um destino em memória. O worker os envia ao Redis em lote."""

    def __init__(self, service: str, sink: Callable[[dict[str, object]], None]) -> None:
        super().__init__(level=logging.WARNING)
        self._formatter = JsonFormatter(service)
        self._sink = sink

    def emit(self, record: logging.LogRecord) -> None:
        if getattr(record, "_no_forward", False):
            return
        try:
            self._sink(self._formatter.to_dict(record))
        except Exception:
            self.handleError(record)


def setup_logging(service: str, level: str = "INFO", fmt: str = "json") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service) if fmt == "json" else TextFormatter(service))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    logging.getLogger("uvicorn.access").disabled = True
    for noisy in ("httpx", "httpcore", "asyncio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
