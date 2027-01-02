"""Incidentes: acontecimentos do mesmo lugar e da mesma hora, com uma nota de risco e o que uma pessoa concluiu."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Uuid, func, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.database.base import Base, IdMixin

_LEVELS = "('info', 'attention', 'suspect', 'critical')"


class Incident(IdMixin, Base):
    """O que há de comum entre os acontecimentos dele. Nomes copiados, para continuar legível com o tempo."""

    __tablename__ = "incidents"
    __table_args__ = (
        CheckConstraint("theme IN ('people', 'fire', 'water')", name="theme"),
        CheckConstraint("score BETWEEN 0 AND 100", name="score"),
        CheckConstraint(f"level IN {_LEVELS}", name="level"),
        CheckConstraint("stage IN ('detection', 'suspicion', 'confirmed')", name="stage"),
        CheckConstraint("review IN ('pending', 'confirmed', 'harmless', 'mistaken')", name="review"),
        CheckConstraint("ended_at >= started_at", name="period"),
        Index("ix_incidents_started_at_id", "started_at", "id"),
        Index("ix_incidents_ended_at", "ended_at"),
        Index("ix_incidents_open", "ended_at", postgresql_where=text("open")),
        Index("ix_incidents_camera_ids", "camera_ids", postgresql_using="gin"),
    )

    # Do que trata, como em ``backend.risk_engine.assessment``.
    theme: Mapped[str] = mapped_column(String(8))
    title: Mapped[str] = mapped_column(String(160))
    started_at: Mapped[datetime]
    # Última vez em que algo foi visto.
    ended_at: Mapped[datetime]
    open: Mapped[bool] = mapped_column(default=True, server_default=text("true"))

    score: Mapped[int]
    level: Mapped[str] = mapped_column(String(9))
    stage: Mapped[str] = mapped_column(String(10))
    # A explicação da nota: [{"key", "points", ...}]. A soma dos pontos é a nota.
    reasons: Mapped[list[Any]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    notify: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    events: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    # O acontecimento que dá nome e foto. Sem chave estrangeira: os dois se apontam, e este é só um atalho.
    lead_id: Mapped[uuid.UUID | None]

    camera_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), default=list, server_default=text("'{}'"))
    # Nomes das câmeras e dos sensores por onde passou, e o ambiente.
    sources: Mapped[list[Any]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    environment_name: Mapped[str | None] = mapped_column(String(80))
    is_simulation: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    # Grave ou confirmado por alguém: fica, com os vídeos, pelo menos até esta data.
    keep_until: Mapped[datetime | None]

    # O que uma pessoa concluiu: aconteceu de verdade, aconteceu mas é normal, ou foi um engano do sistema.
    review: Mapped[str] = mapped_column(String(9), default="pending", server_default="pending")
    note: Mapped[str | None] = mapped_column(String(1000))
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewer: Mapped[str | None] = mapped_column(String(120))
    reviewed_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class RiskChange(IdMixin, Base):
    """Cada vez que a nota de um incidente mudou, e por causa de quê."""

    __tablename__ = "risk_history"
    __table_args__ = (
        CheckConstraint("score BETWEEN 0 AND 100", name="score"),
        CheckConstraint(f"level IN {_LEVELS}", name="level"),
        Index("ix_risk_history_incident_id_at", "incident_id", "at"),
    )

    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"))
    at: Mapped[datetime]
    score: Mapped[int]
    level: Mapped[str] = mapped_column(String(9))
    # Regra do acontecimento que mudou a nota.
    cause: Mapped[str] = mapped_column(String(20))
