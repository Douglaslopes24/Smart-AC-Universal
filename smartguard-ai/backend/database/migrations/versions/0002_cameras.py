"""cameras"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "devices",
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("brand", sa.String(length=32), nullable=False),
        sa.Column("host", sa.String(length=255), nullable=False),
        sa.Column("rtsp_port", sa.Integer(), server_default=sa.text("554"), nullable=False),
        sa.Column("username", sa.String(length=120), server_default="", nullable=False),
        sa.Column("password_encrypted", sa.Text(), nullable=True),
        sa.Column("channels", sa.Integer(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("channels BETWEEN 1 AND 256", name=op.f("ck_devices_channels")),
        sa.CheckConstraint("rtsp_port BETWEEN 1 AND 65535", name=op.f("ck_devices_rtsp_port")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_devices")),
    )
    op.create_table(
        "environments",
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("position", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_environments")),
        sa.UniqueConstraint("name", name=op.f("uq_environments_name")),
    )
    op.create_table(
        "cameras",
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("environment_id", sa.UUID(), nullable=True),
        sa.Column("position", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("is_simulation", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("device_id", sa.UUID(), nullable=True),
        sa.Column("channel", sa.Integer(), nullable=True),
        sa.Column("main_url_encrypted", sa.Text(), nullable=True),
        sa.Column("sub_url_encrypted", sa.Text(), nullable=True),
        sa.Column("username", sa.String(length=120), server_default="", nullable=False),
        sa.Column("password_encrypted", sa.Text(), nullable=True),
        sa.Column("manufacturer", sa.String(length=80), nullable=True),
        sa.Column("model", sa.String(length=80), nullable=True),
        sa.Column(
            "streams",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("measured_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "(device_id IS NOT NULL AND channel IS NOT NULL) OR main_url_encrypted IS NOT NULL",
            name=op.f("ck_cameras_source"),
        ),
        sa.ForeignKeyConstraint(
            ["device_id"], ["devices.id"], name=op.f("fk_cameras_device_id_devices"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["environment_id"],
            ["environments.id"],
            name=op.f("fk_cameras_environment_id_environments"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cameras")),
        sa.UniqueConstraint("device_id", "channel", name=op.f("uq_cameras_device_id_channel")),
    )
    op.create_index(op.f("ix_cameras_environment_id"), "cameras", ["environment_id"], unique=False)
    op.create_table(
        "camera_status_history",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("camera_id", sa.UUID(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("reason", sa.String(length=200), nullable=True),
        sa.CheckConstraint("status IN ('online', 'offline')", name=op.f("ck_camera_status_history_status")),
        sa.ForeignKeyConstraint(
            ["camera_id"],
            ["cameras.id"],
            name=op.f("fk_camera_status_history_camera_id_cameras"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_camera_status_history")),
    )
    op.create_index("ix_camera_status_history_at", "camera_status_history", ["at"], unique=False)
    op.create_index(
        "ix_camera_status_history_camera_id_id", "camera_status_history", ["camera_id", "id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_camera_status_history_camera_id_id", table_name="camera_status_history")
    op.drop_index("ix_camera_status_history_at", table_name="camera_status_history")
    op.drop_table("camera_status_history")
    op.drop_index(op.f("ix_cameras_environment_id"), table_name="cameras")
    op.drop_table("cameras")
    op.drop_table("environments")
    op.drop_table("devices")
