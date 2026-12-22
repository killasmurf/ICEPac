"""Stage 2: a project goes from empty to approved without a file import."""

import pytest

from app.core.config import settings
from app.models.database import (
    WBS,
    EstimateSnapshot,
    ResourceAssignment,
    Risk,
    UserRole,
)
from app.services.mpp_parser import ParsedTask
from app.services.schedule_merge import ScheduleMerge
from tests.helpers import auth, make_user, seed_config, seed_project

API = "/api/v1"


class Actor:
    def __init__(self, client, user):
        self.client, self.user = client, user

    def __call__(self, method, path, expect=200, **kw):
        resp = self.client.request(method, API + path, headers=auth(self.user), **kw)
        assert resp.status_code == expect, f"{method} {path}: {resp.text}"
        return resp.json() if resp.content else None


@pytest.fixture
def editor(client, db):
    return Actor(client, make_user(db, "eddie", UserRole.USER))


@pytest.fixture
def manager(client, db):
    return Actor(client, make_user(db, "mandy", UserRole.MANAGER))


@pytest.fixture
def empty(db, manager):
    seed_config(db)
    return manager("POST", "/projects", 201, json={"project_name": "New bid"})["id"]


def add(who, pid, title, parent=None, expect=201, **kw):
    body = {"wbs_title": title, "parent_id": parent, **kw}
    return who("POST", f"/projects/{pid}/wbs", expect, json=body)


def codes(who, pid):
    """Tree as nested (code, title) in display order."""

    def walk(nodes):
        return [(n["wbs_code"], n["wbs_title"], walk(n["children"])) for n in nodes]

    return walk(who("GET", f"/projects/{pid}/wbs/tree")["items"])


def test_empty_project_to_approved_without_an_import(empty, editor, manager):
    design = add(editor, empty, "Design")
    survey = add(editor, empty, "Survey", design["id"])
    url = f"/projects/{empty}/wbs/{survey['id']}"
    editor(
        "PUT",
        url,
        json={"assumptions": "Dry weather", "basis_sources": "Quote 17, Acme"},
    )
    editor(
        "POST",
        f"{url}/assignments",
        201,
        json={
            "resource_code": "ENG",
            "quantity": 10,
            "unit": "day",
            "unit_rate": 100,
            "best_estimate": 900,
            "likely_estimate": 1000,
            "worst_estimate": 1400,
        },
    )
    editor("POST", f"{url}/approval", json={"action": "submit"})
    done = manager("POST", f"{url}/approval", json={"action": "approve"})
    assert done["approval_status"] == "approved"

    page = editor("GET", f"/projects/{empty}/estimation")
    by_title = {w["wbs_title"]: w for w in page["wbs_summaries"]}
    assert by_title["Design"]["total_pert_estimate"] == 0
    assert by_title["Design"]["rollup_pert_estimate"] == pytest.approx(1050)
    assert editor("GET", f"/projects/{empty}")["task_count"] == 2


# ---- WBS editing -------------------------------------------------------------


def test_codes_are_numbered_and_follow_a_move(empty, editor):
    a, b = add(editor, empty, "A"), add(editor, empty, "B")
    a1 = add(editor, empty, "A1", a["id"])
    add(editor, empty, "A11", a1["id"])
    b1 = add(editor, empty, "B1", b["id"])
    assert (a1["wbs_code"], b1["wbs_code"]) == ("1.1", "2.1")

    editor("PUT", f"/projects/{empty}/wbs/{a1['id']}", json={"parent_id": b["id"]})
    assert codes(editor, empty) == [
        ("1", "A", []),
        ("2", "B", [("2.1", "B1", []), ("2.2", "A1", [("2.2.1", "A11", [])])]),
    ]
    items = {
        w["wbs_title"]: w for w in editor("GET", f"/projects/{empty}/wbs")["items"]
    }
    assert items["A11"]["outline_level"] == 2
    assert items["A"]["is_summary"] is False and items["B"]["is_summary"] is True

    editor("PUT", f"/projects/{empty}/wbs/{a1['id']}", json={"parent_id": None})
    assert [c for c, _, _ in codes(editor, empty)] == ["1", "2", "3"]


def test_an_item_cannot_move_inside_itself_or_to_another_project(
    empty, editor, manager
):
    a = add(editor, empty, "A")
    child = add(editor, empty, "A1", a["id"])
    url = f"/projects/{empty}/wbs/{a['id']}"
    editor("PUT", url, 400, json={"parent_id": child["id"]})
    editor("PUT", url, 400, json={"parent_id": a["id"]})
    other = manager("POST", "/projects", 201, json={"project_name": "Other"})["id"]
    foreign = add(editor, other, "X")
    editor("PUT", url, 400, json={"parent_id": foreign["id"]})
    add(editor, empty, "Y", foreign["id"], expect=400)


def test_reorder_among_siblings(empty, editor):
    items = [add(editor, empty, t) for t in "ABC"]
    url = f"/projects/{empty}/wbs/{items[2]['id']}/reorder"
    editor("POST", url, json={"direction": "up"})
    assert [t for _, t, _ in codes(editor, empty)] == ["A", "C", "B"]
    editor("POST", url, json={"direction": "up"})
    editor("POST", url, json={"direction": "up"})  # already first: no change
    assert [t for _, t, _ in codes(editor, empty)] == ["C", "A", "B"]


def test_delete_takes_the_subtree_but_never_approved_work(db, client, editor, manager):
    data = seed_project(db)
    pid, root_a = data["project"].id, data["root_a"].id
    child = f"/projects/{pid}/wbs/{data['child'].id}"
    editor("POST", f"{child}/approval", json={"action": "submit"})
    editor("DELETE", f"/projects/{pid}/wbs/{root_a}", 409)
    manager("POST", f"{child}/approval", json={"action": "approve"})
    editor("POST", f"{child}/approval", json={"action": "revise"})
    editor("DELETE", f"/projects/{pid}/wbs/{root_a}", 409)  # approved copy on record

    editor("DELETE", f"/projects/{pid}/wbs/{data['root_b'].id}", 204)
    db.expire_all()
    assert db.query(WBS).count() == 2
    assert db.query(ResourceAssignment).count() == 2


def test_delete_removes_assignments_and_risks_below(db, editor):
    data = seed_project(db)
    pid = data["project"].id
    editor("DELETE", f"/projects/{pid}/wbs/{data['root_a'].id}", 204)
    db.expire_all()
    assert [w.wbs_title for w in db.query(WBS)] == ["Root B"]
    assert db.query(ResourceAssignment).count() == 1
    assert db.query(Risk).filter(Risk.wbs_id.is_not(None)).count() == 0


def test_locked_items_cannot_be_edited(db, editor):
    data = seed_project(db)
    url = f"/projects/{data['project'].id}/wbs/{data['root_a'].id}"
    editor("POST", f"{url}/approval", json={"action": "submit"})
    editor("PUT", url, 409, json={"assumptions": "late change"})


def test_blank_titles_are_refused(empty, editor):
    add(editor, empty, "   ", expect=422)


def test_reimport_leaves_items_added_in_icepac(db, editor):
    data = seed_project(db)
    data["root_a"].task_unique_id = 1
    data["root_b"].task_unique_id = 2
    shell = WBS(
        project_id=data["project"].id,
        task_unique_id=3,
        wbs_code="3",
        wbs_title="Shell",
    )
    db.add(shell)
    db.commit()
    pid = data["project"].id
    add(editor, pid, "Manual", shell.id)
    ScheduleMerge(db, pid).apply(
        [
            ParsedTask(unique_id=2, name="Root B", wbs_code="1"),
            ParsedTask(unique_id=1, name="Root A", wbs_code="2"),
        ]
    )
    tree = codes(editor, pid)
    assert [t for _, t, _ in tree][:2] == ["Root B", "Root A"]  # schedule order
    shell_row = next(row for row in tree if row[1] == "Shell")
    assert [t for _, t, _ in shell_row[2]] == ["Manual"]


# ---- Basis of estimate -------------------------------------------------------


def test_basis_appears_in_the_boe_reports(db, editor):
    data = seed_project(db)
    pid = data["project"].id
    editor(
        "PUT",
        f"/projects/{pid}/wbs/{data['root_a'].id}",
        json={
            "requirements": "Two crews",
            "assumptions": "Night works",
            "basis_sources": "Job 114",
        },
    )
    for report_type in ("boe_detailed", "boe_by_wbs"):
        body = editor(
            "POST",
            "/reports/generate",
            json={"report_type": report_type, "filters": {"project_id": pid}},
        )
        shown = {c["key"] for c in body["columns"]}
        assert {"assumptions", "basis_sources"} <= shown
        assert body["rows"][0]["assumptions"] == "Night works"
        assert body["rows"][0]["basis_sources"] == "Job 114"


def test_rejection_needs_a_reason_and_shows_it_until_resubmitted(db, editor, manager):
    data = seed_project(db)
    url = f"/projects/{data['project'].id}/wbs/{data['root_a'].id}/approval"
    editor("POST", url, json={"action": "submit"})
    manager("POST", url, 422, json={"action": "reject", "comment": "  "})
    body = manager("POST", url, json={"action": "reject", "comment": "Too low"})
    assert body["rejection_comment"] == "Too low"
    assert editor("POST", url, json={"action": "reset"})["rejection_comment"]
    assert editor("POST", url, json={"action": "submit"})["rejection_comment"] is None


# ---- Quantity, bulk entry and copy -------------------------------------------


def test_bulk_create_saves_fifty_rows_or_reports_each_bad_one(db, editor):
    data = seed_project(db)
    url = f"/projects/{data['project'].id}/wbs/{data['root_b'].id}/assignments"
    row = {
        "resource_code": "ENG",
        "quantity": 2,
        "unit_rate": 50,
        "best_estimate": 90,
        "likely_estimate": 100,
        "worst_estimate": 150,
    }
    before = db.query(ResourceAssignment).count()
    bad = [dict(row) for _ in range(50)]
    bad[4]["resource_code"] = "NOPE"
    bad[9]["likely_estimate"] = "abc"
    bad[19].update(best_estimate=200)
    detail = editor("POST", f"{url}/bulk", 422, json={"items": bad})["detail"]
    assert [(e["row"], e["field"]) for e in detail["errors"]] == [
        (5, "resource_code"),
        (10, "likely_estimate"),
        (20, "best_estimate"),
    ]
    assert db.query(ResourceAssignment).count() == before

    body = editor("POST", f"{url}/bulk", 201, json={"items": [row] * 50})
    assert body["total"] == 50
    assert db.query(ResourceAssignment).count() == before + 50


def test_copy_assignments_from_another_project(db, empty, editor):
    source = add(editor, empty, "Source")
    url = f"/projects/{empty}/wbs/{source['id']}/assignments"
    editor(
        "POST",
        url,
        201,
        json={"resource_code": "PM", "likely_estimate": 5, "worst_estimate": 6},
    )
    target = add(editor, empty, "Target")
    turl = f"/projects/{empty}/wbs/{target['id']}/assignments"
    body = editor("POST", f"{turl}/copy", 201, json={"source_wbs_id": source["id"]})
    assert body["items"][0]["resource_code"] == "PM"
    assert body["items"][0]["wbs_id"] == target["id"]
    editor("POST", f"{turl}/copy", 400, json={"source_wbs_id": target["id"]})
    blank = add(editor, empty, "Blank")
    editor("POST", f"{turl}/copy", 400, json={"source_wbs_id": blank["id"]})


# ---- Snapshots ---------------------------------------------------------------


def test_snapshots_compare_to_the_cent(db, editor, manager):
    data = seed_project(db)
    pid = data["project"].id
    first = editor("POST", f"/projects/{pid}/snapshots", 201, json={"name": "Bid v1"})
    a = db.query(ResourceAssignment).filter_by(wbs_id=data["root_a"].id).one()
    editor(
        "PUT",
        f"/projects/{pid}/wbs/{data['root_a'].id}/assignments/{a.id}",
        json={"likely_estimate": 300.37, "worst_estimate": 450.11},
    )
    editor("DELETE", f"/projects/{pid}/wbs/{data['root_b'].id}", 204)
    new = add(editor, pid, "Extra")
    editor(
        "POST",
        f"/projects/{pid}/wbs/{new['id']}/assignments",
        201,
        json={"resource_code": "ENG", "likely_estimate": 10, "worst_estimate": 10.05},
    )
    body = editor("GET", f"/projects/{pid}/snapshots/compare?before={first['id']}")
    kinds = {i["wbs_title"]: i["kind"] for i in body["items"]}
    assert kinds == {"Root A": "changed", "Root B": "removed", "Extra": "added"}
    moved = round(sum(i["change"] for i in body["items"]), 2)
    assert abs(moved - body["change"]) <= 0.01
    page = editor("GET", f"/projects/{pid}/estimation")
    assert body["after"]["total_pert"] == round(page["total_pert_estimate"], 2)

    second = editor("POST", f"/projects/{pid}/snapshots", 201, json={"name": "v2"})
    same = editor("GET", f"/projects/{pid}/snapshots/compare?before={second['id']}")
    assert same["items"] == [] and same["change"] == 0


def test_approval_and_import_take_snapshots(db, editor, manager):
    data = seed_project(db)
    pid = data["project"].id
    url = f"/projects/{pid}/wbs/{data['root_a'].id}/approval"
    editor("POST", url, json={"action": "submit"})
    manager("POST", url, json={"action": "approve"})
    items = editor("GET", f"/projects/{pid}/snapshots")["items"]
    assert [(s["name"], s["reason"]) for s in items] == [
        ("Approved 1 rev 1", "approval")
    ]
    other = manager("POST", "/projects", 201, json={"project_name": "Z"})["id"]
    snap = items[0]["id"]
    editor("GET", f"/projects/{other}/snapshots/compare?before={snap}", 404)


# ---- Work queue --------------------------------------------------------------


def queue(who):
    body = who("GET", "/my-work")
    return {k: [i["wbs_title"] for i in v["items"]] for k, v in body.items()}


def test_each_item_is_listed_once_for_the_right_person(
    db, client, editor, manager, monkeypatch
):
    data = seed_project(db)
    pid = data["project"].id
    add(editor, pid, "Untouched")
    for name in ("root_a", "root_b"):
        editor(
            "POST",
            f"/projects/{pid}/wbs/{data[name].id}/approval",
            json={"action": "submit"},
        )
    assert queue(manager) == {
        "to_approve": ["Root A", "Root B"],
        "returned": [],
        "no_estimate": ["Untouched"],
    }
    assert queue(editor)["to_approve"] == []

    url = f"/projects/{pid}/wbs/{data['root_a'].id}/approval"
    manager("POST", url, json={"action": "reject", "comment": "Check rates"})
    assert queue(editor)["returned"] == ["Root A"]
    assert queue(manager)["returned"] == []
    editor("POST", url, json={"action": "reset"})
    assert queue(editor)["returned"] == ["Root A"]  # still mine until resubmitted
    editor("POST", url, json={"action": "submit"})
    assert queue(editor)["returned"] == []

    viewer = Actor(client, make_user(db, "vera", UserRole.VIEWER))
    assert queue(viewer) == {"to_approve": [], "returned": [], "no_estimate": []}

    manager("DELETE", f"/projects/{pid}", 204)
    assert queue(manager) == {"to_approve": [], "returned": [], "no_estimate": []}


def test_own_submissions_leave_the_queue_when_self_approval_is_off(
    db, manager, monkeypatch
):
    data = seed_project(db)
    manager(
        "POST",
        f"/projects/{data['project'].id}/wbs/{data['root_a'].id}/approval",
        json={"action": "submit"},
    )
    assert queue(manager)["to_approve"] == ["Root A"]
    monkeypatch.setattr(settings, "ALLOW_SELF_APPROVAL", False)
    assert queue(manager)["to_approve"] == []


def test_bulk_approval_reports_each_item(db, editor, manager):
    data = seed_project(db)
    pid = data["project"].id
    ids = [data[n].id for n in ("root_a", "root_b", "child")]
    for wbs_id in ids[:2]:
        editor(
            "POST",
            f"/projects/{pid}/wbs/{wbs_id}/approval",
            json={"action": "submit"},
        )
    body = {"action": "approve", "wbs_ids": ids}
    editor("POST", "/approvals/bulk", 403, json=body)
    result = manager("POST", "/approvals/bulk", json=body)
    assert (result["succeeded"], result["failed"]) == (2, 1)
    assert "draft" in result["results"][2]["error"]
    assert db.query(EstimateSnapshot).one().name == "Approved 2 items"
    manager("POST", "/approvals/bulk", 422, json={"action": "reject", "wbs_ids": ids})
