"""Zonas desenhadas sobre a imagem, quem passou por elas e o que o motor de comportamento percebeu."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.database.base import Base, IdMixin, TimestampMixin

_LEVELS = "('info', 'attention', 'suspect', 'critical')"


class Zone(IdMixin, TimestampMixin, Base):
    """Área ou linha em uma câmera. Coordenadas de 0 a 1: trocar a resolução não tira a zona do lugar."""

    __tablename__ = "zones"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('protected', 'watch', 'ignore', 'access', 'line', 'dwell', 'entry', 'exit')", name="kind"
        ),
        CheckConstraint("side IS NULL OR side IN ('ab', 'ba')", name="side"),
        CheckConstraint("heading IS NULL OR heading BETWEEN 0 AND 359", name="heading"),
        CheckConstraint("max_seconds IS NULL OR max_seconds > 0", name="max_seconds"),
        CheckConstraint("sensitivity IN ('low', 'normal', 'high')", name="sensitivity"),
        CheckConstraint(f"level IN {_LEVELS}", name="level"),
    )

    camera_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(12))
    # [[x, y], ...]
    points: Mapped[list[Any]] = mapped_column(JSONB)
    enabled: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    # Tipos de objeto monitorados, como em ``backend.detection.catalog.GROUPS``.
    objects: Mapped[list[Any]] = mapped_column(JSONB)
    # Tempo máximo de permanência. Vazio: sem limite.
    max_seconds: Mapped[int | None]
    # Direção permitida: um dos lados da linha, ou o ângulo na imagem em graus (0 é a direita, 90 é para baixo).
    side: Mapped[str | None] = mapped_column(String(2))
    heading: Mapped[int | None]
    # Faixas de horário em que vale. Vazio: sempre. Ver ``backend.zones.schedule``.
    schedules: Mapped[list[Any]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    sensitivity: Mapped[str] = mapped_column(String(6), default="normal", server_default="normal")
    level: Mapped[str] = mapped_column(String(9))
    notify: Mapped[bool] = mapped_column(default=True, server_default=text("true"))


class ZoneVisit(IdMixin, Base):
    """Um objeto esteve em uma área ou passou por uma linha. É o que responde "por onde ele andou"."""

    __tablename__ = "zone_visits"
    __table_args__ = (
        CheckConstraint("left_at >= entered_at", name="period"),
        CheckConstraint("side IS NULL OR side IN ('ab', 'ba')", name="side"),
        Index("ix_zone_visits_zone_id_entered_at", "zone_id", "entered_at"),
        Index("ix_zone_visits_track_id", "track_id"),
        Index("ix_zone_visits_left_at", "left_at"),
    )

    zone_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("zones.id", ondelete="CASCADE"))
    camera_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), index=True)
    # Sem chave estrangeira: outro serviço grava a passagem, e ela pode chegar ao banco depois desta linha.
    track_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(16))
    entered_at: Mapped[datetime]
    left_at: Mapped[datetime]
    active: Mapped[bool]
    # Para que lado passou, quando a zona é uma linha.
    side: Mapped[str | None] = mapped_column(String(2))


class BehaviorEvent(IdMixin, Base):
    """Um acontecimento: o que alguém fez, ou o que apareceu no ambiente. ``details`` traz os números do motivo."""

    __tablename__ = "behavior_events"
    __table_args__ = (
        CheckConstraint("stage IN ('detection', 'suspicion', 'confirmed')", name="stage"),
        CheckConstraint(f"level IN {_LEVELS}", name="level"),
        CheckConstraint("ended_at >= started_at", name="period"),
        CheckConstraint("camera_name IS NOT NULL OR sensor_name IS NOT NULL", name="source"),
        Index("ix_behavior_events_occurred_at_id", "occurred_at", "id"),
        Index("ix_behavior_events_camera_id_occurred_at", "camera_id", "occurred_at"),
        Index("ix_behavior_events_track_id", "track_id"),
        Index("ix_behavior_events_clip_id", "clip_id"),
        Index("ix_behavior_events_incident_id", "incident_id"),
        Index("ix_behavior_events_active", "camera_id", postgresql_where=text("active")),
    )

    # Nomes copiados: o registro continua legível depois que a câmera, o sensor ou a zona é excluída.
    # Um sensor sem câmera por perto só tem o nome dele.
    camera_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"))
    camera_name: Mapped[str | None] = mapped_column(String(120))
    sensor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("sensors.id", ondelete="SET NULL"), index=True)
    sensor_name: Mapped[str | None] = mapped_column(String(80))
    environment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("environments.id", ondelete="SET NULL"))
    environment_name: Mapped[str | None] = mapped_column(String(80))
    is_simulation: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    zone_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("zones.id", ondelete="SET NULL"), index=True)
    zone_name: Mapped[str | None] = mapped_column(String(80))
    zone_kind: Mapped[str | None] = mapped_column(String(12))

    # Qual acontecimento, como em ``backend.behavior.registry``.
    rule: Mapped[str] = mapped_column(String(20))
    # Detecção: algo foi visto. Suspeita: um comportamento foi medido. Confirmado: o fato se manteve.
    stage: Mapped[str] = mapped_column(String(10))
    level: Mapped[str] = mapped_column(String(9))
    # Veio de um método que ainda não foi validado com vídeo real suficiente.
    experimental: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    notify: Mapped[bool] = mapped_column(default=False, server_default=text("false"))

    # Tipo de objeto, perigo ("fire", "smoke", "water") ou "sensor".
    kind: Mapped[str] = mapped_column(String(16))
    track_id: Mapped[uuid.UUID | None]
    # A mesma pessoa, quando ela provavelmente passou de uma câmera para outra. Ver ``behavior.journey``.
    person_id: Mapped[uuid.UUID | None]
    incident_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("incidents.id", ondelete="SET NULL"))
    # Começo do comportamento, instante em que ele virou acontecimento e última vez em que foi visto.
    started_at: Mapped[datetime]
    occurred_at: Mapped[datetime]
    ended_at: Mapped[datetime]
    active: Mapped[bool]
    confirmed_at: Mapped[datetime | None]
    # Onde o objeto estava em ``occurred_at``: [x, y, largura, altura], entre 0 e 1.
    box: Mapped[list[Any] | None] = mapped_column(JSONB)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    clip_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clips.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
