"""Como vai cada integração, para o painel. Um serviço escreve e a API lê."""

from typing import Any

# Situação da conexão com o Home Assistant e os sensores que existem lá. Vencem se ninguém renovar.
STATUS_KEY = "sg:integration:home_assistant"
FOUND_KEY = "sg:integration:home_assistant:sensors"
FRESH_SECONDS = 90

# "off" (desligada), "connecting", "online", "error" ou "unknown" (o serviço não está respondendo).
UNKNOWN: dict[str, Any] = {"state": "unknown", "detail": None, "version": None, "since": None}
