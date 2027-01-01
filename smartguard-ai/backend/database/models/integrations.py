"""Sensores físicos e ligações com outros sistemas."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.base import Base, IdMixin, TimestampMixin
from backend.database.models.cameras import Environment


class Integration(Base):
    """Ligação com outro sistema. A senha ou o token fica cifrado e nunca volta para o painel."""

    __tablename__ = "integrations"

    # "home_assistant", "telegram", "whatsapp"...
    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    enabled: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    secret_encrypted: Mapped[str | None] = mapped_column(Text)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class Sensor(IdMixin, TimestampMixin, Base):
    """Sensor físico lido de outro sistema. O que ele marca agora fica no Redis; aqui fica o cadastro."""

    __tablename__ = "sensors"
    __table_args__ = (
        CheckConstraint("kind IN ('smoke', 'heat', 'gas', 'co', 'temperature', 'leak', 'flood')", name="kind"),
        CheckConstraint("level IN ('info', 'attention', 'suspect', 'critical')", name="level"),
        CheckConstraint("kind <> 'temperature' OR \"limit\" IS NOT NULL", name="limit"),
        UniqueConstraint("source", "external_id"),
    )

    name: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(12))
    # De onde vem e o nome dele lá: "home_assistant", "binary_sensor.cozinha_fumaca".
    source: Mapped[str] = mapped_column(String(20), default="home_assistant", server_default="home_assistant")
    external_id: Mapped[str] = mapped_column(String(255))
    environment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("environments.id", ondelete="SET NULL"), index=True
    )
    # Câmera que mostra o lugar do sensor. Sem ela, vale a primeira do mesmo ambiente.
    camera_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"), index=True)
    enabled: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    # Só para quem mede um número: a partir de quanto é motivo de alerta.
    limit: Mapped[float | None]
    unit: Mapped[str | None] = mapped_column(String(12))
    level: Mapped[str] = mapped_column(String(9))
    notify: Mapped[bool] = mapped_column(default=True, server_default=text("true"))

    environment: Mapped[Environment | None] = relationship(lazy="joined")
