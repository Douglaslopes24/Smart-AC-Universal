"""O que o serviço ``notifier`` e o painel contam um ao outro, pelo Redis."""

from typing import Any

# Conversas que escreveram para o robô há pouco: no painel, a pessoa escolhe em vez de copiar um número.
CHATS_KEY = "sg:telegram:chats"
CHATS_SECONDS = 24 * 3600
# Por quanto tempo vale o endereço que o painel mostra para abrir o robô.
INVITE_SECONDS = 3600
FRESH_SECONDS = 90

# "off" (desligado), "connecting", "online", "error" ou "unknown" (o serviço não está respondendo).
UNKNOWN: dict[str, Any] = {"state": "unknown", "detail": None, "since": None, "simulation": False, "info": {}}

CHANGED = "notification.updated"
# A fila tem novidade: um teste pedido no painel, ou uma mensagem para tentar de novo.
QUEUED = "notification.queued"
# Alguém pediu no painel que os modelos do WhatsApp sejam criados na conta. O pedido fica guardado, porque o serviço
# pode estar religando, e a notícia o apressa.
TEMPLATES_KEY = "sg:whatsapp:templates"
TEMPLATES_WANTED = "notification.templates"


def status_key(channel: str) -> str:
    return f"sg:integration:{channel}"


def invite_key(code: str) -> str:
    """Quem chega ao robô por este código é quem está com o painel aberto."""
    return f"sg:telegram:invite:{code}"
