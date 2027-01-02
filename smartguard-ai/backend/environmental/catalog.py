"""Os perigos do ambiente: o que se procura na imagem e o que os sensores físicos avisam.

A imagem nunca substitui um detector certificado. Por isso o que vem só dela é sempre "possível": quem confirma é um
sensor. Outra câmera do mesmo lugar que veja a mesma coisa reforça, mas pode se enganar pelo mesmo motivo.
"""

from dataclasses import dataclass
from typing import Literal

from backend.behavior.catalog import Behavior
from backend.risk_engine.levels import Level

# O que o modelo de imagem reconhece, na ordem em que ele responde.
Hazard = Literal["fire", "smoke", "water"]
HAZARDS: tuple[Hazard, ...] = ("fire", "smoke", "water")
HAZARD_LABELS: dict[Hazard, str] = {"fire": "Fogo", "smoke": "Fumaça", "water": "Água"}

SensorKey = Literal["smoke", "heat", "gas", "co", "temperature", "leak", "flood"]


@dataclass(frozen=True, slots=True)
class SensorKind:
    """Um tipo de sensor físico."""

    key: SensorKey
    label: str
    # Acontecimento que ele gera.
    rule: str
    level: Level
    # Perigos vistos pela câmera que este sensor confirma.
    confirms: frozenset[Hazard] = frozenset()
    # Mede um número e aciona acima de um limite. Os outros só dizem se acionaram ou não.
    numeric: bool = False


SENSOR_KINDS: dict[str, SensorKind] = {
    kind.key: kind
    for kind in (
        SensorKind("smoke", "Fumaça", "smoke_sensor", "critical", frozenset({"fire", "smoke"})),
        SensorKind("heat", "Calor", "heat_sensor", "critical", frozenset({"fire", "smoke"})),
        SensorKind("gas", "Gás", "gas_sensor", "critical"),
        SensorKind("co", "Monóxido de carbono", "co_sensor", "critical", frozenset({"fire", "smoke"})),
        SensorKind(
            "temperature",
            "Temperatura",
            "temperature_sensor",
            "suspect",
            frozenset({"fire", "smoke"}),
            numeric=True,
        ),
        SensorKind("leak", "Vazamento de água", "leak_sensor", "suspect", frozenset({"water"})),
        SensorKind("flood", "Inundação", "flood_sensor", "critical", frozenset({"water"})),
    )
}

# Ajuste de cada perigo em uma câmera.
Watchfulness = Literal["off", "low", "normal", "high"]

EVENTS: dict[str, Behavior] = {
    item.key: item
    for item in (
        Behavior(
            "fire", "Possível fogo",
            "A imagem mostra algo parecido com chamas, que se mexe e continua no mesmo lugar.",
            level="critical", family="environment", confirmed="Fogo confirmado",
        ),
        Behavior(
            "smoke", "Possível fumaça",
            "A imagem mostra algo parecido com fumaça, que não costuma estar ali.",
            level="suspect", family="environment", confirmed="Fumaça confirmada",
        ),
        Behavior(
            "water", "Possível acúmulo de água",
            "Apareceu algo parecido com água onde o chão costuma estar seco.",
            level="attention", family="environment", confirmed="Acúmulo de água confirmado",
        ),
        Behavior(
            "smoke_sensor", "Sensor de fumaça acionado", "Um sensor físico detectou fumaça.",
            level="critical", family="environment",
        ),
        Behavior(
            "heat_sensor", "Sensor de calor acionado", "Um sensor físico detectou calor.",
            level="critical", family="environment",
        ),
        Behavior(
            "gas_sensor", "Sensor de gás acionado", "Um sensor físico detectou gás.",
            level="critical", family="environment",
        ),
        Behavior(
            "co_sensor", "Monóxido de carbono detectado", "Um sensor físico detectou monóxido de carbono.",
            level="critical", family="environment",
        ),
        Behavior(
            "temperature_sensor", "Temperatura acima do limite", "Um sensor físico passou do limite escolhido.",
            level="suspect", family="environment",
        ),
        Behavior(
            "leak_sensor", "Vazamento de água detectado", "Um sensor físico encostou em água.",
            level="suspect", family="environment",
        ),
        Behavior(
            "flood_sensor", "Inundação detectada", "Um sensor físico ficou dentro da água.",
            level="critical", family="environment",
        ),
    )
}  # fmt: skip
