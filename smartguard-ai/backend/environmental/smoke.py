"""Fumaça: se espalha devagar e não tem borda. É o que mais se confunde com neblina, vapor e nuvem."""

from backend.environmental.evidence import Region, Timing
from backend.environmental.judgement import Demand, Sensitivity
from backend.environmental.verdict import Verdict

# Uma chaminé ou um céu nublado ficam no mesmo lugar por horas: viram parte da cena.
TIMING = Timing(settle=3.0, habit=1800, forget=7 * 86_400)
DEMANDS: dict[Sensitivity, Demand] = {
    "low": Demand(floor=0.5, peak=0.85, seconds=20, stir=0.6, area=0.02),
    "normal": Demand(floor=0.4, peak=0.7, seconds=8, stir=0.3, area=0.01),
    "high": Demand(floor=0.3, peak=0.5, seconds=4, area=0.005),
}
# A imagem inteira branca de uma vez é mais provável ser neblina, ou a lente embaçada, do que fumaça.
WHOLE = 0.85


def assess(region: Region, burning: bool) -> Verdict:
    """``burning``: a mesma câmera também vê fogo."""
    if burning:
        return Verdict("critical")
    return Verdict("attention", {"whole": True}) if region.area >= WHOLE else Verdict("suspect")
