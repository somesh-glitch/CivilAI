"""upgrade_schedule_4d_module

Revision ID: d7a3c9e1f402
Revises: c4f1a9b8e201
Create Date: 2026-12-31 19:35:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d7a3c9e1f402"
down_revision: str | None = "c4f1a9b8e201"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("schedule_versions", sa.Column("description", sa.Text(), nullable=True))
    op.add_column(
        "schedule_versions",
        sa.Column("is_demo_data", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "schedule_versions",
        sa.Column(
            "approval_status",
            sa.Text(),
            nullable=False,
            server_default="UNAPPROVED_DRAFT",
        ),
    )

    op.add_column("schedule_tasks", sa.Column("description", sa.Text(), nullable=True))
    op.add_column(
        "schedule_tasks",
        sa.Column("is_milestone", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column("schedule_tasks", sa.Column("manual_start_date", sa.Date(), nullable=True))
    op.add_column("schedule_tasks", sa.Column("manual_finish_date", sa.Date(), nullable=True))
    op.add_column(
        "schedule_tasks",
        sa.Column(
            "data_origin",
            sa.Text(),
            nullable=False,
            server_default="USER_MANUAL_INPUT",
        ),
    )

    op.alter_column("schedule_tasks", "duration_days", existing_type=sa.Integer(), nullable=True)
    op.drop_constraint("ck_task_duration_nonneg", "schedule_tasks", type_="check")
    op.create_check_constraint(
        "ck_task_duration_nonneg",
        "schedule_tasks",
        "duration_days IS NULL OR duration_days >= 0",
    )


def downgrade() -> None:
    op.execute("UPDATE schedule_tasks SET duration_days = 0 WHERE duration_days IS NULL")
    op.drop_constraint("ck_task_duration_nonneg", "schedule_tasks", type_="check")
    op.create_check_constraint(
        "ck_task_duration_nonneg",
        "schedule_tasks",
        "duration_days >= 0",
    )
    op.alter_column("schedule_tasks", "duration_days", existing_type=sa.Integer(), nullable=False)

    op.drop_column("schedule_tasks", "data_origin")
    op.drop_column("schedule_tasks", "manual_finish_date")
    op.drop_column("schedule_tasks", "manual_start_date")
    op.drop_column("schedule_tasks", "is_milestone")
    op.drop_column("schedule_tasks", "description")

    op.drop_column("schedule_versions", "approval_status")
    op.drop_column("schedule_versions", "is_demo_data")
    op.drop_column("schedule_versions", "description")
