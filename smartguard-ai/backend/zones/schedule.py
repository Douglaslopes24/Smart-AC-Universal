"""Dias e horários em que algo vale, no relógio do local."""

from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, field_validator

Clock = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


class Schedule(BaseModel):
    """Uma faixa de horário. Terminando antes de começar, ela passa da meia-noite e pertence ao dia do começo."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    # 0 é segunda-feira e 6 é domingo.
    days: tuple[Annotated[int, Field(ge=0, le=6)], ...] = Field(default=tuple(range(7)), min_length=1)
    start: Clock
    end: Clock

    @field_validator("days")
    @classmethod
    def _ordered(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        return tuple(sorted(set(value)))

    def covers(self, moment: datetime) -> bool:
        now, start, end = f"{moment:%H:%M}", self.start, self.end
        today = moment.weekday()
        if start < end:
            return today in self.days and start <= now < end
        return (today in self.days and now >= start) or ((today - 1) % 7 in self.days and now < end)


Schedules = Annotated[tuple[Schedule, ...], Field(max_length=14)]
_stored: TypeAdapter[tuple[Schedule, ...]] = TypeAdapter(tuple[Schedule, ...])


def stored(value: Sequence[Any]) -> tuple[Schedule, ...]:
    """As faixas guardadas no banco."""
    return _stored.validate_python(value)


def covered(schedules: Sequence[Schedule], moment: datetime) -> bool:
    """``moment`` já no fuso do local. Sem nenhuma faixa, vale sempre."""
    return not schedules or any(schedule.covers(moment) for schedule in schedules)
