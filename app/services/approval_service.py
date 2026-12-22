"""Approval workflow service."""

from datetime import datetime
from typing import List, Optional

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.database.audit_log import AuditLog
from app.models.database.estimate_revision import EstimateRevision
from app.models.database.project import Project
from app.models.database.wbs import WBS
from app.repositories.assignment_repository import AssignmentRepository
from app.repositories.risk_repository import RiskRepository
from app.repositories.wbs_repository import WBSRepository
from app.services.audit_service import serialize_for_audit
from app.services.rollup_service import rollup
from app.services.snapshot_service import SnapshotService


class ApprovalService:
    """Service for managing WBS approval workflow.

    State machine:
    - draft -> submitted (via submit_for_approval)
    - submitted -> approved (via approve)
    - submitted -> rejected (via reject)
    - rejected -> draft (via reset_to_draft)
    - approved -> draft (via start_revision; the approved copy is kept)
    """

    # Valid state transitions
    VALID_TRANSITIONS = {
        "draft": ["submitted"],
        "submitted": ["approved", "rejected"],
        "rejected": ["draft"],
        "approved": ["draft"],  # only through start_revision
    }

    def __init__(self, db: Session):
        self.db = db
        self.wbs_repo = WBSRepository(db)
        self.assignment_repo = AssignmentRepository(db)

    def get_approval_status(self, wbs_id: int) -> WBS:
        """Get the current approval status of a WBS item."""
        wbs = self.wbs_repo.get(wbs_id)
        if not wbs:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="WBS item not found",
            )
        return wbs

    def submit_for_approval(self, wbs_id: int, user_id: int, username: str) -> WBS:
        """Submit a WBS item for approval.

        Transition: draft -> submitted

        Validates:
        - WBS exists
        - Current status is draft
        - WBS has at least one assignment
        """
        wbs = self._validate_transition(wbs_id, "submitted")

        # Validate has assignments
        assignment_count = self.assignment_repo.count_by_wbs(wbs_id)
        if assignment_count == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot submit for approval: WBS has no assignments",
            )

        # Update status
        wbs.approval_status = "submitted"
        wbs.submitted_by = username
        wbs.rejection_comment = None
        wbs.self_approved = False
        self.db.commit()
        self.db.refresh(wbs)

        # Log audit
        self._log_audit(
            user_id=user_id,
            username=username,
            action="SUBMIT",
            wbs=wbs,
            comment=None,
        )

        return wbs

    def approve(
        self, wbs_id: int, user_id: int, username: str, snapshot: bool = True
    ) -> WBS:
        """Approve a WBS item.

        Transition: submitted -> approved

        Sets approver, approver_date, and increments estimate_revision. Keeps a
        project snapshot unless ``snapshot`` is False (bulk approval takes one).
        """
        wbs = self._validate_transition(wbs_id, "approved")
        self_approved = wbs.submitted_by == username
        if self_approved and not settings.ALLOW_SELF_APPROVAL:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You submitted this estimate, so someone else must approve it",
            )

        # Update status and approval fields
        wbs.approval_status = "approved"
        wbs.approver = username
        wbs.approver_date = datetime.utcnow()
        wbs.estimate_revision = (wbs.estimate_revision or 0) + 1
        wbs.self_approved = self_approved
        self._keep_revision(wbs)
        if snapshot:
            SnapshotService(self.db).save(
                wbs.project_id,
                f"Approved {wbs.wbs_code or wbs.wbs_title} rev {wbs.estimate_revision}",
                "approval",
                username,
                commit=False,
            )
        self.db.commit()
        self.db.refresh(wbs)

        # Log audit
        self._log_audit(
            user_id=user_id,
            username=username,
            action="APPROVE",
            wbs=wbs,
            comment=None,
        )

        return wbs

    def reject(
        self,
        wbs_id: int,
        user_id: int,
        username: str,
        comment: Optional[str] = None,
    ) -> WBS:
        """Reject a WBS item.

        Transition: submitted -> rejected
        """
        wbs = self._validate_transition(wbs_id, "rejected")
        if not (comment or "").strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Say why the estimate is rejected",
            )

        # Update status
        wbs.approval_status = "rejected"
        wbs.rejection_comment = comment.strip()
        self.db.commit()
        self.db.refresh(wbs)

        # Log audit with comment
        self._log_audit(
            user_id=user_id,
            username=username,
            action="REJECT",
            wbs=wbs,
            comment=comment,
        )

        return wbs

    def reset_to_draft(self, wbs_id: int, user_id: int, username: str) -> WBS:
        """Reset a rejected WBS item to draft for re-editing.

        Transition: rejected -> draft
        """
        wbs = self._validate_transition(wbs_id, "draft")
        if wbs.approval_status == "approved":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An approved estimate is changed by starting a new revision",
            )

        # Update status
        wbs.approval_status = "draft"
        self.db.commit()
        self.db.refresh(wbs)

        # Log audit
        self._log_audit(
            user_id=user_id,
            username=username,
            action="RESET",
            wbs=wbs,
            comment=None,
        )

        return wbs

    def start_revision(self, wbs_id: int, user_id: int, username: str) -> WBS:
        """Reopen an approved WBS item for editing.

        Transition: approved -> draft. The approved figures stay in
        ``tblEstimateRevisions``; the next approval becomes the next revision.
        """
        wbs = self.get_approval_status(wbs_id)
        if wbs.approval_status != "approved":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only an approved estimate can be revised",
            )
        # Items approved before revisions were kept have no copy yet.
        self._keep_revision(wbs)
        wbs.approval_status = "draft"
        wbs.submitted_by = None
        wbs.self_approved = False
        self.db.commit()
        self.db.refresh(wbs)
        self._log_audit(
            user_id=user_id,
            username=username,
            action="REVISE",
            wbs=wbs,
            comment=None,
        )
        return wbs

    def list_revisions(self, wbs_id: int) -> List[EstimateRevision]:
        """Approved revisions, newest first."""
        stmt = (
            select(EstimateRevision)
            .where(EstimateRevision.wbs_id == wbs_id)
            .order_by(EstimateRevision.revision.desc())
        )
        return list(self.db.scalars(stmt).all())

    def _keep_revision(self, wbs: WBS) -> None:
        """Copy the item's current figures, once per revision. Does not commit."""
        revision = wbs.estimate_revision or 1
        kept = select(EstimateRevision.id).where(
            EstimateRevision.wbs_id == wbs.id, EstimateRevision.revision == revision
        )
        if self.db.scalars(kept).first() is not None:
            return
        assignments = self.assignment_repo.get_by_wbs(wbs.id)
        project = self.db.get(Project, wbs.project_id)
        include_duty = bool(project and project.include_duty_in_totals)
        self.db.add(
            EstimateRevision(
                wbs_id=wbs.id,
                revision=revision,
                approver=wbs.approver,
                approved_at=wbs.approver_date,
                self_approved=bool(wbs.self_approved),
                total_pert=round(rollup(assignments, include_duty).pert, 2),
                assignments=[serialize_for_audit(a) for a in assignments],
                risks=[
                    serialize_for_audit(r)
                    for r in RiskRepository(self.db).get_by_wbs(wbs.id)
                ],
            )
        )

    def _validate_transition(self, wbs_id: int, target_status: str) -> WBS:
        """Validate that a state transition is allowed.

        Raises:
            HTTPException 404 if WBS not found
            HTTPException 409 if transition not allowed
        """
        wbs = self.wbs_repo.get(wbs_id)
        if not wbs:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="WBS item not found",
            )

        current_status = wbs.approval_status or "draft"
        allowed = self.VALID_TRANSITIONS.get(current_status, [])

        if target_status not in allowed:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Cannot transition from '{current_status}'"
                    f" to '{target_status}'"
                ),
            )

        return wbs

    def _log_audit(
        self,
        user_id: int,
        username: str,
        action: str,
        wbs: WBS,
        comment: Optional[str],
    ) -> None:
        """Log an approval action to the audit log."""
        details = {
            "wbs_code": wbs.wbs_code,
            "wbs_title": wbs.wbs_title,
            "approval_status": wbs.approval_status,
            "estimate_revision": wbs.estimate_revision,
        }
        if comment:
            details["comment"] = comment

        audit = AuditLog(
            user_id=user_id,
            action=action,
            entity_type="WBS",
            entity_id=wbs.id,
            new_values=details,
        )
        self.db.add(audit)
        self.db.commit()
