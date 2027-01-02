"""Por onde a análise de imagens e os sensores falam com quem decide."""

from backend.core.board import StatusBoard

# Uma mensagem por imagem em que o modelo opinou, com o que ele viu, e uma por mudança de um sensor.
STREAM = "sg:environment"
STREAM_LENGTH = 20_000
STREAM_SECONDS = 2 * 3600

# O que cada sensor marca agora: "on", "off", "silent" (não responde), "missing" (não existe mais de onde vinha) ou
# "unknown" (sem contato com o sistema que o lê).
UNKNOWN = {"state": "unknown", "value": None, "changed_at": None}
sensors = StatusBoard("sg:sensors", UNKNOWN)
