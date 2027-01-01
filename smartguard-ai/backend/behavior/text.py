"""Diz em português o que aconteceu e com que números. O mesmo texto vai para o painel e para as mensagens."""

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from backend.behavior.catalog import BEHAVIORS

_WHO = {
    "person": "Uma pessoa", "car": "Um carro", "truck": "Um caminhão", "bus": "Um ônibus",
    "motorcycle": "Uma moto", "bicycle": "Uma bicicleta", "dog": "Um cachorro", "cat": "Um gato",
    "bird": "Um pássaro", "horse": "Um cavalo", "cow": "Uma vaca", "sheep": "Uma ovelha",
    "backpack": "Uma mochila", "handbag": "Uma bolsa", "suitcase": "Uma mala",
}  # fmt: skip
Details = Mapping[str, Any]
# Logo na entrada, dizer "está lá há 1 s" não ajuda ninguém.
_WORTH_TELLING = 5


def duration(seconds: float) -> str:
    """Duas medidas, no máximo: ``1 min 20 s``, ``2 h 5 min``."""
    total = max(0, round(seconds))
    hours, minutes, rest = total // 3600, total % 3600 // 60, total % 60
    parts = [(hours, "h"), (minutes, "min")] if hours else [(minutes, "min"), (rest, "s")]
    return " ".join(f"{value} {unit}" for value, unit in parts if value) or "0 s"


def listed(names: Sequence[str]) -> str:
    return " e ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 1 else "".join(names)


def _stayed(d: Details) -> str:
    """Quem ainda está lá "está há", e quem já saiu "ficou"."""
    return f"{'está há' if d['active'] else 'ficou'} {duration(d['seconds'])}"


def _intrusion(who: str, zone: str, d: Details) -> str:
    text = f"{who} entrou em {zone}."
    if not d["active"]:
        text = f"{who} entrou em {zone} e ficou {duration(d['seconds'])}."
    elif d["seconds"] >= _WORTH_TELLING:
        text = f"{who} entrou em {zone} e está lá há {duration(d['seconds'])}."
    if "entry" not in d:
        return text
    return text + (f" Veio por “{d['entry']}”." if d["entry"] else " Não passou por uma zona de entrada.")


def _crossing(who: str, zone: str, d: Details) -> str:
    origin, destination = ("A", "B") if d["side"] == "ab" else ("B", "A")
    return f"{who} passou por {zone} do lado {origin} para o lado {destination}."


def _wrong_way(who: str, zone: str, d: Details) -> str:
    if d.get("exit"):
        return f"{who} entrou por {zone}, que é só de saída."
    return f"{who} andou em {zone} contra a direção permitida."


def _running(who: str, zone: str, d: Details) -> str:
    return f"{who} correu em {zone} por {duration(d['seconds'])}, a cerca de {round(d['speed'] * 3.6)} km/h."


def _dwell(who: str, zone: str, d: Details) -> str:
    return f"{who} {_stayed(d)} em {zone}. O limite é {duration(d['limit'])}."


def _access_dwell(who: str, zone: str, d: Details) -> str:
    return f"{who} {_stayed(d)} diante de {zone}. O limite é {duration(d['limit'])}."


def _standing(who: str, _: str, d: Details) -> str:
    return f"{who} {_stayed(d)} no mesmo lugar. O limite é {duration(d['limit'])}."


def _pacing(who: str, _: str, d: Details) -> str:
    return f"{who} andou de um lado para o outro: virou {d['turns']} vezes em {duration(d['seconds'])}."


def _approaches(who: str, zone: str, d: Details) -> str:
    return f"{who} chegou perto de {zone} {d['count']} vezes em {duration(d['seconds'])}, sem sair de vista."


def _repeated(who: str, zone: str, d: Details) -> str:
    way = {"same": ", sempre para o mesmo lado", "back": ", indo e voltando"}.get(d.get("way") or "", "")
    known = f"passou {d['count']} vezes por {zone} em {duration(d['seconds'])}{way}"
    interval = f"Intervalo médio: {duration(d['interval'])}."
    if d.get("in_sight"):
        return f"{who} {known}, sem sair de vista. {interval}"
    return f"Alguém com roupa parecida {known}. {interval} Pode não ser a mesma pessoa."


def _roaming(who: str, _: str, d: Details) -> str:
    return f"{who} circulou por {listed(d['areas'])} em {duration(d['seconds'])}, voltando a uma das zonas."


def _vehicle(who: str, zone: str, _: Details) -> str:
    return f"{who} chegou e parou em {zone}."


def _unusual(who: str, _: str, d: Details) -> str:
    busy = d["busy"]
    seen = f"só {busy} tiveram" if busy > 1 else "só 1 teve" if busy else "nenhum teve"
    hours = f"entre {d['hour']}h e {(d['hour'] + 1) % 24}h"
    return f"{who} apareceu {hours}. Em {d['days']} dias observados, {seen} gente nesse horário."


def _climbing(who: str, _: str, d: Details) -> str:
    did = {"up": "subiu", "down": "desceu", "over": "subiu e desceu"}[d["way"]]
    return f"{who} {did} cerca de {f'{d["meters"]:.1f}'.replace('.', ',')} m no mesmo lugar."


_TEXTS: dict[str, Callable[[str, str, Details], str]] = {
    "intrusion": _intrusion, "crossing": _crossing, "wrong_way": _wrong_way, "running": _running,
    "restricted_dwell": _dwell, "access_dwell": _access_dwell, "dwell": _dwell, "standing": _standing,
    "pacing": _pacing, "approaches": _approaches, "repeated": _repeated, "roaming": _roaming,
    "vehicle": _vehicle, "unusual": _unusual, "climbing": _climbing,
}  # fmt: skip


def describe(rule: str, kind: str, details: Details, zone: str | None, *, active: bool = False) -> str:
    """``active``: o acontecimento ainda não terminou."""
    who = _WHO.get(kind, "Algo")
    try:
        return _TEXTS[rule](who, f"“{zone}”" if zone else "uma zona apagada", {**details, "active": active})
    except (KeyError, TypeError, ValueError):
        # Registro de outra versão do sistema, com números que esta não conhece.
        known = BEHAVIORS.get(rule)
        return known.description if known else "Comportamento registrado por outra versão do sistema."


def title(rule: str, zone: str | None) -> str:
    known = BEHAVIORS.get(rule)
    label = known.label if known else "Comportamento"
    return f"{label}: {zone}" if zone else label
