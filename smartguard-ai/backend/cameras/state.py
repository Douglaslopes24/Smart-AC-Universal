"""Situação das câmeras, escrita pelo serviço ``cameras``."""

from backend.core.board import StatusBoard

UNKNOWN = {"status": "unknown", "since": None, "code": None, "reason": None, "kbps": None}
board = StatusBoard("sg:cameras", UNKNOWN)
