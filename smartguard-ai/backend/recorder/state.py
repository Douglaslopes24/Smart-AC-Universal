"""Situação da gravação de cada câmera e do disco, escrita pelo serviço ``recorder``."""

from backend.core.board import StatusBoard

UNKNOWN = {"state": "unknown", "since": None, "detail": None, "last_at": None, "kbps": None}
board = StatusBoard("sg:recorder", UNKNOWN)
STORAGE_KEY = "sg:storage"
