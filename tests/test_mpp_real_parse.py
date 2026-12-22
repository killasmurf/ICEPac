"""Read a real MS Project XML file through Java; nothing is mocked.

The mocked parser tests cannot notice a missing Java library, which is how the
bare MPXJ JAR went unnoticed.
"""

import shutil

import pytest

from app.models.database.assignment import ResourceAssignment
from app.models.database.import_job import ImportJob, ImportStatus
from app.models.database.user import UserRole
from app.models.database.wbs import WBS
from app.services.import_service import ImportService
from app.services.mpp_parser import mpxj_classpath
from tests.helpers import make_user, seed_project

pytestmark = pytest.mark.skipif(not shutil.which("java"), reason="needs Java")


def project_xml(tasks) -> bytes:
    rows = "".join(
        f"<Task><UID>{uid}</UID><ID>{i}</ID><Name>{name}</Name><WBS>{code}</WBS>"
        f"<OutlineNumber>{code}</OutlineNumber>"
        f"<OutlineLevel>{code.count('.') + 1}</OutlineLevel>"
        "<Start>2026-01-05T08:00:00</Start><Finish>2026-01-09T17:00:00</Finish></Task>"
        for i, (uid, name, code) in enumerate(tasks, 1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Project xmlns="http://schemas.microsoft.com/project"><Name>P</Name>'
        "<StartDate>2026-01-05T08:00:00</StartDate>"
        f"<Tasks>{rows}</Tasks><Resources/><Assignments/></Project>"
    ).encode()


def test_classpath_has_the_libraries_mpp_and_xml_need():
    names = " ".join(mpxj_classpath())
    assert "poi" in names and "jaxb" in names


def test_import_then_revised_import_keeps_the_estimate(db):
    data = seed_project(db)
    user = make_user(db, "boss", UserRole.ADMIN)
    pid = data["project"].id

    def run(tasks):
        job = ImportJob(
            project_id=pid,
            user_id=user.id,
            filename="plan.xml",
            s3_key="k",
            status=ImportStatus.PENDING,
        )
        db.add(job)
        db.commit()
        service = ImportService(db)
        service._download_from_s3 = lambda key: project_xml(tasks)
        service.process_import(job.id)
        db.refresh(job)
        return job

    first = run([(1, "Design", "1"), (2, "Survey", "1.1"), (3, "Build", "2")])
    assert first.status is ImportStatus.COMPLETED, first.error_message
    for wbs in db.query(WBS).filter(WBS.task_unique_id.in_([2, 3])).all():
        db.add(ResourceAssignment(wbs_id=wbs.id, resource_code="ENG"))
    db.commit()
    before = db.query(ResourceAssignment).count()

    second = run([(1, "Design", "1"), (5, "Permits", "1.1"), (2, "Survey", "1.2")])
    assert second.status is ImportStatus.COMPLETED, second.error_message
    assert "Build" in [w["wbs_title"] for w in second.summary["kept_items"]]
    assert db.query(ResourceAssignment).count() == before
    survey = db.query(WBS).filter_by(task_unique_id=2).one()
    assert survey.wbs_code == "1.2"

    other = run([(2, "Hire crane", "7"), (3, "Paint", "8")])
    assert other.status is ImportStatus.FAILED
    assert "different schedule" in other.error_message
    assert db.query(ResourceAssignment).count() == before
