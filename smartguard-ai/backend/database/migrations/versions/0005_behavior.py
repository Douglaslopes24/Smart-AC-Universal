"""Zonas, passagens pelas zonas e acontecimentos percebidos pelo motor de comportamento."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "zones",
        sa.Column("camera_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("points", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("objects", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("max_seconds", sa.Integer(), nullable=True),
        sa.Column("side", sa.String(length=2), nullable=True),
        sa.Column("heading", sa.Integer(), nullable=True),
        sa.Column(
            "schedules",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("sensitivity", sa.String(length=6), server_default="normal", nullable=False),
        sa.Column("level", sa.String(length=9), nullable=False),
        sa.Column("notify", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "kind IN ('protected', 'watch', 'ignore', 'access', 'line', 'dwell', 'entry', 'exit')",
            name=op.f("ck_zones_kind"),
        ),
        sa.CheckConstraint("level IN ('info', 'attention', 'suspect', 'critical')", name=op.f("ck_zones_level")),
        sa.CheckConstraint("sensitivity IN ('low', 'normal', 'high')", name=op.f("ck_zones_sensitivity")),
        sa.CheckConstraint("side IS NULL OR side IN ('ab', 'ba')", name=op.f("ck_zones_side")),
        sa.CheckConstraint("heading IS NULL OR heading BETWEEN 0 AND 359", name=op.f("ck_zones_heading")),
        sa.CheckConstraint("max_seconds IS NULL OR max_seconds > 0", name=op.f("ck_zones_max_seconds")),
        sa.ForeignKeyConstraint(
            ["camera_id"], ["cameras.id"], name=op.f("fk_zones_camera_id_cameras"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_zones")),
    )
    op.create_index(op.f("ix_zones_camera_id"), "zones", ["camera_id"], unique=False)
    op.create_table(
        "behavior_events",
        sa.Column("camera_id", sa.UUID(), nullable=True),
        sa.Column("camera_name", sa.String(length=120), nullable=False),
        sa.Column("is_simulation", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("zone_id", sa.UUID(), nullable=True),
        sa.Column("zone_name", sa.String(length=80), nullable=True),
        sa.Column("zone_kind", sa.String(length=12), nullable=True),
        sa.Column("rule", sa.String(length=20), nullable=False),
        sa.Column("stage", sa.String(length=10), nullable=False),
        sa.Column("level", sa.String(length=9), nullable=False),
        sa.Column("experimental", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("notify", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("track_id", sa.Uuid(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("box", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("clip_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.CheckConstraint(
            "level IN ('info', 'attention', 'suspect', 'critical')", name=op.f("ck_behavior_events_level")
        ),
        sa.CheckConstraint(
            "stage IN ('detection', 'suspicion', 'confirmed')", name=op.f("ck_behavior_events_stage")
        ),
        sa.CheckConstraint("ended_at >= started_at", name=op.f("ck_behavior_events_period")),
        sa.ForeignKeyConstraint(
            ["camera_id"], ["cameras.id"], name=op.f("fk_behavior_events_camera_id_cameras"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["clip_id"], ["clips.id"], name=op.f("fk_behavior_events_clip_id_clips"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["zone_id"], ["zones.id"], name=op.f("fk_behavior_events_zone_id_zones"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_behavior_events")),
    )
    op.create_index(
        "ix_behavior_events_active",
        "behavior_events",
        ["camera_id"],
        unique=False,
        postgresql_where=sa.text("active"),
    )
    op.create_index(
        "ix_behavior_events_camera_id_occurred_at", "behavior_events", ["camera_id", "occurred_at"], unique=False
    )
    op.create_index("ix_behavior_events_clip_id", "behavior_events", ["clip_id"], unique=False)
    op.create_index("ix_behavior_events_occurred_at_id", "behavior_events", ["occurred_at", "id"], unique=False)
    op.create_index("ix_behavior_events_track_id", "behavior_events", ["track_id"], unique=False)
    op.create_index(op.f("ix_behavior_events_zone_id"), "behavior_events", ["zone_id"], unique=False)
    op.create_table(
        "zone_visits",
        sa.Column("zone_id", sa.UUID(), nullable=False),
        sa.Column("camera_id", sa.UUID(), nullable=False),
        sa.Column("track_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("entered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("left_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("side", sa.String(length=2), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.CheckConstraint("side IS NULL OR side IN ('ab', 'ba')", name=op.f("ck_zone_visits_side")),
        sa.CheckConstraint("left_at >= entered_at", name=op.f("ck_zone_visits_period")),
        sa.ForeignKeyConstraint(
            ["camera_id"], ["cameras.id"], name=op.f("fk_zone_visits_camera_id_cameras"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["zone_id"], ["zones.id"], name=op.f("fk_zone_visits_zone_id_zones"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_zone_visits")),
    )
    op.create_index(op.f("ix_zone_visits_camera_id"), "zone_visits", ["camera_id"], unique=False)
    op.create_index("ix_zone_visits_left_at", "zone_visits", ["left_at"], unique=False)
    op.create_index("ix_zone_visits_track_id", "zone_visits", ["track_id"], unique=False)
    op.create_index("ix_zone_visits_zone_id_entered_at", "zone_visits", ["zone_id", "entered_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_zone_visits_zone_id_entered_at", table_name="zone_visits")
    op.drop_index("ix_zone_visits_track_id", table_name="zone_visits")
    op.drop_index("ix_zone_visits_left_at", table_name="zone_visits")
    op.drop_index(op.f("ix_zone_visits_camera_id"), table_name="zone_visits")
    op.drop_table("zone_visits")
    op.drop_index(op.f("ix_behavior_events_zone_id"), table_name="behavior_events")
    op.drop_index("ix_behavior_events_track_id", table_name="behavior_events")
    op.drop_index("ix_behavior_events_occurred_at_id", table_name="behavior_events")
    op.drop_index("ix_behavior_events_clip_id", table_name="behavior_events")
    op.drop_index("ix_behavior_events_camera_id_occurred_at", table_name="behavior_events")
    op.drop_index("ix_behavior_events_active", table_name="behavior_events", postgresql_where=sa.text("active"))
    op.drop_table("behavior_events")
    op.drop_index(op.f("ix_zones_camera_id"), table_name="zones")
    op.drop_table("zones")
