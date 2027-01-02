"""Como vai cada integração, para o painel. Um serviço escreve e a API lê."""

from typing import Any

# Situação da conexão com o Home Assistant e os sensores que existem lá. Vencem se ninguém renovar.
STATUS_KEY = "sg:integration:home_assistant"
FOUND_KEY = "sg:integration:home_assistant:sensors"
FRESH_SECONDS = 90

# A ligação por MQTT: situação, o que já foi contado de cada incidente e o último alerta, com a foto enviada ou não.
MQTT_STATUS_KEY = "sg:integration:mqtt"
MQTT_TOLD_KEY = "sg:integration:mqtt:told"
MQTT_LAST_KEY = "sg:integration:mqtt:last"
TEST = "integration.test"

# "off" (desligada), "connecting", "online", "error" ou "unknown" (o serviço não está respondendo).
UNKNOWN: dict[str, Any] = {"state": "unknown", "detail": None, "version": None, "since": None}
