"""Ambientes, gravadores (DVR/NVR) e câmeras."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database.base import Base, IdMixin, TimestampMixin


class Environment(IdMixin, TimestampMixin, Base):
    """Lugar onde as câmeras ficam: garagem, quintal, recepção."""

    __tablename__ = "environments"

    name: Mapped[str] = mapped_column(String(80), unique=True)
    position: Mapped[int] = mapped_column(default=0, server_default=text("0"))


class Device(IdMixin, TimestampMixin, Base):
    """DVR ou NVR. A senha fica aqui: trocá-la uma vez atualiza todas as câmeras do gravador."""

    __tablename__ = "devices"
    __table_args__ = (
        CheckConstraint("rtsp_port BETWEEN 1 AND 65535", name="rtsp_port"),
        CheckConstraint("channels BETWEEN 1 AND 256", name="channels"),
    )

    name: Mapped[str] = mapped_column(String(80))
    brand: Mapped[str] = mapped_column(String(32))
    host: Mapped[str] = mapped_column(String(255))
    rtsp_port: Mapped[int] = mapped_column(default=554, server_default=text("554"))
    username: Mapped[str] = mapped_column(String(120), default="", server_default="")
    password_encrypted: Mapped[str | None] = mapped_column(Text)
    channels: Mapped[int]


class Camera(IdMixin, TimestampMixin, Base):
    """Câmera avulsa (com endereços próprios) ou canal de um gravador (endereço montado a partir dele)."""

    __tablename__ = "cameras"
    __table_args__ = (
        CheckConstraint(
            "(device_id IS NOT NULL AND channel IS NOT NULL) OR main_url_encrypted IS NOT NULL", name="source"
        ),
        UniqueConstraint("device_id", "channel"),
    )

    name: Mapped[str] = mapped_column(String(80))
    environment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("environments.id", ondelete="SET NULL"), index=True
    )
    position: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    enabled: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    # Vídeo de teste no lugar de uma câmera. Tudo que vem daqui aparece marcado como simulação.
    is_simulation: Mapped[bool] = mapped_column(default=False, server_default=text("false"))

    device_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("devices.id", ondelete="RESTRICT"))
    channel: Mapped[int | None]

    # Alguns DVRs levam a senha no meio do endereço, então o endereço inteiro é tratado como segredo.
    main_url_encrypted: Mapped[str | None] = mapped_column(Text)
    sub_url_encrypted: Mapped[str | None] = mapped_column(Text)
    username: Mapped[str] = mapped_column(String(120), default="", server_default="")
    password_encrypted: Mapped[str | None] = mapped_column(Text)

    manufacturer: Mapped[str | None] = mapped_column(String(80))
    model: Mapped[str | None] = mapped_column(String(80))
    # Características medidas: {"main": {"codec", "width", "height", "fps", "kbps", "audio"}, "sub": {...}}
    streams: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    measured_at: Mapped[datetime | None]
    # Ajustes individuais por módulo: {"recording": {...}, "detection": {...}}. Ausente significa padrão.
    options: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))

    environment: Mapped[Environment | None] = relationship(lazy="joined")
    device: Mapped[Device | None] = relationship(lazy="joined")


class CameraStatusEvent(Base):
    """Cada queda e cada volta de uma câmera."""

    __tablename__ = "camera_status_history"
    __table_args__ = (
        CheckConstraint("status IN ('online', 'offline')", name="status"),
        Index("ix_camera_status_history_camera_id_id", "camera_id", "id"),
        Index("ix_camera_status_history_at", "at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    camera_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"))
    at: Mapped[datetime] = mapped_column(server_default=func.now())
    status: Mapped[str] = mapped_column(String(8))
    reason: Mapped[str | None] = mapped_column(String(200))
