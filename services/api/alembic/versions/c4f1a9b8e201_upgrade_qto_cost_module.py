"""upgrade_qto_cost_module

Revision ID: c4f1a9b8e201
Revises: 8e21c13dc1af
Create Date: 2026-12-31 19:22:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4f1a9b8e201"
down_revision: str | None = "8e21c13dc1af"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # --- qto_lines provenance & deduplication columns ---
    op.add_column("qto_lines", sa.Column("project_id", sa.Uuid(), nullable=True))
    op.add_column("qto_lines", sa.Column("revision_id", sa.Uuid(), nullable=True))
    op.add_column("qto_lines", sa.Column("ifc_global_id", sa.Text(), nullable=True))
    op.add_column("qto_lines", sa.Column("ifc_class", sa.Text(), nullable=True))
    op.add_column("qto_lines", sa.Column("element_name", sa.Text(), nullable=True))
    op.add_column(
        "qto_lines",
        sa.Column(
            "calculation_method",
            sa.Text(),
            nullable=False,
            server_default="legacy_extraction",
        ),
    )

    op.execute(
        """
        UPDATE qto_lines ql
        SET project_id = qs.project_id,
            revision_id = qs.revision_id
        FROM qto_snapshots qs
        WHERE ql.snapshot_id = qs.id
        """
    )
    op.execute(
        """
        UPDATE qto_lines ql
        SET ifc_class = el.ifc_class
        FROM elements el
        WHERE ql.element_id = el.id
        """
    )
    op.execute(
        """
        UPDATE qto_lines ql
        SET ifc_global_id = eer.external_key
        FROM element_external_refs eer
        WHERE ql.element_id = eer.element_id
          AND ql.project_id = eer.project_id
          AND eer.system = 'IFC_GLOBAL_ID'
        """
    )
    op.execute(
        """
        UPDATE qto_lines ql
        SET element_name = ev.name
        FROM element_versions ev
        WHERE ql.element_id = ev.element_id
          AND ql.revision_id = ev.revision_id
        """
    )
    # Remove any accidental pre-existing duplicate rows keeping the lowest ctid before adding UQ constraint.
    op.execute(
        """
        DELETE FROM qto_lines a
        USING qto_lines b
        WHERE a.ctid > b.ctid
          AND a.snapshot_id = b.snapshot_id
          AND a.element_id = b.element_id
          AND a.metric_name = b.metric_name
          AND NOT EXISTS (SELECT 1 FROM cost_estimate_lines cel WHERE cel.qto_line_id = a.id)
        """
    )

    op.alter_column("qto_lines", "project_id", nullable=False)
    op.alter_column("qto_lines", "revision_id", nullable=False)
    op.create_foreign_key("fk_qto_lines_project_id", "qto_lines", "projects", ["project_id"], ["id"])
    op.create_foreign_key(
        "fk_qto_lines_revision_id", "qto_lines", "project_revisions", ["revision_id"], ["id"]
    )
    op.create_index("ix_qto_lines_project_id", "qto_lines", ["project_id"])
    op.create_index("ix_qto_lines_revision_id", "qto_lines", ["revision_id"])
    op.create_index("ix_qto_lines_ifc_global_id", "qto_lines", ["ifc_global_id"])
    op.create_unique_constraint(
        "uq_qto_line_snapshot_element_metric",
        "qto_lines",
        ["snapshot_id", "element_id", "metric_name"],
    )

    # --- cost_catalogs versioning columns ---
    op.add_column(
        "cost_catalogs",
        sa.Column("version_number", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column("cost_catalogs", sa.Column("parent_catalog_id", sa.Uuid(), nullable=True))
    op.add_column("cost_catalogs", sa.Column("notes", sa.Text(), nullable=True))
    op.add_column(
        "cost_catalogs",
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    # Sequentially number any pre-existing catalogs that share (project_id, name).
    op.execute(
        """
        WITH ranked AS (
            SELECT id,
                   ROW_NUMBER() OVER (PARTITION BY project_id, name ORDER BY effective_date, id) AS rn
            FROM cost_catalogs
        )
        UPDATE cost_catalogs cc
        SET version_number = ranked.rn
        FROM ranked
        WHERE cc.id = ranked.id
        """
    )
    op.create_foreign_key(
        "fk_cost_catalogs_parent_catalog_id",
        "cost_catalogs",
        "cost_catalogs",
        ["parent_catalog_id"],
        ["id"],
    )
    op.create_unique_constraint(
        "uq_cost_catalog_project_name_version",
        "cost_catalogs",
        ["project_id", "name", "version_number"],
    )

    # --- cost_catalog_items provenance overrides ---
    op.add_column("cost_catalog_items", sa.Column("rate_source", sa.Text(), nullable=True))
    op.add_column("cost_catalog_items", sa.Column("effective_date", sa.Date(), nullable=True))

    # --- cost_estimates metadata & disclaimer ---
    op.add_column("cost_estimates", sa.Column("catalog_version_number", sa.Integer(), nullable=True))
    op.add_column("cost_estimates", sa.Column("report_disclaimer", sa.Text(), nullable=True))
    op.add_column(
        "cost_estimates",
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.execute(
        """
        UPDATE cost_estimates ce
        SET catalog_version_number = cc.version_number
        FROM cost_catalogs cc
        WHERE ce.catalog_id = cc.id
        """
    )

    # --- cost_estimate_lines unit & note traceability ---
    op.add_column("cost_estimate_lines", sa.Column("qto_unit", sa.Text(), nullable=True))
    op.add_column("cost_estimate_lines", sa.Column("catalog_unit", sa.Text(), nullable=True))
    op.add_column("cost_estimate_lines", sa.Column("note", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("cost_estimate_lines", "note")
    op.drop_column("cost_estimate_lines", "catalog_unit")
    op.drop_column("cost_estimate_lines", "qto_unit")

    op.drop_column("cost_estimates", "created_at")
    op.drop_column("cost_estimates", "report_disclaimer")
    op.drop_column("cost_estimates", "catalog_version_number")

    op.drop_column("cost_catalog_items", "effective_date")
    op.drop_column("cost_catalog_items", "rate_source")

    op.drop_constraint("uq_cost_catalog_project_name_version", "cost_catalogs", type_="unique")
    op.drop_constraint("fk_cost_catalogs_parent_catalog_id", "cost_catalogs", type_="foreignkey")
    op.drop_column("cost_catalogs", "created_at")
    op.drop_column("cost_catalogs", "notes")
    op.drop_column("cost_catalogs", "parent_catalog_id")
    op.drop_column("cost_catalogs", "version_number")

    op.drop_constraint("uq_qto_line_snapshot_element_metric", "qto_lines", type_="unique")
    op.drop_index("ix_qto_lines_ifc_global_id", table_name="qto_lines")
    op.drop_index("ix_qto_lines_revision_id", table_name="qto_lines")
    op.drop_index("ix_qto_lines_project_id", table_name="qto_lines")
    op.drop_constraint("fk_qto_lines_revision_id", "qto_lines", type_="foreignkey")
    op.drop_constraint("fk_qto_lines_project_id", "qto_lines", type_="foreignkey")
    op.drop_column("qto_lines", "calculation_method")
    op.drop_column("qto_lines", "element_name")
    op.drop_column("qto_lines", "ifc_class")
    op.drop_column("qto_lines", "ifc_global_id")
    op.drop_column("qto_lines", "revision_id")
    op.drop_column("qto_lines", "project_id")
