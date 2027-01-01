"""Os tipos de zona e o que cada um observa."""

from dataclasses import dataclass
from typing import Literal

Kind = Literal["protected", "watch", "ignore", "access", "line", "dwell", "entry", "exit"]
# Lado permitido de uma linha: de A para B ou de B para A. A é a esquerda de quem percorre a linha.
Side = Literal["ab", "ba"]
Sensitivity = Literal["low", "normal", "high"]


@dataclass(frozen=True, slots=True)
class ZoneKind:
    key: Kind
    label: str
    # Linha, e não área fechada.
    line: bool = False


ZONE_KINDS: dict[str, ZoneKind] = {
    kind.key: kind
    for kind in (
        ZoneKind("protected", "Zona protegida"),
        ZoneKind("watch", "Zona de observação"),
        ZoneKind("ignore", "Zona ignorada"),
        ZoneKind("access", "Zona de acesso"),
        ZoneKind("line", "Linha virtual", line=True),
        ZoneKind("dwell", "Zona de permanência"),
        ZoneKind("entry", "Zona de entrada"),
        ZoneKind("exit", "Zona de saída"),
    )
}
