"""WBS (Work Breakdown Structure) schemas."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field


class WBSResponse(BaseModel):
    """Flat WBS item response."""

    id: int
    project_id: int
    task_unique_id: Optional[int] = None
    wbs_code: Optional[str] = None
    wbs_title: str
    outline_level: int = 0
    parent_id: Optional[int] = None

    # Schedule dates
    schedule_start: Optional[datetime] = None
    schedule_finish: Optional[datetime] = None
    baseline_start: Optional[datetime] = None
    baseline_finish: Optional[datetime] = None
    late_start: Optional[datetime] = None
    late_finish: Optional[datetime] = None
    actual_start: Optional[datetime] = None
    actual_finish: Optional[datetime] = None

    # Duration
    duration: Optional[float] = None
    duration_units: Optional[str] = None

    # Progress & cost
    percent_complete: Optional[float] = 0.0
    cost: Optional[float] = None
    baseline_cost: Optional[float] = None

    # Flags
    is_milestone: bool = False
    is_summary: bool = False
    is_critical: bool = False

    # Display
    resource_names: Optional[str] = None
    notes: Optional[str] = None

    # Estimation (BOE)
    requirements: Optional[str] = None
    assumptions: Optional[str] = None
    basis_sources: Optional[str] = None

    # Approval workflow (Phase 4)
    approver: Optional[str] = None
    approver_date: Optional[datetime] = None
    estimate_revision: int = 0
    approval_status: str = "draft"
    self_approved: bool = False
    removed_from_schedule: bool = False
    rejection_comment: Optional[str] = None
    submitted_by: Optional[str] = None
    sort_order: int = 0

    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class WBSCreate(BaseModel):
    wbs_title: str = Field(min_length=1, max_length=500, pattern=r"\S")
    wbs_code: Optional[str] = Field(default=None, max_length=100)
    parent_id: Optional[int] = None
    schedule_start: Optional[datetime] = None
    schedule_finish: Optional[datetime] = None
    requirements: Optional[str] = None
    assumptions: Optional[str] = None
    basis_sources: Optional[str] = None


class WBSUpdate(BaseModel):
    """All fields optional; ``parent_id: null`` moves the item to the top level."""

    wbs_title: Optional[str] = Field(
        default=None, min_length=1, max_length=500, pattern=r"\S"
    )
    wbs_code: Optional[str] = Field(default=None, max_length=100)
    parent_id: Optional[int] = None
    schedule_start: Optional[datetime] = None
    schedule_finish: Optional[datetime] = None
    requirements: Optional[str] = None
    assumptions: Optional[str] = None
    basis_sources: Optional[str] = None


class WBSReorder(BaseModel):
    direction: Literal["up", "down"]


class WBSTreeNode(WBSResponse):
    """WBS item with nested children for tree display."""

    children: list["WBSTreeNode"] = []


class WBSListResponse(BaseModel):
    """Flat paginated WBS list."""

    items: list[WBSResponse]
    total: int
    skip: int
    limit: int


class WBSTreeResponse(BaseModel):
    """Hierarchical WBS tree."""

    items: list[WBSTreeNode]
    total: int
