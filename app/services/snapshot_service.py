"""Estimate snapshots: save a project's estimate and compare two of them."""

from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.database.estimate_snapshot import EstimateSnapshot
from app.models.database.project import Project
from app.repositories.assignment_repository import AssignmentRepository
from app.repositories.risk_repository import RiskRepository
from app.repositories.wbs_repository import WBSRepository
from app.services.audit_service import serialize_for_audit
from app.services.risk_service import RiskService
from app.services.rollup_service import Rollup, rollup, rollup_by

CURRENT = "current"


class SnapshotService:
    def __init__(self, db: Session):
        self.db = db

    def _project(self, project_id: int) -> Project:
        project = self.db.get(Project, project_id)
        if not project:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
        return project

    def capture(self, project: Project) -> Dict[str, Any]:
        """The project's estimate now, as plain JSON values."""
        duty = bool(project.include_duty_in_totals)
        assignments = AssignmentRepository(self.db).get_by_project(project.id)
        risk_repo, risk_service = RiskRepository(self.db), RiskService(self.db)
        wbs_risks = risk_repo.get_all_wbs_scoped_by_project(project.id)
        project_risks = risk_repo.get_by_project(project.id)

        totals = rollup_by(assignments, lambda a: a.wbs_id, duty)
        lines: Dict[int, list] = {}
        for a in assignments:
            lines.setdefault(a.wbs_id, []).append(serialize_for_audit(a))
        risks: Dict[int, list] = {}
        for r in wbs_risks:
            risks.setdefault(r.wbs_id, []).append(r)

        items = []
        for w in WBSRepository(self.db).get_by_project(project.id, limit=10000):
            total = totals.get(w.id, Rollup())
            own_risks = risks.get(w.id, [])
            items.append(
                {
                    "wbs_id": w.id,
                    "parent_id": w.parent_id,
                    "wbs_code": w.wbs_code,
                    "wbs_title": w.wbs_title,
                    "approval_status": w.approval_status,
                    "estimate_revision": w.estimate_revision or 0,
                    "requirements": w.requirements,
                    "assumptions": w.assumptions,
                    "basis_sources": w.basis_sources,
                    "pert": round(total.pert, 2),
                    "std_dev": round(total.std_dev, 2),
                    "exposure": round(
                        risk_service.exposure_totals(own_risks).open_exposure, 2
                    ),
                    "assignments": lines.get(w.id, []),
                    "risks": [serialize_for_audit(r) for r in own_risks],
                }
            )
        total = rollup(assignments, duty)
        exposure = risk_service.exposure_totals([*wbs_risks, *project_risks])
        return {
            "include_duty_in_totals": duty,
            "total_pert": round(total.pert, 2),
            "std_dev": round(total.std_dev, 2),
            "confidence_80_low": round(total.low, 2),
            "confidence_80_high": round(total.high, 2),
            "risk_exposure": round(exposure.open_exposure, 2),
            "items": items,
            "project_risks": [serialize_for_audit(r) for r in project_risks],
        }

    def save(
        self,
        project_id: int,
        name: str,
        reason: str = "manual",
        username: Optional[str] = None,
        commit: bool = True,
    ) -> EstimateSnapshot:
        project = self._project(project_id)
        self.db.flush()
        data = self.capture(project)
        snapshot = EstimateSnapshot(
            project_id=project_id,
            name=name[:255],
            reason=reason,
            created_by=username,
            total_pert=data["total_pert"],
            data=data,
        )
        self.db.add(snapshot)
        if commit:
            self.db.commit()
            self.db.refresh(snapshot)
        return snapshot

    def list(self, project_id: int) -> List[Any]:
        """Newest first, without the copied estimate itself."""
        self._project(project_id)
        s = EstimateSnapshot
        stmt = (
            select(s.id, s.name, s.reason, s.created_by, s.total_pert, s.created_at)
            .where(s.project_id == project_id)
            .order_by(s.created_at.desc(), s.id.desc())
        )
        return list(self.db.execute(stmt).all())

    def _load(self, project: Project, ref: str) -> Dict[str, Any]:
        if ref == CURRENT:
            return {"name": "Current estimate", **self.capture(project)}
        snapshot = None
        if ref.isdigit():
            snapshot = self.db.get(EstimateSnapshot, int(ref))
        if not snapshot or snapshot.project_id != project.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Snapshot not found")
        return {"name": snapshot.name, **snapshot.data}

    def compare(self, project_id: int, before: str, after: str) -> Dict[str, Any]:
        """What moved the total between two snapshots (or the current estimate).

        The item changes always add up to the change in the project total.
        """
        project = self._project(project_id)
        old, new = self._load(project, before), self._load(project, after)
        old_items = {i["wbs_id"]: i for i in old["items"]}
        new_items = {i["wbs_id"]: i for i in new["items"]}
        rows = []
        for wbs_id in [*new_items, *(i for i in old_items if i not in new_items)]:
            a, b = old_items.get(wbs_id), new_items.get(wbs_id)
            shown = b or a
            before_pert = a["pert"] if a else 0.0
            after_pert = b["pert"] if b else 0.0
            kind = "added" if a is None else "removed" if b is None else "changed"
            if kind == "changed" and not self._differs(a, b):
                continue
            if kind != "changed" and before_pert == after_pert == 0:
                continue
            rows.append(
                {
                    "wbs_id": wbs_id,
                    "wbs_code": shown["wbs_code"],
                    "wbs_title": shown["wbs_title"],
                    "kind": kind,
                    "before": before_pert,
                    "after": after_pert,
                    "change": round(after_pert - before_pert, 2),
                }
            )
        rows.sort(key=lambda r: -abs(r["change"]))
        keys = ("name", "total_pert", "confidence_80_low", "confidence_80_high")
        return {
            "before": {k: old[k] for k in (*keys, "risk_exposure")},
            "after": {k: new[k] for k in (*keys, "risk_exposure")},
            "change": round(new["total_pert"] - old["total_pert"], 2),
            "items": rows,
        }

    @staticmethod
    def _differs(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
        return any(a[k] != b[k] for k in ("pert", "std_dev", "exposure"))
