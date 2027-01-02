"""O que passou em frente a cada câmera. Cada linha é um objeto enquanto esteve à vista, e não alguém conhecido."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB, REAL
from sqlalchemy.orm import Mapped, mapped_column

from backend.database.base import Base, IdMixin


class ObjectTrack(IdMixin, Base):
    """Uma passagem: de quando o objeto entrou em cena até sair. O número recomeça e não identifica ninguém."""

    __tablename__ = "tracks"
    __table_args__ = (
        CheckConstraint("ended_at >= started_at", name="period"),
        CheckConstraint("engine IN ('native', 'frigate')", name="engine"),
        Index("ix_tracks_started_at_id", "started_at", "id"),
        Index("ix_tracks_camera_id_started_at", "camera_id", "started_at"),
        Index("ix_tracks_ended_at", "ended_at"),
        Index("ix_tracks_active", "camera_id", postgresql_where=text("active")),
    )

    camera_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"))
    engine: Mapped[str] = mapped_column(String(8), default="native", server_default="native")
    number: Mapped[int]
    kind: Mapped[str] = mapped_column(String(16))
    # Maior certeza da IA durante a passagem, de 0 a 1.
    score: Mapped[float] = mapped_column(REAL)
    started_at: Mapped[datetime]
    ended_at: Mapped[datetime]
    # Ainda em cena na última gravação.
    active: Mapped[bool]
    still_ms: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    # Distâncias e velocidade aproximadas, em metros e metros por segundo. Ver ``backend.tracking.trail``.
    moved: Mapped[float] = mapped_column(REAL)
    distance: Mapped[float] = mapped_column(REAL)
    top_speed: Mapped[float] = mapped_column(REAL)
    # Graus: 0 é a direita da imagem, 90 é em direção à câmera. Vazio para quem não saiu do lugar.
    heading: Mapped[int | None]
    # [[ms desde o início, x, y, largura, altura], ...], entre 0 e 1.
    path: Mapped[list[Any]] = mapped_column(JSONB)
    photo: Mapped[bool] = mapped_column(default=False, server_default=text("false"))


class TrackHour(Base):
    """Resumo por hora. Continua guardado depois que as passagens são apagadas: não tem imagem nem trajeto."""

    __tablename__ = "track_hours"
    __table_args__ = (Index("ix_track_hours_hour", "hour"),)

    camera_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    hour: Mapped[datetime] = mapped_column(primary_key=True)
    passages: Mapped[int]
    # Maior quantidade ao mesmo tempo.
    peak: Mapped[int]
    # Soma do tempo em cena de todos os objetos.
    seconds: Mapped[int]
