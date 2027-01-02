"""Pedaços de texto em português usados por vários módulos."""

from collections.abc import Sequence


def duration(seconds: float) -> str:
    """Duas medidas, no máximo: ``1 min 20 s``, ``2 h 5 min``."""
    total = max(0, round(seconds))
    hours, minutes, rest = total // 3600, total % 3600 // 60, total % 60
    parts = [(hours, "h"), (minutes, "min")] if hours else [(minutes, "min"), (rest, "s")]
    return " ".join(f"{value} {unit}" for value, unit in parts if value) or "0 s"


def listed(names: Sequence[str]) -> str:
    return " e ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 1 else "".join(names)


def number(value: float, decimals: int = 1) -> str:
    """Com vírgula, e sem casas que não dizem nada: ``38``, ``38,5``."""
    text = f"{value:.{decimals}f}".replace(".", ",")
    return text.rstrip("0").rstrip(",") if "," in text else text
