"""Situação da análise de cada câmera e do conjunto, escrita pelo serviço ``vision``."""

from backend.core.board import StatusBoard

UNKNOWN = {
    "state": "unknown", "since": None, "detail": None, "fps": None, "analysed": None, "ms": None, "counts": {},
    # Observação do ambiente: situação e a maior certeza de cada perigo agora. Nulo quando está desligada.
    "around": None,
}  # fmt: skip
board = StatusBoard("sg:vision", UNKNOWN)
# Modelo em uso, equipamento e carga.
ENGINE_KEY = "sg:vision:engine"
# Medida do chão que cada câmera aprendeu. Ver ``backend.tracking.ground``.
GROUND_KEY = "sg:vision:ground"
# Uma mensagem por imagem analisada com alguém em cena. É o que alimenta o motor de comportamento e o painel.
STREAM = "sg:tracks"
STREAM_LENGTH = 20_000
# As mensagens trazem as cores da roupa de cada um. Ninguém precisa delas depois deste prazo, e elas são apagadas.
STREAM_SECONDS = 2 * 3600
