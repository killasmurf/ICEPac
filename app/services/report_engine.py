"""Report generation engine - orchestrates query, formatting, and export."""

from datetime import datetime
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.models.schemas.report import (
    REPORT_CATALOG,
    ReportRequest,
    ReportResult,
    ReportType,
)
from app.repositories.report_repository import ReportRepository
from app.services.rollup_service import combine_std_dev, confidence_80

# Column definitions per report type
REPORT_COLUMNS = {
    ReportType.COST_BY_WBS: [
        {"key": "group_label", "label": "WBS Item"},
        {"key": "best_total", "label": "Best ($)"},
        {"key": "likely_total", "label": "Likely ($)"},
        {"key": "worst_total", "label": "Worst ($)"},
        {"key": "pert_total", "label": "PERT ($)"},
        {"key": "std_dev", "label": "Std Dev"},
        {"key": "confidence_80_low", "label": "80% Low"},
        {"key": "confidence_80_high", "label": "80% High"},
        {"key": "assignment_count", "label": "Assignments"},
    ],
    ReportType.BOE_DETAILED: [
        {"key": "wbs_code", "label": "WBS Code"},
        {"key": "wbs_title", "label": "WBS Title"},
        {"key": "resource_code", "label": "Resource"},
        {"key": "cost_type", "label": "Cost Type"},
        {"key": "technique", "label": "Technique"},
        {"key": "quantity", "label": "Quantity"},
        {"key": "unit", "label": "Unit"},
        {"key": "unit_rate", "label": "Rate ($)"},
        {"key": "best_estimate", "label": "Best ($)"},
        {"key": "likely_estimate", "label": "Likely ($)"},
        {"key": "worst_estimate", "label": "Worst ($)"},
        {"key": "pert_estimate", "label": "PERT ($)"},
        {"key": "assumptions", "label": "Assumptions"},
        {"key": "basis_sources", "label": "Sources"},
        {"key": "approval_status", "label": "Status"},
    ],
    ReportType.RISK_ASSESSMENT: [
        {"key": "wbs_code", "label": "WBS Code"},
        {"key": "wbs_title", "label": "WBS Title"},
        {"key": "risk_title", "label": "Risk"},
        {"key": "category", "label": "Category"},
        {"key": "probability", "label": "Probability"},
        {"key": "severity", "label": "Severity"},
        {"key": "status", "label": "Status"},
        {"key": "exposure", "label": "Exposure ($)"},
        {"key": "closed_exposure", "label": "Closed Exposure ($)"},
        {"key": "mitigation", "label": "Mitigation"},
    ],
    ReportType.CHANGE_HISTORY: [
        {"key": "timestamp", "label": "Date/Time"},
        {"key": "user", "label": "User"},
        {"key": "action", "label": "Action"},
        {"key": "entity_type", "label": "Entity"},
        {"key": "entity_id", "label": "ID"},
        {"key": "details", "label": "Details"},
    ],
    ReportType.RESOURCE_UTILIZATION: [
        {"key": "group_label", "label": "Resource"},
        {"key": "assignment_count", "label": "Assignments"},
        {"key": "wbs_count", "label": "WBS Items"},
        {"key": "total_likely", "label": "Total Likely ($)"},
    ],
    ReportType.PROJECT_SUMMARY: [
        {"key": "group_label", "label": "Project"},
        {"key": "project_manager", "label": "Manager"},
        {"key": "wbs_count", "label": "WBS Items"},
        {"key": "assignment_count", "label": "Assignments"},
        {"key": "risk_count", "label": "Open Risks"},
        {"key": "total_pert", "label": "Total PERT ($)"},
        {"key": "confidence_80_low", "label": "80% Low ($)"},
        {"key": "confidence_80_high", "label": "80% High ($)"},
        {"key": "aii_pct", "label": "Australian (AII) %"},
        {"key": "import_content_pct", "label": "Import %"},
        {"key": "total_duty", "label": "Duty ($)"},
    ],
    ReportType.LOCAL_CONTENT: [
        {"key": "breakdown", "label": "Breakdown"},
        {"key": "group_label", "label": "Item"},
        {"key": "base_cost", "label": "Cost before Duty ($)"},
        {"key": "aii_pct", "label": "Australian (AII) %"},
        {"key": "aii_amount", "label": "Australian (AII) ($)"},
        {"key": "import_content_pct", "label": "Import %"},
        {"key": "import_content_amount", "label": "Import ($)"},
        {"key": "unclassified_pct", "label": "Not Stated %"},
        {"key": "unclassified_amount", "label": "Not Stated ($)"},
        {"key": "total_duty", "label": "Duty ($)"},
    ],
}

# Generic cost columns, with the first column labelled per report type
# (a resource-grouped report must not say "WBS Item").
_COST_COLUMNS = REPORT_COLUMNS[ReportType.COST_BY_WBS]
_COST_FIRST_COLUMN_LABEL = {
    ReportType.COST_BY_RESOURCE: "Resource",
    ReportType.COST_BY_SUPPLIER: "Supplier",
    ReportType.COST_BY_EOC: "Element of Cost",
    ReportType.COST_BY_TECHNIQUE: "Technique",
    ReportType.COST_BY_REGION: "Region",
    ReportType.BOE_SUMMARY: "WBS Item",
    ReportType.BOE_BY_WBS: "WBS Item",
}
for rt, first_label in _COST_FIRST_COLUMN_LABEL.items():
    REPORT_COLUMNS[rt] = [
        {**col, "label": first_label} if i == 0 else dict(col)
        for i, col in enumerate(_COST_COLUMNS)
    ]

REPORT_COLUMNS[ReportType.BOE_BY_WBS] = [
    {"key": "group_label", "label": "WBS Item"},
    {"key": "pert_total", "label": "PERT ($)"},
    {"key": "confidence_80_low", "label": "80% Low"},
    {"key": "confidence_80_high", "label": "80% High"},
    {"key": "std_dev", "label": "Std Dev"},
    {"key": "requirements", "label": "Requirements"},
    {"key": "assumptions", "label": "Assumptions"},
    {"key": "basis_sources", "label": "Sources"},
    {"key": "approval_status", "label": "Status"},
]

for rt in [ReportType.RISK_SUMMARY]:
    REPORT_COLUMNS[rt] = [
        {"key": "group_label", "label": "Category"},
        {"key": "risk_count", "label": "Open Risks"},
        {"key": "total_exposure", "label": "Total Exposure ($)"},
        {"key": "closed_exposure", "label": "Closed Exposure ($)"},
    ]

for rt in [ReportType.ESTIMATOR_ACTIVITY, ReportType.APPROVER_ACTIVITY]:
    REPORT_COLUMNS[rt] = REPORT_COLUMNS[ReportType.CHANGE_HISTORY]


# Columns that are summed into the totals row
NUMERIC_TOTAL_KEYS = {
    "best_total",
    "likely_total",
    "worst_total",
    "pert_total",
    "std_dev",
    "confidence_80_low",
    "confidence_80_high",
    "assignment_count",
    "total_exposure",
    "risk_count",
    "exposure",
    "closed_exposure",
    "total_likely",
    "wbs_count",
    "best_estimate",
    "likely_estimate",
    "worst_estimate",
    "pert_estimate",
}

# Report type → repository method mapping
REPORT_HANDLERS = {
    ReportType.COST_BY_WBS: "cost_by_wbs",
    ReportType.COST_BY_RESOURCE: "cost_by_resource",
    ReportType.COST_BY_SUPPLIER: "cost_by_supplier",
    ReportType.COST_BY_EOC: "cost_by_eoc",
    ReportType.COST_BY_TECHNIQUE: "cost_by_technique",
    ReportType.COST_BY_REGION: "cost_by_region",
    ReportType.BOE_SUMMARY: "boe_summary",
    ReportType.BOE_DETAILED: "boe_detailed",
    ReportType.BOE_BY_WBS: "cost_by_wbs",
    ReportType.RISK_ASSESSMENT: "risk_assessment",
    ReportType.RISK_SUMMARY: "risk_summary",
    ReportType.RESOURCE_UTILIZATION: "resource_utilization",
    ReportType.PROJECT_SUMMARY: "project_summary",
    ReportType.LOCAL_CONTENT: "local_content",
}

AUDIT_HANDLERS = {
    ReportType.ESTIMATOR_ACTIVITY: (
        ["CREATE", "UPDATE", "DELETE"],
        ["ResourceAssignment", "Risk"],
    ),
    ReportType.APPROVER_ACTIVITY: (
        ["SUBMIT", "APPROVE", "REJECT", "RESET", "REVISE"],
        ["WBS"],
    ),
    ReportType.CHANGE_HISTORY: (None, None),
}

# Friendly titles
REPORT_TITLES = {
    rt.value: next(
        (
            r["label"]
            for cat in REPORT_CATALOG.values()
            for r in cat["reports"]
            if r["type"] == rt.value
        ),
        rt.value.replace("_", " ").title(),
    )
    for rt in ReportType
}


class ReportEngine:
    """Orchestrates report generation."""

    def __init__(self, db: Session):
        self.repo = ReportRepository(db)

    def generate(self, request: ReportRequest) -> ReportResult:
        """Generate a report and return structured result."""
        rt = request.report_type
        filters = request.filters
        project_name = self.repo.get_project_name(filters.project_id)
        title = request.title or REPORT_TITLES.get(rt.value, rt.value)

        # Dispatch to appropriate handler
        if rt in AUDIT_HANDLERS:
            actions, entities = AUDIT_HANDLERS[rt]
            rows = self.repo.audit_log_query(filters, actions, entities)
        elif rt in REPORT_HANDLERS:
            handler = getattr(self.repo, REPORT_HANDLERS[rt])
            rows = handler(filters)
        else:
            rows = []

        columns = REPORT_COLUMNS.get(rt, [{"key": "group_label", "label": "Item"}])
        rows, totals = self._totals_and_rounding(rows, columns)
        if rt is ReportType.LOCAL_CONTENT:
            project_figures = self.repo.local_content_totals(filters)
            totals = {k: round(v, 2) for k, v in project_figures.items()}

        return ReportResult(
            report_type=rt.value,
            title=title,
            generated_at=datetime.utcnow(),
            project_name=project_name,
            filters_applied=filters.model_dump(exclude_none=True),
            columns=columns,
            rows=rows,
            totals=totals,
            row_count=len(rows),
            metadata={"report_catalog_category": self._get_category(rt)},
        )

    @staticmethod
    def _totals_and_rounding(rows: List[Dict[str, Any]], columns: List[Dict[str, str]]):
        """Sum totals from the unrounded rows, then round everything once.

        ``totals`` is always a dict (never None): every summable column of the
        report starts at 0, so an empty report still has the keys the UI and
        exporters read. Summing already-rounded rows drifts by a cent or two.
        """
        totals: Dict[str, Any] = {
            col["key"]: 0 for col in columns if col["key"] in NUMERIC_TOTAL_KEYS
        }
        raw = {key: sum(r.get(key) or 0 for r in rows) for key in totals}
        if "std_dev" in raw:
            # Independent groups: spreads combine by root sum of squares, so the
            # totals row shows the same range as the project page.
            raw["std_dev"] = combine_std_dev(r.get("std_dev") or 0 for r in rows)
            low, high = confidence_80(raw["pert_total"], raw["std_dev"])
            raw["confidence_80_low"], raw["confidence_80_high"] = low, high
        totals = {key: round(value, 2) for key, value in raw.items()}
        rounded = [
            {k: round(v, 2) if isinstance(v, float) else v for k, v in r.items()}
            for r in rows
        ]
        return rounded, totals

    def get_catalog(self) -> Dict[str, Any]:
        """Return the full report catalog."""
        return REPORT_CATALOG

    @staticmethod
    def _get_category(rt: ReportType) -> str:
        for cat_key, cat in REPORT_CATALOG.items():
            for r in cat["reports"]:
                if r["type"] == rt.value:
                    return cat_key
        return "other"
