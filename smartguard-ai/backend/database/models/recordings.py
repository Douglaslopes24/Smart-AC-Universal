"""Índice das gravações e das evidências. Os vídeos ficam no disco; aqui ficam só os dados sobre eles."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.database.base import Base, IdMixin, TimestampMixin


class Recording(Base):
    """Um pedaço da gravação contínua, de cerca de 10 segundos. O caminho do arquivo é deduzido destes campos."""

    __tablename__ = "recordings"
    __table_args__ = (
        CheckConstraint("duration_ms > 0", name="duration"),
        Index("ix_recordings_started_at", "started_at"),
    )

    camera_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(primary_key=True)
    duration_ms: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    size: Mapped[int]


class RecordingLock(IdMixin, Base):
    """Trecho protegido. A limpeza automática nunca apaga o que está dentro dele."""

    __tablename__ = "recording_locks"
    __table_args__ = (
        CheckConstraint("ended_at > started_at", name="period"),
        Index("ix_recording_locks_camera_id_started_at", "camera_id", "started_at"),
    )

    # RESTRICT: uma câmera com trecho protegido não pode ser excluída sem alguém liberar o trecho antes.
    camera_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cameras.id", ondelete="RESTRICT"))
    started_at: Mapped[datetime]
    ended_at: Mapped[datetime]
    note: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Clip(IdMixin, TimestampMixin, Base):
    """Vídeo em MP4 separado da gravação contínua. A tabela também é a fila de trabalho do gravador."""

    __tablename__ = "clips"
    __table_args__ = (
        CheckConstraint("kind IN ('event', 'moment', 'export')", name="kind"),
        CheckConstraint("status IN ('waiting', 'processing', 'ready', 'failed')", name="status"),
        CheckConstraint("ended_at > started_at", name="period"),
        Index("ix_clips_camera_id_started_at", "camera_id", "started_at"),
        Index("ix_clips_queue", "ended_at", postgresql_where=text("status IN ('waiting', 'processing')")),
        Index("ix_clips_expires_at", "expires_at", postgresql_where=text("NOT protected")),
    )

    camera_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cameras.id", ondelete="SET NULL"))
    # Copiados da câmera: a evidência continua legível depois que ela é excluída.
    camera_name: Mapped[str] = mapped_column(String(120))
    is_simulation: Mapped[bool] = mapped_column(default=False, server_default=text("false"))

    kind: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(12), default="waiting", server_default="waiting")
    title: Mapped[str | None] = mapped_column(String(160))
    # Instante do acontecimento: é dele que sai a foto.
    occurred_at: Mapped[datetime]
    started_at: Mapped[datetime]
    ended_at: Mapped[datetime]

    duration_ms: Mapped[int | None]
    # Tempo pedido que não tinha imagem gravada (câmera fora do ar, por exemplo).
    missing_ms: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    size: Mapped[int | None] = mapped_column(BigInteger)
    codec: Mapped[str | None] = mapped_column(String(16))
    width: Mapped[int | None]
    height: Mapped[int | None]

    protected: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    expires_at: Mapped[datetime | None]
    error: Mapped[str | None] = mapped_column(String(300))
    attempts: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class StoragePurge(IdMixin, Base):
    """Pasta que o gravador deve apagar. Criada na mesma transação que exclui a câmera ou o clipe."""

    __tablename__ = "storage_purges"

    path: Mapped[str] = mapped_column(Text)
    requested_at: Mapped[datetime] = mapped_column(server_default=func.now())
