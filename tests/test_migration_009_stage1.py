"""Migration 009 and the schedule merge on a real PostgreSQL database."""

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from alembic import command
from app.models.database import WBS, Project, ResourceAssignment
from app.services.mpp_parser import ParsedTask
from app.services.schedule_merge import ScheduleMerge
from tests.test_migrations import (  # noqa: F401
    _alembic_config,
    _diffs,
    pg_url,
    requires_postgres,
)

SEED = """
INSERT INTO "tblProjects" (id, project_name, archived, status, created_at, updated_at)
VALUES (1, 'P', false, 'active', now(), now());
INSERT INTO "tblWBS" (id, project_id, task_unique_id, wbs_code, wbs_title,
  outline_level, is_milestone, is_summary, is_critical, approval_status,
  created_at, updated_at)
VALUES (1, 1, 1, '1', 'A', 0, false, false, false, 'draft', now(), now()),
       (2, 1, 2, '2', 'B', 0, false, false, false, 'draft', now(), now());
INSERT INTO "tblResourceAssignment" (id, wbs_id, resource_code, duty_pct,
  import_content_pct, aii_pct, created_at, updated_at)
SELECT n, n, (SELECT resource_code FROM "tblResource" ORDER BY id LIMIT 1),
  100, CASE n WHEN 1 THEN 0 ELSE 30 END, 0, now(), now()
FROM generate_series(1, 2) n;
"""


@requires_postgres
def test_009_upgrade_blanks_unstated_content_and_merge_keeps_it(pg_url):  # noqa: F811
    cfg = _alembic_config(pg_url)
    command.upgrade(cfg, "008_resource_supplier")
    engine = create_engine(pg_url)
    with engine.begin() as conn:
        conn.execute(text(SEED))
    command.upgrade(cfg, "head")
    assert _diffs(pg_url) == []

    with sessionmaker(bind=engine, autoflush=False)() as db:
        rows = db.query(ResourceAssignment).order_by(ResourceAssignment.id).all()
        assert (rows[0].duty_pct, rows[0].import_content_pct, rows[0].aii_pct) == (
            None,
            None,
            None,
        )
        assert float(rows[1].import_content_pct) == 30
        assert db.get(Project, 1).include_duty_in_totals is False

        # PostgreSQL enforces the foreign keys that made a re-import fail.
        db.execute(text("SELECT setval(pg_get_serial_sequence('\"tblWBS\"','id'), 9)"))
        summary = ScheduleMerge(db, 1).apply(
            [
                ParsedTask(unique_id=1, name="A", wbs_code="1", outline_level=0),
                ParsedTask(unique_id=5, name="C", wbs_code="3", outline_level=0),
            ]
        )
        assert summary["added"] == 1 and summary["kept_not_in_schedule"] == 1
        assert db.query(ResourceAssignment).count() == 2
        assert db.get(WBS, 2).removed_from_schedule is True
    engine.dispose()


@requires_postgres
def test_009_round_trip(pg_url):  # noqa: F811
    cfg = _alembic_config(pg_url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "008_resource_supplier")
    command.upgrade(cfg, "head")
    assert _diffs(pg_url) == []
