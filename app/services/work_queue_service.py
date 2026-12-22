"""What is waiting for the signed-in user."""

from typing import Any, Dict, List

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.core.config import settings
from app.models.database.assignment import ResourceAssignment
from app.models.database.project import Project
from app.models.database.user import UserRole
from app.models.database.wbs import WBS
from app.services.rollup_service import cost_line

QUEUE_LIMIT = 100


class WorkQueueService:
    def __init__(self, db: Session):
        self.db = db

    def for_user(self, user) -> Dict[str, Any]:
        """Three separate lists; an item can only be in one of them."""
        if user.role == UserRole.VIEWER:
            return {k: self._empty() for k in ("to_approve", "returned", "no_estimate")}

        # Rejected, or already reopened after a rejection, and not resubmitted.
        returned = and_(
            or_(
                WBS.approval_status == "rejected",
                and_(
                    WBS.approval_status == "draft", WBS.rejection_comment.is_not(None)
                ),
            ),
            or_(WBS.submitted_by == user.username, WBS.submitted_by.is_(None)),
        )
        queues = {"to_approve": self._empty(), "returned": self._queue(returned)}
        if user.role in (UserRole.ADMIN, UserRole.MANAGER):
            waiting = [WBS.approval_status == "submitted"]
            if not settings.ALLOW_SELF_APPROVAL:
                waiting.append(func.coalesce(WBS.submitted_by, "") != user.username)
            queues["to_approve"] = self._queue(and_(*waiting))

        child = aliased(WBS)
        queues["no_estimate"] = self._queue(
            and_(
                WBS.approval_status == "draft",
                WBS.rejection_comment.is_(None),
                WBS.is_milestone.is_(False),
                ~select(child.id).where(child.parent_id == WBS.id).exists(),
                ~select(ResourceAssignment.id)
                .where(ResourceAssignment.wbs_id == WBS.id)
                .exists(),
            )
        )
        return queues

    @staticmethod
    def _empty() -> Dict[str, Any]:
        return {"items": [], "total": 0}

    def _queue(self, condition) -> Dict[str, Any]:
        base = (
            select(WBS, Project)
            .join(Project, WBS.project_id == Project.id)
            .where(Project.archived.is_(False), condition)
        )
        total = self.db.scalar(select(func.count()).select_from(base.subquery())) or 0
        rows = self.db.execute(
            base.order_by(Project.project_name, WBS.sort_order, WBS.id).limit(
                QUEUE_LIMIT
            )
        ).all()
        return {"items": self._describe(rows), "total": total}

    def _describe(self, rows) -> List[Dict[str, Any]]:
        duty = {w.id: bool(p.include_duty_in_totals) for w, p in rows}
        pert: Dict[int, float] = {}
        lines = select(ResourceAssignment).where(ResourceAssignment.wbs_id.in_(duty))
        for a in self.db.scalars(lines):
            cost = cost_line(a, duty[a.wbs_id]).pert
            pert[a.wbs_id] = pert.get(a.wbs_id, 0.0) + cost
        return [
            {
                "wbs_id": w.id,
                "project_id": p.id,
                "project_name": p.project_name,
                "wbs_code": w.wbs_code,
                "wbs_title": w.wbs_title,
                "approval_status": w.approval_status,
                "submitted_by": w.submitted_by,
                "rejection_comment": w.rejection_comment,
                "total_pert": round(pert.get(w.id, 0.0), 2),
                "updated_at": w.updated_at,
            }
            for w, p in rows
        ]
