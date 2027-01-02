"""Incidentes com nota de risco, histórico da nota e a mesma pessoa em mais de uma câmera."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "incidents",
        sa.Column("theme", sa.String(length=8), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("level", sa.String(length=9), nullable=False),
        sa.Column("stage", sa.String(length=10), nullable=False),
        sa.Column(
            "reasons",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("notify", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("events", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("lead_id", sa.Uuid(), nullable=True),
        sa.Column("camera_ids", postgresql.ARRAY(sa.Uuid()), server_default=sa.text("'{}'"), nullable=False),
        sa.Column(
            "sources",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("environment_name", sa.String(length=80), nullable=True),
        sa.Column("is_simulation", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("keep_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review", sa.String(length=9), server_default="pending", nullable=False),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column("reviewed_by", sa.UUID(), nullable=True),
        sa.Column("reviewer", sa.String(length=120), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.CheckConstraint(
            "level IN ('info', 'attention', 'suspect', 'critical')", name=op.f("ck_incidents_level")
        ),
        sa.CheckConstraint(
            "review IN ('pending', 'confirmed', 'harmless', 'mistaken')", name=op.f("ck_incidents_review")
        ),
        sa.CheckConstraint("stage IN ('detection', 'suspicion', 'confirmed')", name=op.f("ck_incidents_stage")),
        sa.CheckConstraint("theme IN ('people', 'fire', 'water')", name=op.f("ck_incidents_theme")),
        sa.CheckConstraint("ended_at >= started_at", name=op.f("ck_incidents_period")),
        sa.CheckConstraint("score BETWEEN 0 AND 100", name=op.f("ck_incidents_score")),
        sa.ForeignKeyConstraint(
            ["reviewed_by"], ["users.id"], name=op.f("fk_incidents_reviewed_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_incidents")),
    )
    op.create_index("ix_incidents_camera_ids", "incidents", ["camera_ids"], unique=False, postgresql_using="gin")
    op.create_index("ix_incidents_ended_at", "incidents", ["ended_at"], unique=False)
    op.create_index("ix_incidents_open", "incidents", ["ended_at"], unique=False, postgresql_where=sa.text("open"))
    op.create_index("ix_incidents_started_at_id", "incidents", ["started_at", "id"], unique=False)
    op.create_table(
        "risk_history",
        sa.Column("incident_id", sa.UUID(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("level", sa.String(length=9), nullable=False),
        sa.Column("cause", sa.String(length=20), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.CheckConstraint(
            "level IN ('info', 'attention', 'suspect', 'critical')", name=op.f("ck_risk_history_level")
        ),
        sa.CheckConstraint("score BETWEEN 0 AND 100", name=op.f("ck_risk_history_score")),
        sa.ForeignKeyConstraint(
            ["incident_id"],
            ["incidents.id"],
            name=op.f("fk_risk_history_incident_id_incidents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_risk_history")),
    )
    op.create_index("ix_risk_history_incident_id_at", "risk_history", ["incident_id", "at"], unique=False)
    op.add_column("behavior_events", sa.Column("environment_id", sa.UUID(), nullable=True))
    op.add_column("behavior_events", sa.Column("person_id", sa.Uuid(), nullable=True))
    op.add_column("behavior_events", sa.Column("incident_id", sa.UUID(), nullable=True))
    op.create_index("ix_behavior_events_incident_id", "behavior_events", ["incident_id"], unique=False)
    op.create_foreign_key(
        op.f("fk_behavior_events_environment_id_environments"),
        "behavior_events",
        "environments",
        ["environment_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        op.f("fk_behavior_events_incident_id_incidents"),
        "behavior_events",
        "incidents",
        ["incident_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("fk_behavior_events_incident_id_incidents"), "behavior_events", type_="foreignkey")
    op.drop_constraint(
        op.f("fk_behavior_events_environment_id_environments"), "behavior_events", type_="foreignkey"
    )
    op.drop_index("ix_behavior_events_incident_id", table_name="behavior_events")
    op.drop_column("behavior_events", "incident_id")
    op.drop_column("behavior_events", "person_id")
    op.drop_column("behavior_events", "environment_id")
    op.drop_index("ix_risk_history_incident_id_at", table_name="risk_history")
    op.drop_table("risk_history")
    op.drop_index("ix_incidents_started_at_id", table_name="incidents")
    op.drop_index("ix_incidents_open", table_name="incidents", postgresql_where=sa.text("open"))
    op.drop_index("ix_incidents_ended_at", table_name="incidents")
    op.drop_index("ix_incidents_camera_ids", table_name="incidents", postgresql_using="gin")
    op.drop_table("incidents")
