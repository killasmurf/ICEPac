"""Local content, duty setting, estimate revisions and safe re-import.

Revision ID: 009_stage1_corrections
Revises: 008_resource_supplier
Create Date: 2026-12-22 00:00:00.000000

* ``tblProjects``: ``include_duty_in_totals`` and ``local_content_target_pct``.
* ``tblResourceAssignment``: the three percentages lose their server defaults, so
  "not entered" (NULL) differs from a real 0. Rows where AII and import content
  are both 0 state nothing about origin, so they become NULL. Their duty rate
  could not have applied to anything, and the old default was 100, so it goes too.
* ``tblWBS``: ``submitted_by``, ``self_approved`` and ``removed_from_schedule``.
* ``tblImportJobs``: ``summary`` of what a re-import changed.
* ``tblEstimateRevisions``: a copy of each approved estimate.
"""

import sqlalchemy as sa

from alembic import op

revision = "009_stage1_corrections"
down_revision = "008_resource_supplier"
branch_labels = None
depends_on = None

PERCENTAGES = {"duty_pct": "100", "import_content_pct": "0", "aii_pct": "0"}


def _flag(name: str) -> sa.Column:
    return sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.false())


def upgrade() -> None:
    with op.batch_alter_table("tblProjects") as batch:
        batch.add_column(_flag("include_duty_in_totals"))
        batch.add_column(
            sa.Column("local_content_target_pct", sa.Numeric(5, 2), nullable=True)
        )

    with op.batch_alter_table("tblResourceAssignment") as batch:
        for name in PERCENTAGES:
            batch.alter_column(
                name, existing_type=sa.Numeric(5, 2), server_default=None
            )
    op.execute(
        'UPDATE "tblResourceAssignment" '
        "SET duty_pct = NULL, import_content_pct = NULL, aii_pct = NULL "
        "WHERE COALESCE(import_content_pct, 0) = 0 AND COALESCE(aii_pct, 0) = 0"
    )

    with op.batch_alter_table("tblWBS") as batch:
        batch.add_column(sa.Column("submitted_by", sa.String(255), nullable=True))
        batch.add_column(_flag("self_approved"))
        batch.add_column(_flag("removed_from_schedule"))

    with op.batch_alter_table("tblImportJobs") as batch:
        batch.add_column(sa.Column("summary", sa.JSON(), nullable=True))

    op.create_table(
        "tblEstimateRevisions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("wbs_id", sa.Integer(), sa.ForeignKey("tblWBS.id"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("approver", sa.String(255), nullable=True),
        sa.Column("approved_at", sa.DateTime(), nullable=True),
        _flag("self_approved"),
        sa.Column("total_pert", sa.Numeric(18, 2), nullable=False),
        sa.Column("assignments", sa.JSON(), nullable=False),
        sa.Column("risks", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("wbs_id", "revision", name="uq_estimate_revision"),
    )
    op.create_index(
        op.f("ix_tblEstimateRevisions_id"), "tblEstimateRevisions", ["id"]
    )
    op.create_index(
        op.f("ix_tblEstimateRevisions_wbs_id"), "tblEstimateRevisions", ["wbs_id"]
    )


def downgrade() -> None:
    op.drop_table("tblEstimateRevisions")
    with op.batch_alter_table("tblImportJobs") as batch:
        batch.drop_column("summary")
    with op.batch_alter_table("tblWBS") as batch:
        batch.drop_column("removed_from_schedule")
        batch.drop_column("self_approved")
        batch.drop_column("submitted_by")
    with op.batch_alter_table("tblResourceAssignment") as batch:
        for name, default in PERCENTAGES.items():
            batch.alter_column(
                name, existing_type=sa.Numeric(5, 2), server_default=default
            )
    with op.batch_alter_table("tblProjects") as batch:
        batch.drop_column("local_content_target_pct")
        batch.drop_column("include_duty_in_totals")
