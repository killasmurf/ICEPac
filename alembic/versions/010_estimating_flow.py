"""WBS editing, basis of estimate, quantities and estimate snapshots.

Revision ID: 010_estimating_flow
Revises: 009_stage1_corrections
Create Date: 2026-12-22 04:00:00.000000

* ``tblWBS``: ``sort_order`` (filled from the current order), ``basis_sources``
  and ``rejection_comment``.
* ``tblResourceAssignment``: ``quantity``, ``unit`` and ``unit_rate``.
* ``tblEstimateSnapshots``: a copy of a whole project's estimate.
"""

import sqlalchemy as sa

from alembic import op

revision = "010_estimating_flow"
down_revision = "009_stage1_corrections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("tblWBS") as batch:
        batch.add_column(
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0")
        )
        batch.add_column(sa.Column("basis_sources", sa.Text(), nullable=True))
        batch.add_column(sa.Column("rejection_comment", sa.Text(), nullable=True))
    # Items were listed by id until now, so id order keeps every tree as it was.
    op.execute('UPDATE "tblWBS" SET sort_order = id')

    with op.batch_alter_table("tblResourceAssignment") as batch:
        batch.add_column(sa.Column("quantity", sa.Numeric(18, 4), nullable=True))
        batch.add_column(sa.Column("unit", sa.String(50), nullable=True))
        batch.add_column(sa.Column("unit_rate", sa.Numeric(18, 4), nullable=True))

    op.create_table(
        "tblEstimateSnapshots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "project_id", sa.Integer(), sa.ForeignKey("tblProjects.id"), nullable=False
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("reason", sa.String(20), nullable=False),
        sa.Column("created_by", sa.String(255), nullable=True),
        sa.Column("total_pert", sa.Numeric(18, 2), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        op.f("ix_tblEstimateSnapshots_id"), "tblEstimateSnapshots", ["id"]
    )
    op.create_index(
        op.f("ix_tblEstimateSnapshots_project_id"),
        "tblEstimateSnapshots",
        ["project_id"],
    )


def downgrade() -> None:
    op.drop_table("tblEstimateSnapshots")
    with op.batch_alter_table("tblResourceAssignment") as batch:
        batch.drop_column("unit_rate")
        batch.drop_column("unit")
        batch.drop_column("quantity")
    with op.batch_alter_table("tblWBS") as batch:
        batch.drop_column("rejection_comment")
        batch.drop_column("basis_sources")
        batch.drop_column("sort_order")
