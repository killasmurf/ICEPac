"""Estimation service - core cost estimation engine."""

from typing import List

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.database.config_tables import CostType, Region
from app.models.database.resource import Resource, Supplier
from app.models.schemas.estimation import (
    CostBreakdownItem,
    ProjectEstimationSummary,
    SupplierBreakdownItem,
    WBSCostSummary,
)
from app.repositories.assignment_repository import AssignmentRepository
from app.repositories.project_repository import ProjectRepository
from app.repositories.risk_repository import RiskRepository
from app.repositories.wbs_repository import WBSRepository
from app.services.risk_service import RiskService
from app.services.rollup_service import Rollup, local_content_fields, rollup, rollup_by


class EstimationService:
    """Service for computing project cost estimates."""

    def __init__(self, db: Session):
        self.db = db
        self.assignment_repo = AssignmentRepository(db)
        self.risk_repo = RiskRepository(db)
        self.wbs_repo = WBSRepository(db)
        self.project_repo = ProjectRepository(db)
        self.risk_service = RiskService(db)

    def get_wbs_cost_summary(self, wbs_id: int) -> WBSCostSummary:
        """Compute cost summary for a single WBS item.

        Includes:
        - Sum of PERT estimates from assignments
        - Combined standard deviation
        - 80% confidence interval
        - Sum of risk exposures
        - Risk-adjusted estimate
        """
        wbs = self.wbs_repo.get(wbs_id)
        if not wbs:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="WBS item not found",
            )

        project = self.project_repo.get(wbs.project_id)
        include_duty = bool(project and project.include_duty_in_totals)
        total = rollup(self.assignment_repo.get_by_wbs(wbs_id), include_duty)
        risks = self.risk_repo.get_by_wbs(wbs_id)
        return self._wbs_summary(wbs, total, risks, include_duty)

    def _wbs_summary(
        self, wbs, total: Rollup, risks: list, include_duty: bool
    ) -> WBSCostSummary:
        exposure = self.risk_service.exposure_totals(risks)
        return WBSCostSummary(
            wbs_id=wbs.id,
            wbs_code=wbs.wbs_code,
            wbs_title=wbs.wbs_title,
            assignment_count=total.count,
            total_pert_estimate=total.pert,
            total_std_deviation=total.std_dev,
            confidence_80_low=total.low,
            confidence_80_high=total.high,
            total_duty=total.duty,
            include_duty_in_totals=include_duty,
            risk_count=exposure.open_count,
            total_risk_exposure=exposure.open_exposure,
            closed_risk_exposure=exposure.closed_exposure,
            risk_adjusted_estimate=total.pert + exposure.open_exposure,
            approval_status=wbs.approval_status,
        )

    def get_project_estimation(self, project_id: int) -> ProjectEstimationSummary:
        """Compute full project cost estimation with breakdowns.

        Includes:
        - Total PERT estimate across all WBS items
        - Combined standard deviation
        - 80% confidence interval
        - Total risk exposure
        - Risk-adjusted estimate
        - Breakdowns by cost type, region, resource, supplier
        """
        project = self.project_repo.get(project_id)
        if not project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Project not found",
            )

        # Get all WBS items
        wbs_items = self.wbs_repo.get_by_project(project_id, skip=0, limit=10000)

        # Get all assignments and risks
        assignments = self.assignment_repo.get_by_project(project_id)
        # Risks live at two scopes (XOR per row, so the union has no overlap):
        # WBS-level risks (via their WBS) and project-level risks (direct).
        wbs_scoped_risks = self.risk_repo.get_all_wbs_scoped_by_project(project_id)
        project_risks = self.risk_repo.get_by_project(project_id)
        risks = list(wbs_scoped_risks) + list(project_risks)

        include_duty = bool(project.include_duty_in_totals)
        total = rollup(assignments, include_duty)
        exposure = self.risk_service.exposure_totals(risks)

        by_wbs = rollup_by(assignments, lambda a: a.wbs_id, include_duty)
        risks_by_wbs: dict = {}
        for risk in wbs_scoped_risks:
            risks_by_wbs.setdefault(risk.wbs_id, []).append(risk)
        wbs_summaries = [
            self._wbs_summary(
                wbs,
                by_wbs.get(wbs.id, Rollup()),
                risks_by_wbs.get(wbs.id, []),
                include_duty,
            )
            for wbs in wbs_items
        ]

        self._add_rollups(wbs_items, wbs_summaries)

        return ProjectEstimationSummary(
            project_id=project.id,
            project_name=project.project_name,
            total_wbs_items=len(wbs_items),
            total_assignments=len(assignments),
            total_pert_estimate=total.pert,
            total_std_deviation=total.std_dev,
            confidence_80_low=total.low,
            confidence_80_high=total.high,
            total_risks=exposure.open_count,
            total_risk_exposure=exposure.open_exposure,
            closed_risks=exposure.closed_count,
            closed_risk_exposure=exposure.closed_exposure,
            risk_adjusted_estimate=total.pert + exposure.open_exposure,
            include_duty_in_totals=include_duty,
            **local_content_fields(total, project.local_content_target_pct),
            by_cost_type=self._breakdown(
                assignments, "cost_type_code", CostType, include_duty
            ),
            by_region=self._breakdown(assignments, "region_code", Region, include_duty),
            by_resource=self._breakdown(
                assignments,
                "resource_code",
                Resource,
                include_duty,
                code_column=Resource.resource_code,
            ),
            by_supplier=self._supplier_breakdown(assignments, include_duty),
            wbs_summaries=wbs_summaries,
        )

    @staticmethod
    def _add_rollups(wbs_items: list, summaries: List[WBSCostSummary]) -> None:
        """Add each item's cost and exposure to every item above it."""
        parent_of = {w.id: w.parent_id for w in wbs_items}
        by_id = {s.wbs_id: s for s in summaries}
        for summary in summaries:
            seen = set()
            node = summary.wbs_id
            while node in by_id and node not in seen:
                seen.add(node)
                by_id[node].rollup_pert_estimate += summary.total_pert_estimate
                by_id[node].rollup_risk_exposure += summary.total_risk_exposure
                node = parent_of[node]

    def _grouped(self, assignments: list, field: str, include_duty: bool) -> list:
        """(code, rollup) pairs, biggest first; a blank code is UNASSIGNED."""
        groups = rollup_by(
            assignments, lambda a: getattr(a, field) or "UNASSIGNED", include_duty
        )
        return sorted(groups.items(), key=lambda kv: kv[1].pert, reverse=True)

    def _breakdown(
        self,
        assignments: list,
        field: str,
        model,
        include_duty: bool = False,
        code_column=None,
    ) -> List[CostBreakdownItem]:
        """PERT per code, with descriptions looked up from ``model``."""
        column = code_column if code_column is not None else model.code
        result = []
        for code, group in self._grouped(assignments, field, include_duty):
            description = "Unassigned"
            if code != "UNASSIGNED":
                item = self.db.scalars(select(model).where(column == code)).first()
                description = item.description if item else code
            result.append(
                CostBreakdownItem(
                    code=code,
                    description=description,
                    total_pert=group.pert,
                    assignment_count=group.count,
                )
            )
        return result

    def _supplier_breakdown(
        self, assignments: list, include_duty: bool = False
    ) -> List[SupplierBreakdownItem]:
        result = []
        for code, group in self._grouped(assignments, "supplier_code", include_duty):
            name = "Unassigned"
            if code != "UNASSIGNED":
                stmt = select(Supplier).where(Supplier.supplier_code == code)
                supplier = self.db.scalars(stmt).first()
                name = supplier.name if supplier else code
            result.append(
                SupplierBreakdownItem(
                    code=code,
                    name=name,
                    total_pert=group.pert,
                    assignment_count=group.count,
                )
            )
        return result
