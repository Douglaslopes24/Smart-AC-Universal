"""Quem recebe alertas, e cada mensagem enviada."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint, Uuid, func, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.database.base import Base, IdMixin, TimestampMixin

_LEVELS = "('info', 'attention', 'suspect', 'critical')"
_CHANNELS = "('telegram', 'whatsapp')"


class Recipient(IdMixin, TimestampMixin, Base):
    """Uma pessoa ou um grupo: por onde recebe, o que interessa e em que horários."""

    __tablename__ = "recipients"
    __table_args__ = (
        CheckConstraint(f"channel IN {_CHANNELS}", name="channel"),
        CheckConstraint(f"min_level IN {_LEVELS}", name="min_level"),
        UniqueConstraint("channel", "address"),
    )

    name: Mapped[str] = mapped_column(String(80))
    channel: Mapped[str] = mapped_column(String(10))
    # Número da conversa no Telegram, ou número de telefone só com algarismos.
    address: Mapped[str] = mapped_column(String(32))
    enabled: Mapped[bool] = mapped_column(default=True, server_default=text("true"))

    # O menor nível de risco que interessa.
    min_level: Mapped[str] = mapped_column(String(9), default="suspect", server_default="suspect")
    # Acontecimentos que não interessam. Guardado assim, um tipo criado depois entra sozinho.
    off: Mapped[list[Any]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    # Vazio quer dizer todas.
    camera_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), default=list, server_default=text("'{}'"))
    schedules: Mapped[list[Any]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    # Fora do horário, o que é crítico chega assim mesmo.
    always_critical: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    # Avisos do próprio sistema, como em ``backend.notifications.catalog``.
    system: Mapped[list[Any]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))

    photo: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    video: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    # Pode dizer o que aconteceu e silenciar, pelos botões da mensagem.
    can_answer: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    paused_until: Mapped[datetime | None]
    # Estas escolhas valem a partir daqui. O que já tinha acabado não é enviado.
    since: Mapped[datetime] = mapped_column(server_default=func.now())

    # Por que as mensagens não chegam, quando o problema é desta conversa ou deste número.
    problem: Mapped[str | None] = mapped_column(String(300))


class Notification(IdMixin, Base):
    """Uma mensagem. A mesma linha é o lugar dela na fila e, depois, o registro do que foi enviado."""

    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint(f"channel IN {_CHANNELS}", name="channel"),
        CheckConstraint("kind IN ('incident', 'video', 'system', 'test')", name="kind"),
        CheckConstraint("status IN ('waiting', 'sending', 'sent', 'failed', 'canceled')", name="status"),
        CheckConstraint(f"level IN {_LEVELS}", name="level"),
        # A mesma coisa nunca é dita duas vezes à mesma pessoa.
        UniqueConstraint("recipient_id", "key"),
        Index("ix_notifications_created_at_id", "created_at", "id"),
        Index("ix_notifications_incident_id", "incident_id"),
        Index("ix_notifications_queue", "next_at", postgresql_where=text("status IN ('waiting', 'sending')")),
    )

    # Nome copiado: o registro continua legível depois que o destinatário é excluído.
    recipient_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("recipients.id", ondelete="SET NULL"))
    recipient_name: Mapped[str] = mapped_column(String(80))
    channel: Mapped[str] = mapped_column(String(10))

    kind: Mapped[str] = mapped_column(String(8))
    # Do que trata e em que passo. Ver ``backend.notifications.decision``.
    key: Mapped[str] = mapped_column(String(160))
    level: Mapped[str] = mapped_column(String(9), default="info", server_default="info")
    title: Mapped[str] = mapped_column(String(160))
    # O texto como foi enviado.
    body: Mapped[str | None] = mapped_column(Text)
    # Quando aconteceu o que ela conta. Uma mensagem atrasada diz este horário, e não o do envio.
    happened_at: Mapped[datetime]
    incident_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("incidents.id", ondelete="SET NULL"))
    # O acontecimento da foto, o vídeo, e a mensagem a que esta responde. São atalhos, sem chave estrangeira.
    event_id: Mapped[uuid.UUID | None]
    clip_id: Mapped[uuid.UUID | None]
    parent_id: Mapped[uuid.UUID | None]
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))

    status: Mapped[str] = mapped_column(String(8), default="waiting", server_default="waiting")
    attempts: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    next_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # Quem está enviando tem até aqui para terminar. Depois, outro assume.
    lease_until: Mapped[datetime | None]
    error: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    sent_at: Mapped[datetime | None]

    # Número da mensagem do outro lado, e o que foi junto: "photo", "video" ou nada.
    external_id: Mapped[str | None] = mapped_column(String(200))
    media: Mapped[str | None] = mapped_column(String(8))
    # A conclusão que a mensagem mostra. Muda quando alguém confere o incidente.
    review: Mapped[str | None] = mapped_column(String(9))
    # Foi para um servidor de testes, e não para o aplicativo de verdade.
    is_simulation: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
