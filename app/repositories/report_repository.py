"""Report repository with complex aggregation queries for cost rollups."""

from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy import func, literal
from sqlalchemy.orm import Session

from app.models.database.assignment import ResourceAssignment
from app.models.database.audit_log import AuditLog
from app.models.database.config_tables import ProbabilityLevel, SeverityLevel
from app.models.database.project import Project
from app.models.database.report import ReportJob
from app.models.database.risk import Risk
from app.models.database.wbs import WBS
from app.models.schemas.report import ReportFilter
from app.services.rollup_service import (
    Rollup,
    cost_line,
    is_open_risk,
    local_content_fields,
    rollup,
    rollup_by,
)

# Audit entity types that belong to a project
PROJECT_AUDIT_ENTITIES = ["Project", "WBS", "ResourceAssignment", "Risk"]


class ReportRepository:
    """Complex aggregation queries for report generation.

    Monetary values are returned unrounded; ``ReportEngine`` sums totals from
    the unrounded values and rounds everything once for display.
    """

    def __init__(self, db: Session):
        self.db = db

    # ── Helper: Base assignment query with filters ────────────

    def _base_assignment_query(self, filters: ReportFilter):
        """Build filtered query joining assignments → WBS → project."""
        q = (
            self.db.query(ResourceAssignment)
            .join(WBS, ResourceAssignment.wbs_id == WBS.id)
            .filter(WBS.project_id == filters.project_id)
        )
        if filters.wbs_ids:
            q = q.filter(WBS.id.in_(filters.wbs_ids))
        if filters.cost_type_codes:
            q = q.filter(ResourceAssignment.cost_type_code.in_(filters.cost_type_codes))
        if filters.region_codes:
            q = q.filter(ResourceAssignment.region_code.in_(filters.region_codes))
        if filters.resource_codes:
            q = q.filter(ResourceAssignment.resource_code.in_(filters.resource_codes))
        if filters.supplier_codes:
            q = q.filter(ResourceAssignment.supplier_code.in_(filters.supplier_codes))
        if filters.technique_codes:
            q = q.filter(
                ResourceAssignment.estimating_technique_code.in_(
                    filters.technique_codes
                )
            )
        if filters.approval_status:
            q = q.filter(WBS.approval_status == filters.approval_status)
        return q

    # ── Assignment lines, costed by the shared rollup service ─

    def _include_duty(self, filters: ReportFilter) -> bool:
        project = self.db.get(Project, filters.project_id)
        return bool(project and project.include_duty_in_totals)

    def _lines(self, filters: ReportFilter) -> List[Any]:
        """Filtered assignments with the WBS columns reports need."""
        a = ResourceAssignment
        return (
            self._base_assignment_query(filters)
            .with_entities(
                a.id,
                a.wbs_id,
                a.resource_code,
                a.supplier_code,
                a.cost_type_code,
                a.region_code,
                a.estimating_technique_code,
                a.best_estimate,
                a.likely_estimate,
                a.worst_estimate,
                a.duty_pct,
                a.import_content_pct,
                a.aii_pct,
                WBS.wbs_code,
                WBS.wbs_title,
                WBS.approval_status,
                WBS.assumptions,
                WBS.requirements,
                WBS.basis_sources,
                a.quantity,
                a.unit,
                a.unit_rate,
            )
            .order_by(WBS.wbs_code, WBS.id, a.resource_code, a.id)
            .all()
        )

    @staticmethod
    def _cost_columns(total: Rollup) -> Dict[str, Any]:
        return {
            "best_total": total.best,
            "likely_total": total.likely,
            "worst_total": total.worst,
            "pert_total": total.pert,
            "std_dev": total.std_dev,
            "confidence_80_low": total.low,
            "confidence_80_high": total.high,
            "assignment_count": total.count,
        }

    @staticmethod
    def _wbs_label(line: Any) -> str:
        if line.wbs_code:
            return f"{line.wbs_code} - {line.wbs_title}"
        return line.wbs_title

    # ── Cost Rollup: Generic group-by ─────────────────────────

    def cost_rollup_by(
        self, filters: ReportFilter, key: Callable[[Any], Optional[str]]
    ) -> List[Dict[str, Any]]:
        """Cost rollup grouped by a code, biggest likely cost first."""
        groups = rollup_by(
            self._lines(filters),
            lambda line: key(line) or "Unassigned",
            self._include_duty(filters),
        )
        return [
            {"group_key": code, "group_label": code, **self._cost_columns(total)}
            for code, total in sorted(
                groups.items(), key=lambda kv: kv[1].likely, reverse=True
            )
        ]

    # ── Specific Cost Reports ─────────────────────────────────

    def cost_by_wbs(self, filters: ReportFilter) -> List[Dict[str, Any]]:
        lines = self._lines(filters)
        first = {}
        for line in lines:
            first.setdefault(line.wbs_id, line)
        groups = rollup_by(lines, lambda line: line.wbs_id, self._include_duty(filters))
        return [
            {
                "group_key": str(wbs_id),
                "group_label": self._wbs_label(first[wbs_id]),
                "wbs_code": first[wbs_id].wbs_code,
                "approval_status": first[wbs_id].approval_status,
                "requirements": first[wbs_id].requirements or "",
                "assumptions": first[wbs_id].assumptions or "",
                "basis_sources": first[wbs_id].basis_sources or "",
                **self._cost_columns(total),
            }
            for wbs_id, total in groups.items()
        ]

    def cost_by_resource(self, filters: ReportFilter) -> List[Dict[str, Any]]:
        return self.cost_rollup_by(filters, lambda a: a.resource_code)

    def cost_by_supplier(self, filters: ReportFilter) -> List[Dict[str, Any]]:
        return self.cost_rollup_by(filters, lambda a: a.supplier_code)

    def cost_by_eoc(self, filters: ReportFilter) -> List[Dict[str, Any]]:
        return self.cost_rollup_by(filters, lambda a: a.cost_type_code)

    def cost_by_technique(self, filters: ReportFilter) -> List[Dict[str, Any]]:
        return self.cost_rollup_by(filters, lambda a: a.estimating_technique_code)

    def cost_by_region(self, filters: ReportFilter) -> List[Dict[str, Any]]:
        return self.cost_rollup_by(filters, lambda a: a.region_code)

    # ── BOE Reports ───────────────────────────────────────────

    def boe_detailed(self, filters: ReportFilter) -> List[Dict[str, Any]]:
        include_duty = self._include_duty(filters)
        results = []
        for r in self._lines(filters):
            cost = cost_line(r, include_duty)
            results.append(
                {
                    "wbs_code": r.wbs_code or "",
                    "wbs_title": r.wbs_title or "",
                    "cost_type": r.cost_type_code or "",
                    "technique": r.estimating_technique_code or "",
                    "resource_code": r.resource_code or "",
                    "quantity": float(r.quantity) if r.quantity is not None else None,
                    "unit": r.unit or "",
                    "unit_rate": (
                        float(r.unit_rate) if r.unit_rate is not None else None
                    ),
                    "best_estimate": cost.best,
                    "likely_estimate": cost.likely,
                    "worst_estimate": cost.worst,
                    "pert_estimate": cost.pert,
                    "assumptions": r.assumptions or "",
                    "basis_sources": r.basis_sources or "",
                    "approval_status": r.approval_status or "draft",
                }
            )
        return results

    def boe_summary(self, filters: ReportFilter) -> List[Dict[str, Any]]:
        return self.cost_by_wbs(filters)

    # ── Risk Reports ──────────────────────────────────────────

    def risk_assessment(self, filters: ReportFilter) -> List[Dict[str, Any]]:
        """Risk register for a project: WBS-level risks, then project-level."""
        columns = (
            Risk.title.label("risk_title"),
            Risk.risk_category_code,
            Risk.probability_code,
            Risk.severity_code,
            Risk.risk_cost,
            Risk.mitigation_plan,
            Risk.status,
        )
        q = (
            self.db.query(Risk)
            .join(WBS, Risk.wbs_id == WBS.id)
            .filter(WBS.project_id == filters.project_id)
        )
        if filters.wbs_ids:
            q = q.filter(WBS.id.in_(filters.wbs_ids))
        wbs_rows = (
            q.with_entities(WBS.wbs_code, WBS.wbs_title.label("wbs_title"), *columns)
            .order_by(WBS.wbs_code, Risk.id)
            .all()
        )

        # Project-level risks have no WBS item; a WBS filter excludes them.
        project_rows = []
        if not filters.wbs_ids:
            project_rows = (
                self.db.query(Risk)
                .filter(Risk.project_id == filters.project_id)
                .with_entities(
                    literal("").label("wbs_code"),
                    literal("(Project level)").label("wbs_title"),
                    *columns,
                )
                .order_by(Risk.id)
                .all()
            )

        results = []
        for r in [*wbs_rows, *project_rows]:
            prob_weight = self._get_weight(ProbabilityLevel, r.probability_code)
            sev_weight = self._get_weight(SeverityLevel, r.severity_code)
            exposure = float(r.risk_cost or 0) * prob_weight * sev_weight
            is_open = is_open_risk(r.status)
            results.append(
                {
                    "wbs_code": r.wbs_code or "",
                    "wbs_title": r.wbs_title or "",
                    "risk_title": r.risk_title or "",
                    "category": r.risk_category_code or "",
                    "probability": r.probability_code or "",
                    "severity": r.severity_code or "",
                    "exposure": exposure if is_open else 0.0,
                    "closed_exposure": 0.0 if is_open else exposure,
                    "mitigation": r.mitigation_plan or "",
                    "status": r.status or "open",
                }
            )
        return results

    def risk_summary(self, filters: ReportFilter) -> List[Dict[str, Any]]:
        """Open risks and exposure by category; closed exposure apart."""
        risks = self.risk_assessment(filters)
        by_cat: Dict[str, Dict] = {}
        for r in risks:
            cat = r["category"] or "Uncategorized"
            if cat not in by_cat:
                by_cat[cat] = {
                    "group_key": cat,
                    "group_label": cat,
                    "risk_count": 0,
                    "total_exposure": 0,
                    "closed_exposure": 0,
                }
            if is_open_risk(r["status"]):
                by_cat[cat]["risk_count"] += 1
            by_cat[cat]["total_exposure"] += r["exposure"]
            by_cat[cat]["closed_exposure"] += r["closed_exposure"]
        return sorted(by_cat.values(), key=lambda x: x["total_exposure"], reverse=True)

    # ── Local content ─────────────────────────────────────────

    def local_content(self, filters: ReportFilter) -> List[Dict[str, Any]]:
        """Australian and imported cost by supplier, WBS item and cost type."""
        lines = self._lines(filters)
        rows = []
        for breakdown, key in (
            ("Supplier", lambda a: a.supplier_code or "Unassigned"),
            ("WBS item", lambda a: (a.wbs_id, self._wbs_label(a))),
            ("Cost type", lambda a: a.cost_type_code or "Unassigned"),
        ):
            for label, total in rollup_by(lines, key).items():
                rows.append(
                    {
                        "breakdown": breakdown,
                        "group_label": (
                            label[1] if isinstance(label, tuple) else label
                        ),
                        **self._local_content_columns(total),
                    }
                )
        return rows

    def local_content_totals(self, filters: ReportFilter) -> Dict[str, Any]:
        """Project figures: the breakdowns repeat each line, so never sum them."""
        return self._local_content_columns(rollup(self._lines(filters)))

    @staticmethod
    def _local_content_columns(total: Rollup) -> Dict[str, Any]:
        fields = local_content_fields(total)
        columns = {"base_cost": total.base_pert}
        for name in (
            "aii_pct",
            "aii_amount",
            "import_content_pct",
            "import_content_amount",
            "unclassified_pct",
            "unclassified_amount",
            "total_duty",
        ):
            columns[name] = fields[name] or 0.0
        return columns

    # ── Audit Reports ─────────────────────────────────────────

    def audit_log_query(
        self,
        filters: ReportFilter,
        actions: Optional[List[str]] = None,
        entities: Optional[List[str]] = None,
        limit: int = 1000,
    ) -> List[Dict[str, Any]]:
        """Audit rows about this project's own records, newest first."""
        q = self.db.query(AuditLog).filter(
            AuditLog.entity_type.in_(entities or PROJECT_AUDIT_ENTITIES)
        )
        if filters.date_from:
            q = q.filter(
                AuditLog.created_at
                >= datetime.combine(filters.date_from, datetime.min.time())
            )
        if filters.date_to:
            q = q.filter(
                AuditLog.created_at
                <= datetime.combine(filters.date_to, datetime.max.time())
            )
        if actions:
            q = q.filter(AuditLog.action.in_(actions))

        belongs = self._project_audit_filter(filters.project_id)
        results = []
        for r in q.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()):
            if not belongs(r):
                continue
            results.append(
                {
                    "timestamp": r.created_at.isoformat() if r.created_at else "",
                    "user": r.user.username if r.user else "",
                    "action": r.action or "",
                    "entity_type": r.entity_type or "",
                    "entity_id": r.entity_id,
                    "details": str(r.new_values or r.old_values or ""),
                }
            )
            if len(results) >= limit:
                break
        return results

    def _project_audit_filter(self, project_id: int) -> Callable[[AuditLog], bool]:
        """Test whether an audit row is about the project.

        The log has no project column. Assignment and risk rows carry their
        parent's id in the logged values, which also works after a delete.
        """
        wbs_ids = {
            i for (i,) in self.db.query(WBS.id).filter(WBS.project_id == project_id)
        }

        def belongs(log: AuditLog) -> bool:
            if log.entity_type == "Project":
                return log.entity_id == project_id
            if log.entity_type == "WBS":
                return log.entity_id in wbs_ids
            values = log.new_values or log.old_values or {}
            if values.get("project_id") is not None:
                return int(values["project_id"]) == project_id
            wbs_id = values.get("wbs_id")
            return wbs_id is not None and int(wbs_id) in wbs_ids

        return belongs

    # ── Resource Utilization ──────────────────────────────────

    def resource_utilization(self, filters: ReportFilter) -> List[Dict[str, Any]]:
        lines = self._lines(filters)
        wbs_ids: Dict[str, set] = {}
        for line in lines:
            wbs_ids.setdefault(line.resource_code, set()).add(line.wbs_id)
        groups = rollup_by(
            lines, lambda line: line.resource_code, self._include_duty(filters)
        )
        return [
            {
                "group_key": code,
                "group_label": code,
                "assignment_count": total.count,
                "wbs_count": len(wbs_ids[code]),
                "total_likely": total.likely,
            }
            for code, total in sorted(
                groups.items(), key=lambda kv: kv[1].likely, reverse=True
            )
        ]

    # ── Project Summary ───────────────────────────────────────

    def project_summary(self, filters: ReportFilter) -> List[Dict[str, Any]]:
        project = (
            self.db.query(Project).filter(Project.id == filters.project_id).first()
        )
        if not project:
            return []

        wbs_count = (
            self.db.query(func.count(WBS.id))
            .filter(WBS.project_id == filters.project_id)
            .scalar()
            or 0
        )
        risk_count = sum(
            1 for r in self.risk_assessment(filters) if is_open_risk(r["status"])
        )
        total = rollup(self._lines(filters), self._include_duty(filters))
        content = local_content_fields(total, project.local_content_target_pct)

        return [
            {
                "group_key": "summary",
                "group_label": project.project_name,
                "project_manager": project.project_manager or "",
                "status": getattr(project.status, "value", project.status) or "",
                "wbs_count": wbs_count,
                "assignment_count": total.count,
                "risk_count": risk_count,
                "total_pert": total.pert,
                "combined_std_dev": total.std_dev,
                "confidence_80_low": total.low,
                "confidence_80_high": total.high,
                "aii_pct": content["aii_pct"] or 0.0,
                "import_content_pct": content["import_content_pct"] or 0.0,
                "total_duty": content["total_duty"],
            }
        ]

    # ── Report Job CRUD ───────────────────────────────────────

    def create_job(
        self, user_id: int, report_type: str, parameters: dict, output_format: str
    ) -> ReportJob:
        job = ReportJob(
            user_id=user_id,
            report_type=report_type,
            parameters=parameters,
            output_format=output_format,
            status="pending",
        )
        self.db.add(job)
        self.db.commit()
        self.db.refresh(job)
        return job

    def update_job(self, job_id: int, **kwargs) -> Optional[ReportJob]:
        job = self.db.query(ReportJob).filter(ReportJob.id == job_id).first()
        if not job:
            return None
        for k, v in kwargs.items():
            if hasattr(job, k):
                setattr(job, k, v)
        self.db.commit()
        self.db.refresh(job)
        return job

    def get_job(self, job_id: int) -> Optional[ReportJob]:
        return self.db.query(ReportJob).filter(ReportJob.id == job_id).first()

    def list_jobs(
        self, user_id: int, skip: int = 0, limit: int = 20
    ) -> List[ReportJob]:
        return (
            self.db.query(ReportJob)
            .filter(ReportJob.user_id == user_id)
            .order_by(ReportJob.created_at.desc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    def count_jobs(self, user_id: int) -> int:
        return (
            self.db.query(func.count(ReportJob.id))
            .filter(ReportJob.user_id == user_id)
            .scalar()
            or 0
        )

    # ── Helpers ───────────────────────────────────────────────

    def _get_weight(self, model, code: Optional[str]) -> float:
        if not code:
            return 0.0
        row = self.db.query(model).filter(model.code == code).first()
        return float(row.weight) if row else 0.0

    def get_project_name(self, project_id: int) -> str:
        p = self.db.query(Project).filter(Project.id == project_id).first()
        return p.project_name if p else f"Project {project_id}"
