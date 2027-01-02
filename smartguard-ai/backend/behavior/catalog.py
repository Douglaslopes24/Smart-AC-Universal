"""Os comportamentos que o sistema procura, e o que cada um quer dizer."""

from dataclasses import dataclass
from typing import Literal

from backend.risk_engine.levels import Level

# Detecção: algo foi visto. Suspeita: um comportamento foi medido. Confirmado: o fato se manteve o bastante.
Stage = Literal["detection", "suspicion", "confirmed"]
STAGES: dict[Stage, str] = {"detection": "Detecção", "suspicion": "Suspeita", "confirmed": "Confirmado"}
# De onde vem o acontecimento: de como alguém se move, ou do ambiente (fogo, fumaça, água e sensores).
Family = Literal["behavior", "environment"]


@dataclass(frozen=True, slots=True)
class Behavior:
    key: str
    label: str
    description: str
    # Nível quando não há uma zona para dizer qual é.
    level: Level = "attention"
    # Método que ainda não foi validado com vídeo real suficiente. Nunca chega a "confirmado" sozinho.
    experimental: bool = False
    family: Family = "behavior"
    # Nome depois de confirmado, quando o de antes diz que é só uma possibilidade.
    confirmed: str = ""


# Idas e vindas: os comportamentos da página de padrões.
REPEATING = ("repeated", "approaches", "pacing", "roaming", "touring")

BEHAVIORS: dict[str, Behavior] = {
    item.key: item
    for item in (
        Behavior(
            "intrusion", "Entrada em área restrita", "Alguém está dentro de uma zona protegida.", level="suspect"
        ),
        Behavior("crossing", "Cruzamento de perímetro", "Alguém passou por uma linha virtual.", level="suspect"),
        Behavior("wrong_way", "Sentido contrário", "Alguém andou contra a direção permitida da zona."),
        Behavior("running", "Corrida em área restrita", "Alguém correu dentro de uma zona protegida."),
        Behavior(
            "restricted_dwell", "Permanência em área restrita", "Alguém continua dentro de uma zona protegida."
        ),
        Behavior(
            "access_dwell", "Parada diante de um acesso", "Alguém ficou em frente a uma porta, portão ou janela."
        ),
        Behavior(
            "dwell", "Permanência acima do limite", "Alguém ficou em uma zona por mais tempo do que o permitido."
        ),
        Behavior("standing", "Parada por muito tempo", "Alguém ficou no mesmo lugar por muito tempo."),
        Behavior("pacing", "Vai e vem", "Alguém andou de um lado para o outro no mesmo lugar."),
        Behavior(
            "approaches", "Aproximações repetidas", "Alguém chegou perto da mesma zona e se afastou várias vezes."
        ),
        Behavior(
            "repeated", "Passagens repetidas", "Alguém com roupa parecida passou várias vezes pela mesma zona."
        ),
        Behavior("roaming", "Circulação por várias áreas", "Alguém passou por várias zonas em pouco tempo."),
        Behavior(
            "touring",
            "Circulação por várias câmeras",
            "Alguém sozinho no local andou por várias câmeras e voltou a alguma delas.",
        ),
        Behavior("vehicle", "Aproximação de veículo", "Um veículo chegou e parou em uma zona.", level="info"),
        Behavior(
            "unusual", "Movimento fora do comum", "Alguém apareceu em um horário em que quase nunca há ninguém."
        ),
        Behavior(
            "climbing",
            "Possível escalada",
            "Alguém subiu ou desceu cerca de um metro ou mais no mesmo lugar, como quem passa por cima de um muro.",
            level="suspect",
            experimental=True,
        ),
    )
}
