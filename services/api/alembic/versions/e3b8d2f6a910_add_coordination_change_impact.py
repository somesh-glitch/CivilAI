"""add_coordination_change_impact

Revision ID: e3b8d2f6a910
Revises: d7a3c9e1f402
Create Date: 2027-01-01 12:17:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e3b8d2f6a910"
down_revision: str | None = "d7a3c9e1f402"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    element_change_type_enum = postgresql.ENUM(
        "ADDED",
        "MODIFIED",
        "REMOVED",
        "UNCHANGED",
        name="element_change_type",
        create_type=False,
    )
    module_name_enum = postgresql.ENUM(
        "projects",
        "bim",
        "gis",
        "structural",
        "photogrammetry",
        "qto_cost",
        "schedule_4d",
        "ai_assistant",
        "coordination",
        "validation",
        "reporting",
        name="module_name",
        create_type=False,
    )

    op.create_table(
        "element_change_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("previous_revision_id", sa.Uuid(), nullable=True),
        sa.Column("new_revision_id", sa.Uuid(), nullable=False),
        sa.Column("element_id", sa.Uuid(), nullable=False),
        sa.Column("ifc_global_id", sa.Text(), nullable=True),
        sa.Column("ifc_class", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("element_name", sa.Text(), nullable=True),
        sa.Column("storey_name", sa.Text(), nullable=True),
        sa.Column("change_type", element_change_type_enum, nullable=False),
        sa.Column("geometry_changed", sa.Boolean(), nullable=False),
        sa.Column("properties_changed", sa.Boolean(), nullable=False),
        sa.Column("changed_fields_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("previous_bbox_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("new_bbox_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["element_id"], ["elements.id"]),
        sa.ForeignKeyConstraint(["new_revision_id"], ["project_revisions.id"]),
        sa.ForeignKeyConstraint(["previous_revision_id"], ["project_revisions.id"]),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "previous_revision_id",
            "new_revision_id",
            "element_id",
            name="uq_elem_change_rev_pair",
        ),
    )
    op.create_index("ix_element_change_events_project_id", "element_change_events", ["project_id"])
    op.create_index("ix_element_change_events_previous_revision_id", "element_change_events", ["previous_revision_id"])
    op.create_index("ix_element_change_events_new_revision_id", "element_change_events", ["new_revision_id"])
    op.create_index("ix_element_change_events_element_id", "element_change_events", ["element_id"])
    op.create_index("ix_element_change_events_ifc_global_id", "element_change_events", ["ifc_global_id"])
    op.create_index("ix_elem_change_proj_new_rev", "element_change_events", ["project_id", "new_revision_id"])
    op.create_index("ix_elem_change_element_created", "element_change_events", ["element_id", "created_at"])

    op.create_table(
        "change_impact_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("previous_revision_id", sa.Uuid(), nullable=False),
        sa.Column("new_revision_id", sa.Uuid(), nullable=False),
        sa.Column("element_id", sa.Uuid(), nullable=True),
        sa.Column("affected_module", module_name_enum, nullable=False),
        sa.Column("affected_entity_type", sa.Text(), nullable=False),
        sa.Column("affected_entity_id", sa.Uuid(), nullable=False),
        sa.Column("reason_code", sa.Text(), nullable=False),
        sa.Column("reason_message", sa.Text(), nullable=False),
        sa.Column("recalculation_status", sa.Text(), nullable=False),
        sa.Column("review_status", sa.Text(), nullable=False),
        sa.Column("is_read", sa.Boolean(), nullable=False),
        sa.Column("acknowledged_by", sa.Uuid(), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledgement_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["acknowledged_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["element_id"], ["elements.id"]),
        sa.ForeignKeyConstraint(["new_revision_id"], ["project_revisions.id"]),
        sa.ForeignKeyConstraint(["previous_revision_id"], ["project_revisions.id"]),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "new_revision_id",
            "affected_module",
            "affected_entity_type",
            "affected_entity_id",
            "reason_code",
            name="uq_change_impact_dedup",
        ),
    )
    op.create_index("ix_change_impact_records_project_id", "change_impact_records", ["project_id"])
    op.create_index("ix_change_impact_records_previous_revision_id", "change_impact_records", ["previous_revision_id"])
    op.create_index("ix_change_impact_records_new_revision_id", "change_impact_records", ["new_revision_id"])
    op.create_index("ix_change_impact_element", "change_impact_records", ["element_id"])
    op.create_index("ix_change_impact_proj_new_rev", "change_impact_records", ["project_id", "new_revision_id"])


def downgrade() -> None:
    op.drop_index("ix_change_impact_proj_new_rev", table_name="change_impact_records")
    op.drop_index("ix_change_impact_element", table_name="change_impact_records")
    op.drop_index("ix_change_impact_records_new_revision_id", table_name="change_impact_records")
    op.drop_index("ix_change_impact_records_previous_revision_id", table_name="change_impact_records")
    op.drop_index("ix_change_impact_records_project_id", table_name="change_impact_records")
    op.drop_table("change_impact_records")

    op.drop_index("ix_elem_change_element_created", table_name="element_change_events")
    op.drop_index("ix_elem_change_proj_new_rev", table_name="element_change_events")
    op.drop_index("ix_element_change_events_ifc_global_id", table_name="element_change_events")
    op.drop_index("ix_element_change_events_element_id", table_name="element_change_events")
    op.drop_index("ix_element_change_events_new_revision_id", table_name="element_change_events")
    op.drop_index("ix_element_change_events_previous_revision_id", table_name="element_change_events")
    op.drop_index("ix_element_change_events_project_id", table_name="element_change_events")
    op.drop_table("element_change_events")
