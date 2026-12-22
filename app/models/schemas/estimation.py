"""Estimation and approval workflow schemas."""

from datetime import datetime
from typing import Optional

from pydantic import AliasChoices, BaseModel, Field


class WBSCostSummary(BaseModel):
    """Cost summary for a single WBS item."""

    wbs_id: int
    wbs_code: Optional[str] = None
    wbs_title: str

    # Assignment aggregates
    assignment_count: int = 0
    total_pert_estimate: float = 0.0
    total_std_deviation: float = 0.0

    # Confidence intervals (80% using z=1.28)
    confidence_80_low: float = 0.0
    confidence_80_high: float = 0.0

    # Duty on imported content; part of the totals only when the project says so
    total_duty: float = 0.0
    include_duty_in_totals: bool = False

    # Risk aggregates: open risks only
    risk_count: int = 0
    total_risk_exposure: float = 0.0
    closed_risk_exposure: float = 0.0

    # Risk-adjusted estimate
    risk_adjusted_estimate: float = 0.0

    # This item plus everything under it
    rollup_pert_estimate: float = 0.0
    rollup_risk_exposure: float = 0.0

    # Approval status
    approval_status: str = "draft"


class CostBreakdownItem(BaseModel):
    """Single item in a cost breakdown (by cost type, region, etc.)."""

    code: str
    description: str
    total_pert: float = 0.0
    assignment_count: int = 0


class SupplierBreakdownItem(BaseModel):
    """Single item in supplier breakdown."""

    code: str
    name: str
    total_pert: float = 0.0
    assignment_count: int = 0


class ProjectEstimationSummary(BaseModel):
    """Full project estimation summary with breakdowns."""

    project_id: int
    project_name: str

    # Totals
    total_wbs_items: int = 0
    total_assignments: int = 0
    total_pert_estimate: float = 0.0
    total_std_deviation: float = 0.0

    # Confidence intervals
    confidence_80_low: float = 0.0
    confidence_80_high: float = 0.0

    # Risks: open only; closed ones are reported apart
    total_risks: int = 0
    total_risk_exposure: float = 0.0
    closed_risks: int = 0
    closed_risk_exposure: float = 0.0
    risk_adjusted_estimate: float = 0.0

    # Duty and local content (percentages of cost before duty)
    include_duty_in_totals: bool = False
    total_duty: float = 0.0
    aii_pct: Optional[float] = None
    import_content_pct: Optional[float] = None
    unclassified_pct: Optional[float] = None
    aii_amount: float = 0.0
    import_content_amount: float = 0.0
    unclassified_amount: float = 0.0
    local_content_target_pct: Optional[float] = None
    local_content_shortfall: Optional[float] = None

    # Breakdowns
    by_cost_type: list[CostBreakdownItem] = []
    by_region: list[CostBreakdownItem] = []
    by_resource: list[CostBreakdownItem] = []
    by_supplier: list[SupplierBreakdownItem] = []

    # WBS-level summaries
    wbs_summaries: list[WBSCostSummary] = []


class ApprovalAction(BaseModel):
    """Schema for approval workflow actions."""

    action: str = Field(..., pattern="^(submit|approve|reject|reset|revise)$")
    comment: Optional[str] = None


class WBSApprovalResponse(BaseModel):
    """Schema for WBS approval status response."""

    # The ORM row calls it ``id``; accept either on input, always emit ``wbs_id``.
    wbs_id: int = Field(validation_alias=AliasChoices("wbs_id", "id"))
    approval_status: str
    approver: Optional[str] = None
    approver_date: Optional[datetime] = None
    estimate_revision: int = 0
    submitted_by: Optional[str] = None
    rejection_comment: Optional[str] = None
    self_approved: bool = False

    model_config = {"from_attributes": True}


class EstimateRevisionResponse(BaseModel):
    """A kept copy of an approved estimate."""

    id: int
    wbs_id: int
    revision: int
    approver: Optional[str] = None
    approved_at: Optional[datetime] = None
    self_approved: bool = False
    total_pert: float = 0.0
    assignments: list[dict] = []
    risks: list[dict] = []

    model_config = {"from_attributes": True}


class EstimateRevisionListResponse(BaseModel):
    items: list[EstimateRevisionResponse]
    total: int
