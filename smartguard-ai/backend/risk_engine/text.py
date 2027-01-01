"""O nome de um incidente e a explicação da nota, em português."""

from collections.abc import Mapping
from typing import Any

from backend.behavior.registry import OCCURRENCES
from backend.core.words import listed
from backend.risk_engine.assessment import Assessment
from backend.risk_engine.levels import LABELS, at_least

_PERIMETER = frozenset({"intrusion", "crossing", "climbing"})


def heading(found: Assessment, lead_title: str) -> str:
    """O nome do incidente. Só fala em invasão quando alguém passou de onde não podia e a nota chegou a crítica."""
    rules = {fact.rule for fact in found.counted}
    if rules & _PERIMETER and found.level == "critical":
        return "Possível tentativa de invasão"
    if len(rules) > 1 and not rules & _PERIMETER and at_least(found.level, "suspect") and _is_people(found):
        return "Comportamento suspeito"
    return lead_title


def _is_people(found: Assessment) -> bool:
    return OCCURRENCES[found.lead.rule].family == "behavior"


def explain(reason: Mapping[str, Any]) -> str:
    """Uma linha da explicação, sem os pontos."""
    key = reason["key"]
    try:
        if key in OCCURRENCES:
            return _occurrence(OCCURRENCES[key].label, reason)
        return _ADJUSTMENTS[key](reason)
    except (KeyError, TypeError):
        # Gravado por outra versão do sistema.
        return "Critério de outra versão do sistema"


def _occurrence(label: str, reason: Mapping[str, Any]) -> str:
    places = listed([f"“{place}”" for place in reason["places"]])
    text = f"{label} em {places}" if places else label
    if reason["times"] > 1:
        text += f", {reason['times']} vezes. Conta uma só"
    if reason.get("brief"):
        text += ". Vale metade, porque durou pouco"
    return text


_ADJUSTMENTS = {
    "level": lambda r: f"Completa o mínimo do nível {LABELS[r['level']]}, escolhido para “{r['place']}”",
    "cameras": lambda r: f"Percebido por {len(r['names'])} câmeras: {listed(r['names'])}",
    "people": lambda r: f"{r['count']} pessoas ao mesmo tempo",
    "camera": lambda r: f"Ajuste da câmera “{r['name']}”",
    "period": lambda r: f"Horário “{r['name']}”, das {r['start']} às {r['end']}",
    "experimental": lambda _: "Um reconhecimento experimental, sozinho, não torna o incidente crítico",
    "most": lambda _: "A nota vai até 100",
    "least": lambda _: "A nota não fica abaixo de 0",
    "others": lambda r: (
        f"Mais {r['times']} acontecimentos, de outras pessoas, não somam pontos"
        if r["times"] > 1 else "Mais 1 acontecimento, de outra pessoa, não soma pontos"
    ),
}  # fmt: skip
