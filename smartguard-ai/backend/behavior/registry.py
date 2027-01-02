"""Tudo o que pode virar um acontecimento, venha de que módulo vier.

O histórico, o vídeo e os avisos são os mesmos para todos.
"""

from backend.behavior.catalog import BEHAVIORS, Behavior
from backend.environmental.catalog import EVENTS

OCCURRENCES: dict[str, Behavior] = {**BEHAVIORS, **EVENTS}
