"""Fogo: chamas se mexem o tempo todo e continuam no lugar. Uma lâmpada, um pôr do sol ou um cartaz, não."""

from backend.environmental.evidence import Region, Timing
from backend.environmental.judgement import Demand, Sensitivity
from backend.environmental.verdict import Verdict

TIMING = Timing(settle=2.0, habit=1800, forget=7 * 86_400)
DEMANDS: dict[Sensitivity, Demand] = {
    "low": Demand(floor=0.45, peak=0.8, seconds=8, stir=3.0),
    "normal": Demand(floor=0.35, peak=0.6, seconds=4, stir=1.5),
    "high": Demand(floor=0.25, peak=0.45, seconds=2, stir=0.8),
}


def assess(region: Region, burning: bool) -> Verdict:
    return Verdict("critical")
