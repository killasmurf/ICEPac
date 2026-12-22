"""Work queue, bulk approval and snapshot schemas."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator


class WorkItem(BaseModel):
    wbs_id: int
    project_id: int
    project_name: str
    wbs_code: Optional[str] = None
    wbs_title: str
    approval_status: str
    submitted_by: Optional[str] = None
    rejection_comment: Optional[str] = None
    total_pert: float = 0.0
    updated_at: datetime


class WorkQueue(BaseModel):
    items: list[WorkItem]
    total: int


class WorkQueueResponse(BaseModel):
    to_approve: WorkQueue
    returned: WorkQueue
    no_estimate: WorkQueue


class BulkApprovalRequest(BaseModel):
    action: Literal["approve", "reject"]
    wbs_ids: list[int] = Field(min_length=1, max_length=200)
    comment: Optional[str] = None

    @model_validator(mode="after")
    def reject_needs_a_reason(self):
        if self.action == "reject" and not (self.comment or "").strip():
            raise ValueError("Say why the items are rejected")
        return self


class BulkApprovalResult(BaseModel):
    wbs_id: int
    ok: bool
    error: Optional[str] = None


class BulkApprovalResponse(BaseModel):
    results: list[BulkApprovalResult]
    succeeded: int
    failed: int


class SnapshotCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255, pattern=r"\S")


class SnapshotResponse(BaseModel):
    id: int
    name: str
    reason: str
    created_by: Optional[str] = None
    total_pert: float
    created_at: datetime

    model_config = {"from_attributes": True}


class SnapshotListResponse(BaseModel):
    items: list[SnapshotResponse]
    total: int


class SnapshotSide(BaseModel):
    name: str
    total_pert: float
    confidence_80_low: float
    confidence_80_high: float
    risk_exposure: float


class SnapshotChange(BaseModel):
    wbs_id: int
    wbs_code: Optional[str] = None
    wbs_title: str
    kind: Literal["added", "removed", "changed"]
    before: float
    after: float
    change: float


class SnapshotComparison(BaseModel):
    before: SnapshotSide
    after: SnapshotSide
    change: float
    items: list[SnapshotChange]
