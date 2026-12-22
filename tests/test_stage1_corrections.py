"""The nine corrections of stage 1, tested through the API."""

import math
import re
from decimal import Decimal

import pytest

from app.core.config import settings
from app.models.database.assignment import ResourceAssignment
from app.models.database.estimate_revision import EstimateRevision
from app.models.database.risk import Risk
from app.models.database.user import UserRole
from app.models.database.wbs import WBS
from app.services.mpp_parser import ParsedTask
from app.services.schedule_merge import DifferentScheduleError, ScheduleMerge
from tests.helpers import auth, iter_api_routes, make_user, seed_project

API = "/api/v1"


@pytest.fixture
def data(db):
    return seed_project(db)


@pytest.fixture
def admin(db):
    return make_user(db, "boss", UserRole.ADMIN)


@pytest.fixture
def manager(db):
    return make_user(db, "mandy", UserRole.MANAGER)


@pytest.fixture
def editor(db):
    return make_user(db, "eddie", UserRole.USER)


@pytest.fixture
def viewer(db):
    return make_user(db, "vera", UserRole.VIEWER)


def report(client, user, project_id, report_type, **filters):
    resp = client.post(
        f"{API}/reports/generate",
        json={
            "report_type": report_type,
            "filters": {"project_id": project_id, **filters},
        },
        headers=auth(user),
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def estimation(client, user, project_id):
    resp = client.get(f"{API}/projects/{project_id}/estimation", headers=auth(user))
    assert resp.status_code == 200, resp.text
    return resp.json()


def set_content(db, data, **by_wbs):
    """by_wbs: root_a=(aii, import, duty)"""
    for name, (aii, imported, duty) in by_wbs.items():
        for a in db.query(ResourceAssignment).filter_by(wbs_id=data[name].id):
            a.aii_pct, a.import_content_pct, a.duty_pct = aii, imported, duty
    db.commit()


# ---- 1. one range everywhere -------------------------------------------------

COST_REPORTS = [
    "cost_by_wbs",
    "cost_by_resource",
    "cost_by_supplier",
    "cost_by_eoc",
    "cost_by_technique",
    "cost_by_region",
    "boe_summary",
    "boe_by_wbs",
]


@pytest.mark.parametrize("include_duty", [False, True])
def test_every_surface_shows_the_same_total_and_range(
    client, db, data, admin, include_duty
):
    set_content(db, data, root_a=(40, 60, 50), child=(100, 0, 5), root_b=(None,) * 3)
    data["project"].include_duty_in_totals = include_duty
    db.commit()
    pid = data["project"].id

    page = estimation(client, admin, pid)
    expected = [
        round(page[k], 2)
        for k in (
            "total_pert_estimate",
            "total_std_deviation",
            "confidence_80_low",
            "confidence_80_high",
        )
    ]
    for report_type in COST_REPORTS:
        totals = report(client, admin, pid, report_type)["totals"]
        assert [
            totals[k]
            for k in (
                "pert_total",
                "std_dev",
                "confidence_80_low",
                "confidence_80_high",
            )
        ] == expected, report_type

    row = report(client, admin, pid, "project_summary")["rows"][0]
    assert [
        row[k]
        for k in (
            "total_pert",
            "combined_std_dev",
            "confidence_80_low",
            "confidence_80_high",
        )
    ] == expected
    boe = report(client, admin, pid, "boe_detailed")["totals"]
    assert boe["pert_estimate"] == expected[0]

    stats = client.get(f"{API}/dashboard/stats", headers=auth(admin)).json()
    assert stats["estimation"]["total_pert"] == expected[0]
    portfolio = client.get(f"{API}/dashboard/portfolio", headers=auth(admin)).json()
    assert portfolio["projects"][0]["total_pert"] == expected[0]
    assert round(sum(w["total_pert_estimate"] for w in page["wbs_summaries"]), 2) == (
        expected[0]
    )


def test_range_is_root_sum_of_squares(client, data, admin):
    page = estimation(client, admin, data["project"].id)
    spreads = [(400 - 100) / 6, (50 - 10) / 6, (2 - 1) / 6]
    std = math.sqrt(sum(s * s for s in spreads))
    assert page["total_std_deviation"] == pytest.approx(std)
    assert page["confidence_80_high"] - page["confidence_80_low"] == pytest.approx(
        2 * 1.28 * std
    )


# ---- 2. safe re-import -------------------------------------------------------


def task(uid, name, code, parent=None, level=0):
    return ParsedTask(
        unique_id=uid,
        name=name,
        wbs_code=code,
        outline_level=level,
        parent_unique_id=parent,
    )


@pytest.fixture
def scheduled(db, data):
    """The seeded items, as if they had come from a schedule, plus an empty one."""
    data["root_a"].task_unique_id = 1
    data["child"].task_unique_id = 2
    data["root_b"].task_unique_id = 3
    empty = WBS(
        project_id=data["project"].id,
        task_unique_id=4,
        wbs_code="3",
        wbs_title="Nothing here",
    )
    db.add(empty)
    db.commit()
    return data


def test_reimport_keeps_estimates_and_reports_changes(db, scheduled):
    pid = scheduled["project"].id
    ids = {k: scheduled[k].id for k in ("root_a", "root_b", "child")}
    summary = ScheduleMerge(db, pid).apply(
        [
            task(1, "Root A renamed", "1"),
            task(9, "New phase", "1.5", parent=1, level=1),
            task(2, "Child A1", "1.5.1", parent=9, level=2),
        ]
    )
    assert summary["added"] == 1
    assert summary["updated"] == 2
    assert summary["removed"] == 1  # the empty item
    assert summary["kept_not_in_schedule"] == 1
    assert [w["id"] for w in summary["kept_items"]] == [ids["root_b"]]
    assert summary["renamed_items"][0]["from"] == "Root A"
    assert summary["renamed_items"][0]["has_estimate"] is True

    db.expire_all()
    assert db.query(ResourceAssignment).count() == 3
    assert db.query(Risk).count() == 3
    child, root_b = db.get(WBS, ids["child"]), db.get(WBS, ids["root_b"])
    new = db.query(WBS).filter_by(task_unique_id=9).one()
    assert child.parent_id == new.id and new.parent_id == ids["root_a"]
    assert child.wbs_code == "1.5.1"
    assert root_b.removed_from_schedule is True

    # The task comes back: the flag clears.
    ScheduleMerge(db, pid).apply(
        [
            task(1, "Root A renamed", "1"),
            task(2, "Child A1", "1.1", 1, 1),
            task(3, "Root B", "2"),
        ]
    )
    db.expire_all()
    assert db.get(WBS, ids["root_b"]).removed_from_schedule is False
    assert db.query(WBS).filter_by(task_unique_id=9).count() == 0


def test_deleting_a_parent_keeps_its_estimated_child(db, scheduled):
    pid = scheduled["project"].id
    child_id = scheduled["child"].id
    parent = WBS(project_id=pid, task_unique_id=7, wbs_code="7", wbs_title="Shell")
    db.add(parent)
    db.commit()
    scheduled["child"].parent_id = parent.id
    db.commit()
    ScheduleMerge(db, pid).apply([task(1, "Root A", "1"), task(3, "Root B", "2")])
    db.expire_all()
    child = db.get(WBS, child_id)
    assert child.parent_id is None and child.removed_from_schedule is True
    assert db.query(ResourceAssignment).filter_by(wbs_id=child_id).count() == 1


def test_another_projects_file_is_refused_and_changes_nothing(db, scheduled):
    with pytest.raises(DifferentScheduleError, match="different schedule"):
        ScheduleMerge(db, scheduled["project"].id).apply(
            [task(1, "Mobilise", "A"), task(2, "Dig", "B"), task(3, "Pour", "C")]
        )
    db.rollback()
    titles = {w.wbs_title for w in db.query(WBS)}
    assert titles == {"Root A", "Root B", "Child A1", "Nothing here"}


# ---- 3. revisions, 7. self-approval ------------------------------------------


def act(client, user, data, action, name="root_a", comment=None):
    return client.post(
        f"{API}/projects/{data['project'].id}/wbs/{data[name].id}/approval",
        json={"action": action, "comment": comment},
        headers=auth(user),
    )


def test_revising_keeps_the_approved_copy(client, db, data, editor, manager):
    pid, wid = data["project"].id, data["root_a"].id
    assert act(client, editor, data, "submit").status_code == 200
    approved = act(client, manager, data, "approve").json()
    assert approved["estimate_revision"] == 1 and approved["self_approved"] is False
    assert act(client, editor, data, "reset").status_code == 409

    assert act(client, editor, data, "revise").json()["approval_status"] == "draft"
    a = db.query(ResourceAssignment).filter_by(wbs_id=wid).one()
    resp = client.put(
        f"{API}/projects/{pid}/wbs/{wid}/assignments/{a.id}",
        json={"likely_estimate": 300},
        headers=auth(editor),
    )
    assert resp.status_code == 200
    act(client, editor, data, "submit")
    assert act(client, manager, data, "approve").json()["estimate_revision"] == 2

    body = client.get(
        f"{API}/projects/{pid}/wbs/{wid}/revisions", headers=auth(editor)
    ).json()
    assert [r["revision"] for r in body["items"]] == [2, 1]
    assert body["items"][1]["assignments"][0]["likely_estimate"] == 200.0
    assert body["items"][1]["total_pert"] == pytest.approx(216.67)
    assert body["items"][0]["assignments"][0]["likely_estimate"] == 300.0
    assert len(body["items"][1]["risks"]) == 1


def test_item_approved_before_copies_existed_is_copied_on_revise(
    client, db, data, editor
):
    data["root_a"].approval_status = "approved"
    data["root_a"].estimate_revision = 1
    db.commit()
    assert act(client, editor, data, "revise").status_code == 200
    assert db.query(EstimateRevision).one().revision == 1


def test_only_an_approved_item_can_be_revised(client, data, editor):
    assert act(client, editor, data, "revise").status_code == 409


def test_self_approval_is_marked_or_blocked(client, data, manager, monkeypatch):
    act(client, manager, data, "submit")
    monkeypatch.setattr(settings, "ALLOW_SELF_APPROVAL", False)
    assert act(client, manager, data, "approve").status_code == 403
    monkeypatch.setattr(settings, "ALLOW_SELF_APPROVAL", True)
    body = act(client, manager, data, "approve").json()
    assert body["self_approved"] is True and body["submitted_by"] == "mandy"


# ---- 4 and 5. audit reports --------------------------------------------------

AUDIT = ["change_history", "estimator_activity", "approver_activity"]


def test_audit_reports_are_admin_only(client, data, admin, manager, editor):
    body = {
        "report_type": "change_history",
        "filters": {"project_id": data["project"].id},
    }
    routes = ["generate", "export", "jobs"]
    routes += [t.replace("_", "-") for t in AUDIT]
    for user in (manager, editor):
        for route in routes:
            resp = client.post(f"{API}/reports/{route}", json=body, headers=auth(user))
            assert resp.status_code == 403, route
        catalog = client.get(f"{API}/reports/catalog", headers=auth(user)).json()
        assert "audit" not in catalog and "cost_control" in catalog
        types = client.get(f"{API}/reports/types", headers=auth(user)).json()
        assert not {t["value"] for t in types} & set(AUDIT)
    catalog = client.get(f"{API}/reports/catalog", headers=auth(admin)).json()
    assert "audit" in catalog


def test_audit_reports_show_real_activity_of_one_project(
    client, db, data, admin, editor, manager
):
    pid, wid = data["project"].id, data["root_a"].id
    created = client.post(
        f"{API}/projects/{pid}/wbs/{wid}/assignments",
        json={"resource_code": "PM", "likely_estimate": 5, "worst_estimate": 9},
        headers=auth(editor),
    ).json()
    client.delete(
        f"{API}/projects/{pid}/wbs/{wid}/assignments/{created['id']}",
        headers=auth(editor),
    )
    act(client, editor, data, "submit")
    act(client, manager, data, "approve")
    other = client.post(
        f"{API}/projects", json={"project_name": "Other"}, headers=auth(admin)
    ).json()
    client.put(
        f"{API}/projects/{other['id']}",
        json={"description": "x"},
        headers=auth(admin),
    )

    estimator = report(client, admin, pid, "estimator_activity")["rows"]
    assert [(r["action"], r["user"]) for r in estimator] == [
        ("DELETE", "eddie"),
        ("CREATE", "eddie"),
    ]
    approver = report(client, admin, pid, "approver_activity")["rows"]
    assert [(r["action"], r["user"]) for r in approver] == [
        ("APPROVE", "mandy"),
        ("SUBMIT", "eddie"),
    ]
    assert report(client, admin, pid, "change_history")["row_count"] == 4
    history = report(client, admin, other["id"], "change_history")["rows"]
    assert [r["entity_type"] for r in history] == ["Project"]


def test_report_jobs_are_private(client, db, data, admin, editor, manager):
    from app.repositories.report_repository import ReportRepository

    job = ReportRepository(db).create_job(editor.id, "cost_by_wbs", {}, "pdf")
    url = f"{API}/reports/jobs/{job.id}"
    assert client.get(url, headers=auth(manager)).status_code == 404
    assert client.get(url, headers=auth(editor)).status_code == 200
    assert client.get(url, headers=auth(admin)).status_code == 200


def test_sign_ins_in_recent_activity_are_admin_only(client, db, data, admin, editor):
    from app.services.audit_service import AuditService

    AuditService(db).log_login(editor.id)
    for user, expected in ((admin, True), (editor, False)):
        stats = client.get(f"{API}/dashboard/stats", headers=auth(user)).json()
        seen = {a["entity_type"] for a in stats["recent_activity"]}
        assert ("User" in seen) is expected


# ---- 6. viewers are read-only ------------------------------------------------

# Writes a viewer may make: their own session and password, and running reports.
VIEWER_MAY = ("/auth/", "/reports/")


def test_viewer_is_refused_by_every_write_route(client, data, viewer):
    checked = 0
    for route in iter_api_routes():
        for method in set(route.methods) & {"POST", "PUT", "PATCH", "DELETE"}:
            path = route.path
            if not path.startswith(API) or any(p in path for p in VIEWER_MAY):
                continue
            url = re.sub(r"{[^}]*}", "1", path)
            resp = client.request(method, url, headers=auth(viewer))
            assert resp.status_code == 403, f"{method} {path}: {resp.status_code}"
            checked += 1
    assert checked > 25


# ---- 8. closed risks ---------------------------------------------------------


def test_closed_risks_leave_the_totals(client, db, data, admin):
    pid = data["project"].id
    risk = db.query(Risk).filter_by(project_id=pid).one()
    risk.status = "closed"
    other = db.query(Risk).filter_by(title="wbs risk 1").one()
    other.status = "mitigated"  # still counts
    db.commit()

    page = estimation(client, admin, pid)
    assert page["total_risks"] == 2 and page["closed_risks"] == 1
    assert page["total_risk_exposure"] == 500 and page["closed_risk_exposure"] == 250
    assert page["risk_adjusted_estimate"] == pytest.approx(
        page["total_pert_estimate"] + 500
    )
    assessment = report(client, admin, pid, "risk_assessment")
    assert assessment["row_count"] == 3
    assert assessment["totals"] == {"exposure": 500, "closed_exposure": 250}
    summary = report(client, admin, pid, "risk_summary")["totals"]
    assert summary["risk_count"] == 2 and summary["total_exposure"] == 500
    assert report(client, admin, pid, "project_summary")["rows"][0]["risk_count"] == 2
    stats = client.get(f"{API}/dashboard/stats", headers=auth(admin)).json()
    assert stats["estimation"]["risks"] == 2
    portfolio = client.get(f"{API}/dashboard/portfolio", headers=auth(admin)).json()
    assert portfolio["projects"][0]["risk_count"] == 2


# ---- 9. local content and duty -----------------------------------------------


def test_local_content_matches_a_hand_worked_project(client, db, data, admin):
    """$300,000 at 100% AII plus $100,000 at 20% AII and 80% import = 80% AII."""
    db.query(ResourceAssignment).delete()
    for wbs, cost, aii, imported, duty in (
        ("root_a", 300000, 100, 0, None),
        ("root_b", 100000, 20, 80, 5),
    ):
        db.add(
            ResourceAssignment(
                wbs_id=data[wbs].id,
                resource_code="ENG",
                best_estimate=cost,
                likely_estimate=cost,
                worst_estimate=cost,
                aii_pct=aii,
                import_content_pct=imported,
                duty_pct=duty,
            )
        )
    data["project"].local_content_target_pct = Decimal("85")
    db.commit()
    pid = data["project"].id

    page = estimation(client, admin, pid)
    assert page["aii_pct"] == pytest.approx(80)
    assert page["import_content_pct"] == pytest.approx(20)
    assert page["unclassified_pct"] == pytest.approx(0)
    assert page["local_content_shortfall"] == pytest.approx(20000)
    # Duty: 100,000 x 80% imported x 5% = 4,000, recorded but not added.
    assert page["total_duty"] == pytest.approx(4000)
    assert page["total_pert_estimate"] == pytest.approx(400000)

    body = report(client, admin, pid, "local_content")
    assert body["totals"]["base_cost"] == 400000
    assert body["totals"]["aii_pct"] == 80 and body["totals"]["total_duty"] == 4000
    assert {r["breakdown"] for r in body["rows"]} == {
        "Supplier",
        "WBS item",
        "Cost type",
    }

    resp = client.put(
        f"{API}/projects/{pid}",
        json={"include_duty_in_totals": True},
        headers=auth(admin),
    )
    assert resp.json()["include_duty_in_totals"] is True
    page = estimation(client, admin, pid)
    assert page["total_pert_estimate"] == pytest.approx(404000)
    assert page["aii_pct"] == pytest.approx(80)  # measured before duty
    by_wbs = {w["wbs_title"]: w["total_pert_estimate"] for w in page["wbs_summaries"]}
    assert by_wbs["Root B"] == pytest.approx(104000)


def test_blank_differs_from_zero(client, db, data, editor):
    pid, wid = data["project"].id, data["root_b"].id
    url = f"{API}/projects/{pid}/wbs/{wid}/assignments"
    blank = client.post(url, json={"resource_code": "PM"}, headers=auth(editor)).json()
    assert blank["aii_pct"] is None and blank["import_content_pct"] is None
    zero = client.post(
        url,
        json={"resource_code": "PM", "aii_pct": 100, "import_content_pct": 0},
        headers=auth(editor),
    ).json()
    assert float(zero["import_content_pct"]) == 0
    page = estimation(client, editor, pid)
    assert page["unclassified_pct"] == pytest.approx(100)  # both new lines cost $0


def test_content_cannot_exceed_100_percent(client, db, data, editor):
    pid, wid = data["project"].id, data["root_b"].id
    url = f"{API}/projects/{pid}/wbs/{wid}/assignments"
    bad = {"resource_code": "PM", "aii_pct": 60, "import_content_pct": 50}
    assert client.post(url, json=bad, headers=auth(editor)).status_code == 422
    good = client.post(
        url, json={"resource_code": "PM", "aii_pct": 60}, headers=auth(editor)
    ).json()
    resp = client.put(
        f"{url}/{good['id']}", json={"import_content_pct": 41}, headers=auth(editor)
    )
    assert resp.status_code == 422
    resp = client.put(
        f"{url}/{good['id']}", json={"import_content_pct": 40}, headers=auth(editor)
    )
    assert resp.status_code == 200


def test_project_without_costs_has_no_percentages(client, admin):
    pid = client.post(
        f"{API}/projects", json={"project_name": "Empty"}, headers=auth(admin)
    ).json()["id"]
    page = estimation(client, admin, pid)
    assert page["aii_pct"] is None and page["local_content_shortfall"] is None
