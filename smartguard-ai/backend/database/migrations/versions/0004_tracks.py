"""tracks"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "track_hours",
        sa.Column("camera_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("hour", sa.DateTime(timezone=True), nullable=False),
        sa.Column("passages", sa.Integer(), nullable=False),
        sa.Column("peak", sa.Integer(), nullable=False),
        sa.Column("seconds", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["camera_id"], ["cameras.id"], name=op.f("fk_track_hours_camera_id_cameras"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("camera_id", "kind", "hour", name=op.f("pk_track_hours")),
    )
    op.create_index("ix_track_hours_hour", "track_hours", ["hour"], unique=False)
    op.create_table(
        "tracks",
        sa.Column("camera_id", sa.UUID(), nullable=False),
        sa.Column("engine", sa.String(length=8), server_default="native", nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("score", sa.REAL(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("still_ms", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("moved", sa.REAL(), nullable=False),
        sa.Column("distance", sa.REAL(), nullable=False),
        sa.Column("top_speed", sa.REAL(), nullable=False),
        sa.Column("heading", sa.Integer(), nullable=True),
        sa.Column("path", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("photo", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.CheckConstraint("engine IN ('native', 'frigate')", name=op.f("ck_tracks_engine")),
        sa.CheckConstraint("ended_at >= started_at", name=op.f("ck_tracks_period")),
        sa.ForeignKeyConstraint(
            ["camera_id"], ["cameras.id"], name=op.f("fk_tracks_camera_id_cameras"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tracks")),
    )
    op.create_index("ix_tracks_active", "tracks", ["camera_id"], unique=False, postgresql_where=sa.text("active"))
    op.create_index("ix_tracks_camera_id_started_at", "tracks", ["camera_id", "started_at"], unique=False)
    op.create_index("ix_tracks_ended_at", "tracks", ["ended_at"], unique=False)
    op.create_index("ix_tracks_started_at_id", "tracks", ["started_at", "id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_tracks_started_at_id", table_name="tracks")
    op.drop_index("ix_tracks_ended_at", table_name="tracks")
    op.drop_index("ix_tracks_camera_id_started_at", table_name="tracks")
    op.drop_index("ix_tracks_active", table_name="tracks", postgresql_where=sa.text("active"))
    op.drop_table("tracks")
    op.drop_index("ix_track_hours_hour", table_name="track_hours")
    op.drop_table("track_hours")
