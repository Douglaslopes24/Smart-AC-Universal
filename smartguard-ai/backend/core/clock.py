"""Horários. Internamente tudo é UTC com fuso explícito."""

from datetime import UTC, datetime


def utcnow() -> datetime:
    return datetime.now(UTC)
