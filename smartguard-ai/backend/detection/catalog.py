"""O que o sistema reconhece em uma imagem."""

from dataclasses import dataclass
from typing import Literal

Group = Literal["person", "vehicle", "motorcycle", "bicycle", "animal", "object"]
GROUPS: tuple[Group, ...] = ("person", "vehicle", "motorcycle", "bicycle", "animal", "object")


@dataclass(frozen=True, slots=True)
class Kind:
    # Mesmo nome usado pelos modelos treinados com o conjunto COCO.
    key: str
    group: Group
    # Altura típica em metros. É a régua que permite estimar velocidade sem calibrar a câmera.
    height: float


KINDS: dict[str, Kind] = {
    kind.key: kind
    for kind in (
        Kind("person", "person", 1.7),
        Kind("car", "vehicle", 1.5),
        Kind("truck", "vehicle", 2.8),
        Kind("bus", "vehicle", 3.0),
        Kind("motorcycle", "motorcycle", 1.2),
        Kind("bicycle", "bicycle", 1.1),
        Kind("dog", "animal", 0.55),
        Kind("cat", "animal", 0.3),
        Kind("bird", "animal", 0.25),
        Kind("horse", "animal", 1.6),
        Kind("cow", "animal", 1.4),
        Kind("sheep", "animal", 0.8),
        Kind("backpack", "object", 0.5),
        Kind("handbag", "object", 0.3),
        Kind("suitcase", "object", 0.6),
    )
}


def kinds_of(groups: list[Group] | tuple[Group, ...]) -> frozenset[str]:
    return frozenset(kind.key for kind in KINDS.values() if kind.group in groups)
