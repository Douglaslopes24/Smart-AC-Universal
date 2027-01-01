"""Diz em português o que aconteceu no ambiente e com que números."""

from collections.abc import Callable, Mapping
from typing import Any

from backend.core.words import duration, listed, number

Details = Mapping[str, Any]


def _share(area: float) -> str:
    """Parte da imagem. Abaixo de 1 %, o número só confunde."""
    return f"{round(area * 100)} % da imagem" if area >= 0.01 else "menos de 1 % da imagem"


def _support(d: Details) -> str:
    """Quem mais percebeu a mesma coisa."""
    told = ""
    for kind, one, many in (
        ("sensor", ("O sensor", "também acionou"), ("Os sensores", "também acionaram")),
        ("camera", ("A câmera", "também percebe"), ("As câmeras", "também percebem")),
    ):
        names = [f"“{item['name']}”" for item in d.get("witnesses") or () if item["kind"] == kind]
        if names:
            who, did = many if len(names) > 1 else one
            told += f" {who} {listed(names)} {did}."
    return told


def _habit(d: Details) -> str:
    return " Como continuou igual, passou a ser tratado como parte da cena." if d.get("usual") else ""


def _seen(what: str) -> Callable[[str, str, Details], str]:
    def text(_: str, __: str, d: Details) -> str:
        place = f" {d['where']}" if d.get("where") else ""
        if d["active"]:
            told = f"{what} aparece{place} há {duration(d['seconds'])} e ocupa {_share(d['area'])}."
        else:
            told = f"{what} apareceu{place} por {duration(d['seconds'])} e ocupou {_share(d['area'])}."
        if d.get("whole"):
            told += " A imagem inteira mudou: também pode ser neblina ou a lente embaçada."
        return told + _habit(d) + _support(d)

    return text


def _water(_: str, __: str, d: Details) -> str:
    place = f" {d['where']}" if d.get("where") else ""
    verb, when = ("há", "ocupa") if d["active"] else ("por", "ocupou")
    return (
        (
            f"Apareceu algo parecido com água{place}, onde o chão costuma estar seco, {verb} "
            f"{duration(d['seconds'])}. {when.capitalize()} {_share(d['area'])}."
        )
        + _habit(d)
        + _support(d)
    )


def _sensor(_: str, __: str, d: Details) -> str:
    name = f"“{d['sensor']}”"
    if d["active"]:
        since = f"está acionado há {duration(d['seconds'])}" if d["seconds"] >= 1 else "acabou de acionar"
        return f"O sensor {name} {since}." + _support(d)
    return f"O sensor {name} ficou acionado por {duration(d['seconds'])}." + _support(d)


def _temperature(_: str, __: str, d: Details) -> str:
    unit = d.get("unit") or "°C"
    return (
        f"O sensor “{d['sensor']}” marcou {number(d['value'])} {unit}. O limite é {number(d['limit'])} {unit}."
    ) + _support(d)


TEXTS: dict[str, Callable[[str, str, Details], str]] = {
    "fire": _seen("Algo parecido com fogo"), "smoke": _seen("Algo parecido com fumaça"), "water": _water,
    "smoke_sensor": _sensor, "heat_sensor": _sensor, "gas_sensor": _sensor, "co_sensor": _sensor,
    "leak_sensor": _sensor, "flood_sensor": _sensor, "temperature_sensor": _temperature,
}  # fmt: skip
