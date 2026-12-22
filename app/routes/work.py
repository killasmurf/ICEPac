"""Work queue, bulk approval, WBS editing and estimate snapshots."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user, require_any_role
from app.models.schemas.wbs import WBSCreate, WBSReorder, WBSResponse, WBSUpdate
from app.models.schemas.work import (
    BulkApprovalRequest,
    BulkApprovalResponse,
    BulkApprovalResult,
    SnapshotComparison,
    SnapshotCreate,
    SnapshotListResponse,
    SnapshotResponse,
    WorkQueueResponse,
)
from app.repositories.wbs_repository import WBSRepository
from app.services.approval_service import ApprovalService
from app.services.audit_service import AuditService, serialize_for_audit
from app.services.project_service import ProjectService
from app.services.snapshot_service import CURRENT, SnapshotService
from app.services.wbs_service import WBSService
from app.services.work_queue_service import WorkQueueService

router = APIRouter()

EDITORS = require_any_role("admin", "manager", "user")
APPROVERS = require_any_role("admin", "manager")


def _item(db: Session, project_id: int, wbs_id: int):
    ProjectService(db).get_or_404(project_id)
    item = WBSRepository(db).get(wbs_id)
    if not item or item.project_id != project_id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "WBS item not found in this project"
        )
    return item


# ---- Work queue --------------------------------------------------------------


@router.get("/my-work", response_model=WorkQueueResponse, tags=["Work"])
def my_work(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """Items to approve, items returned to me, and items with no estimate."""
    return WorkQueueService(db).for_user(current_user)


@router.post("/approvals/bulk", response_model=BulkApprovalResponse, tags=["Work"])
def bulk_approval(
    body: BulkApprovalRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _=Depends(APPROVERS),
):
    """Approve or reject several submitted items; each one succeeds or fails alone."""
    service = ApprovalService(db)
    results, projects = [], {}
    for wbs_id in dict.fromkeys(body.wbs_ids):
        try:
            if body.action == "approve":
                approved = service.approve(
                    wbs_id, current_user.id, current_user.username, snapshot=False
                )
                projects[approved.project_id] = projects.get(approved.project_id, 0) + 1
            else:
                service.reject(
                    wbs_id, current_user.id, current_user.username, body.comment
                )
            results.append(BulkApprovalResult(wbs_id=wbs_id, ok=True))
        except HTTPException as exc:
            db.rollback()
            results.append(
                BulkApprovalResult(wbs_id=wbs_id, ok=False, error=str(exc.detail))
            )
    for project_id, count in projects.items():
        noun = "item" if count == 1 else "items"
        SnapshotService(db).save(
            project_id,
            f"Approved {count} {noun}",
            "approval",
            current_user.username,
        )
    done = sum(r.ok for r in results)
    return BulkApprovalResponse(
        results=results, succeeded=done, failed=len(results) - done
    )


# ---- WBS editing -------------------------------------------------------------


@router.post(
    "/projects/{project_id}/wbs",
    response_model=WBSResponse,
    status_code=201,
    tags=["Projects"],
)
def create_wbs(
    project_id: int,
    body: WBSCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _=Depends(EDITORS),
):
    """Add a WBS item. Without a code it gets the next number under its parent."""
    ProjectService(db).get_or_404(project_id)
    item = WBSService(db).create(project_id, body)
    AuditService(db).log_create(
        "WBS", item.id, serialize_for_audit(item), current_user.id, request
    )
    db.refresh(item)
    return item


@router.put(
    "/projects/{project_id}/wbs/{wbs_id}", response_model=WBSResponse, tags=["Projects"]
)
def update_wbs(
    project_id: int,
    wbs_id: int,
    body: WBSUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _=Depends(EDITORS),
):
    """Rename an item, change its basis of estimate, or move it (``parent_id``)."""
    item = _item(db, project_id, wbs_id)
    old_values = serialize_for_audit(item)
    item = WBSService(db).update(item, body)
    AuditService(db).log_update(
        "WBS",
        item.id,
        old_values,
        serialize_for_audit(item),
        current_user.id,
        request,
    )
    db.refresh(item)
    return item


@router.post(
    "/projects/{project_id}/wbs/{wbs_id}/reorder",
    response_model=WBSResponse,
    tags=["Projects"],
)
def reorder_wbs(
    project_id: int,
    wbs_id: int,
    body: WBSReorder,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _=Depends(EDITORS),
):
    """Move an item up or down among the items beside it."""
    return WBSService(db).reorder(_item(db, project_id, wbs_id), body.direction)


@router.delete(
    "/projects/{project_id}/wbs/{wbs_id}", status_code=204, tags=["Projects"]
)
def delete_wbs(
    project_id: int,
    wbs_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _=Depends(EDITORS),
):
    """Delete an item with its sub-items and their draft estimates."""
    item = _item(db, project_id, wbs_id)
    old_values = serialize_for_audit(item)
    old_values["items_deleted"] = WBSService(db).delete(item)
    AuditService(db).log_delete("WBS", wbs_id, old_values, current_user.id, request)


# ---- Snapshots ---------------------------------------------------------------


@router.get(
    "/projects/{project_id}/snapshots",
    response_model=SnapshotListResponse,
    tags=["Snapshots"],
)
def list_snapshots(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    items = SnapshotService(db).list(project_id)
    return SnapshotListResponse(items=items, total=len(items))


@router.post(
    "/projects/{project_id}/snapshots",
    response_model=SnapshotResponse,
    status_code=201,
    tags=["Snapshots"],
)
def create_snapshot(
    project_id: int,
    body: SnapshotCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    _=Depends(EDITORS),
):
    """Save the project's estimate as it stands now."""
    return SnapshotService(db).save(
        project_id, body.name.strip(), "manual", current_user.username
    )


@router.get(
    "/projects/{project_id}/snapshots/compare",
    response_model=SnapshotComparison,
    tags=["Snapshots"],
)
def compare_snapshots(
    project_id: int,
    before: str = Query(..., pattern=r"^(\d+|current)$"),
    after: str = Query(CURRENT, pattern=r"^(\d+|current)$"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """What changed between two snapshots, or a snapshot and the current estimate."""
    return SnapshotService(db).compare(project_id, before, after)
