"""Sensores físicos, ligações com outros sistemas e acontecimentos que não vêm de uma trajetória."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "integrations",
        sa.Column("key", sa.String(length=32), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "config", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column("secret_encrypted", sa.Text(), nullable=True),
        sa.Column("updated_by", sa.UUID(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["users.id"], name=op.f("fk_integrations_updated_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_integrations")),
    )
    op.create_table(
        "sensors",
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("source", sa.String(length=20), server_default="home_assistant", nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=False),
        sa.Column("environment_id", sa.UUID(), nullable=True),
        sa.Column("camera_id", sa.UUID(), nullable=True),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("limit", sa.Double(), nullable=True),
        sa.Column("unit", sa.String(length=12), nullable=True),
        sa.Column("level", sa.String(length=9), nullable=False),
        sa.Column("notify", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "kind IN ('smoke', 'heat', 'gas', 'co', 'temperature', 'leak', 'flood')", name=op.f("ck_sensors_kind")
        ),
        sa.CheckConstraint("level IN ('info', 'attention', 'suspect', 'critical')", name=op.f("ck_sensors_level")),
        sa.CheckConstraint("kind <> 'temperature' OR \"limit\" IS NOT NULL", name=op.f("ck_sensors_limit")),
        sa.ForeignKeyConstraint(
            ["camera_id"], ["cameras.id"], name=op.f("fk_sensors_camera_id_cameras"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["environment_id"],
            ["environments.id"],
            name=op.f("fk_sensors_environment_id_environments"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sensors")),
        sa.UniqueConstraint("source", "external_id", name=op.f("uq_sensors_source_external_id")),
    )
    op.create_index(op.f("ix_sensors_camera_id"), "sensors", ["camera_id"], unique=False)
    op.create_index(op.f("ix_sensors_environment_id"), "sensors", ["environment_id"], unique=False)
    op.add_column("behavior_events", sa.Column("sensor_id", sa.UUID(), nullable=True))
    op.add_column("behavior_events", sa.Column("sensor_name", sa.String(length=80), nullable=True))
    op.add_column("behavior_events", sa.Column("environment_name", sa.String(length=80), nullable=True))
    op.alter_column("behavior_events", "camera_name", existing_type=sa.VARCHAR(length=120), nullable=True)
    op.alter_column("behavior_events", "track_id", existing_type=sa.UUID(), nullable=True)
    op.create_check_constraint(
        op.f("ck_behavior_events_source"), "behavior_events", "camera_name IS NOT NULL OR sensor_name IS NOT NULL"
    )
    op.create_index(op.f("ix_behavior_events_sensor_id"), "behavior_events", ["sensor_id"], unique=False)
    op.create_foreign_key(
        op.f("fk_behavior_events_sensor_id_sensors"),
        "behavior_events",
        "sensors",
        ["sensor_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    # A versão anterior não tem onde guardar o que veio de um sensor ou do ambiente.
    op.execute("DELETE FROM behavior_events WHERE camera_name IS NULL OR track_id IS NULL")
    op.drop_constraint(op.f("ck_behavior_events_source"), "behavior_events", type_="check")
    op.drop_constraint(op.f("fk_behavior_events_sensor_id_sensors"), "behavior_events", type_="foreignkey")
    op.drop_index(op.f("ix_behavior_events_sensor_id"), table_name="behavior_events")
    op.alter_column("behavior_events", "track_id", existing_type=sa.UUID(), nullable=False)
    op.alter_column("behavior_events", "camera_name", existing_type=sa.VARCHAR(length=120), nullable=False)
    op.drop_column("behavior_events", "environment_name")
    op.drop_column("behavior_events", "sensor_name")
    op.drop_column("behavior_events", "sensor_id")
    op.drop_index(op.f("ix_sensors_environment_id"), table_name="sensors")
    op.drop_index(op.f("ix_sensors_camera_id"), table_name="sensors")
    op.drop_table("sensors")
    op.drop_table("integrations")
