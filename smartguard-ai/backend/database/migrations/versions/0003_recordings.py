"""recordings"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "storage_purges",
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_storage_purges")),
    )
    op.create_table(
        "clips",
        sa.Column("camera_id", sa.UUID(), nullable=True),
        sa.Column("camera_name", sa.String(length=120), nullable=False),
        sa.Column("is_simulation", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("status", sa.String(length=12), server_default="waiting", nullable=False),
        sa.Column("title", sa.String(length=160), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("missing_ms", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=True),
        sa.Column("codec", sa.String(length=16), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("protected", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.String(length=300), nullable=True),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("kind IN ('event', 'moment', 'export')", name=op.f("ck_clips_kind")),
        sa.CheckConstraint("status IN ('waiting', 'processing', 'ready', 'failed')", name=op.f("ck_clips_status")),
        sa.CheckConstraint("ended_at > started_at", name=op.f("ck_clips_period")),
        sa.ForeignKeyConstraint(
            ["camera_id"], ["cameras.id"], name=op.f("fk_clips_camera_id_cameras"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_clips_created_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_clips")),
    )
    op.create_index("ix_clips_camera_id_started_at", "clips", ["camera_id", "started_at"], unique=False)
    op.create_index(
        "ix_clips_expires_at", "clips", ["expires_at"], unique=False, postgresql_where=sa.text("NOT protected")
    )
    op.create_index(
        "ix_clips_queue",
        "clips",
        ["ended_at"],
        unique=False,
        postgresql_where=sa.text("status IN ('waiting', 'processing')"),
    )
    op.create_table(
        "recording_locks",
        sa.Column("camera_id", sa.UUID(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.String(length=200), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.CheckConstraint("ended_at > started_at", name=op.f("ck_recording_locks_period")),
        sa.ForeignKeyConstraint(
            ["camera_id"], ["cameras.id"], name=op.f("fk_recording_locks_camera_id_cameras"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_recording_locks_created_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recording_locks")),
    )
    op.create_index(
        "ix_recording_locks_camera_id_started_at", "recording_locks", ["camera_id", "started_at"], unique=False
    )
    op.create_table(
        "recordings",
        sa.Column("camera_id", sa.UUID(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_ms", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.CheckConstraint("duration_ms > 0", name=op.f("ck_recordings_duration")),
        sa.ForeignKeyConstraint(
            ["camera_id"], ["cameras.id"], name=op.f("fk_recordings_camera_id_cameras"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("camera_id", "started_at", "duration_ms", name=op.f("pk_recordings")),
    )
    op.create_index("ix_recordings_started_at", "recordings", ["started_at"], unique=False)
    op.add_column(
        "cameras",
        sa.Column(
            "options",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("cameras", "options")
    op.drop_index("ix_recordings_started_at", table_name="recordings")
    op.drop_table("recordings")
    op.drop_index("ix_recording_locks_camera_id_started_at", table_name="recording_locks")
    op.drop_table("recording_locks")
    op.drop_index(
        "ix_clips_queue", table_name="clips", postgresql_where=sa.text("status IN ('waiting', 'processing')")
    )
    op.drop_index("ix_clips_expires_at", table_name="clips", postgresql_where=sa.text("NOT protected"))
    op.drop_index("ix_clips_camera_id_started_at", table_name="clips")
    op.drop_table("clips")
    op.drop_table("storage_purges")
