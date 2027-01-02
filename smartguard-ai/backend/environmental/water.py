"""Água onde não costuma haver: poça que cresce, piso coberto, rua alagada.

O que importa é a mudança. O que já estava lá quando a câmera foi ligada (uma piscina, um lago) é parte da cena.
"""

from backend.environmental.evidence import Region, Timing
from backend.environmental.judgement import Demand, Sensitivity
from backend.environmental.verdict import Verdict

TIMING = Timing(settle=15.0, habit=6 * 3600, forget=3 * 86_400, learn_first=600)
DEMANDS: dict[Sensitivity, Demand] = {
    "low": Demand(floor=0.55, peak=0.8, seconds=300, area=0.04),
    "normal": Demand(floor=0.45, peak=0.65, seconds=120, area=0.02),
    "high": Demand(floor=0.35, peak=0.5, seconds=45, area=0.01),
}
# A partir desta parte da imagem, não é mais uma poça.
FLOOD = 0.15


def assess(region: Region, burning: bool) -> Verdict:
    return Verdict("suspect" if region.area >= FLOOD else "attention")
