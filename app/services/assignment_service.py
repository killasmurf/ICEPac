"""Resource Assignment service."""

from typing import Dict, List, Optional

from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.database.assignment import ResourceAssignment
from app.models.database.config_tables import (
    BusinessArea,
    CostType,
    EstimatingTechnique,
    Region,
)
from app.models.database.resource import Resource, Supplier
from app.models.database.wbs import WBS
from app.models.schemas.assignment import AssignmentCreate, AssignmentUpdate
from app.repositories.assignment_repository import AssignmentRepository
from app.repositories.wbs_repository import WBSRepository


class AssignmentService:
    """Service for managing resource assignments."""

    def __init__(self, db: Session):
        self.db = db
        self.repository = AssignmentRepository(db)
        self.wbs_repo = WBSRepository(db)

    def get(self, assignment_id: int) -> Optional[ResourceAssignment]:
        """Get an assignment by ID."""
        return self.repository.get(assignment_id)

    def get_or_404(self, assignment_id: int) -> ResourceAssignment:
        """Get an assignment by ID or raise 404."""
        assignment = self.repository.get(assignment_id)
        if not assignment:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Assignment not found",
            )
        return assignment

    def get_by_wbs(self, wbs_id: int) -> List[ResourceAssignment]:
        """Get all assignments for a WBS item."""
        return self.repository.get_by_wbs(wbs_id)

    def count_by_wbs(self, wbs_id: int) -> int:
        """Count assignments for a WBS item."""
        return self.repository.count_by_wbs(wbs_id)

    def create(self, wbs_id: int, data: AssignmentCreate) -> ResourceAssignment:
        """Create a new assignment for a WBS item.

        Validates:
        - WBS item exists
        - WBS item is editable (not submitted/approved)
        - Resource code exists in resources table
        """
        # Validate WBS exists and is editable
        self._validate_wbs_editable(wbs_id)

        # Validate resource exists
        self._validate_resource_code(data.resource_code)

        self._validate_content(data.aii_pct, data.import_content_pct)

        # Create assignment
        assignment_data = data.model_dump()
        assignment_data["wbs_id"] = wbs_id
        return self.repository.create(assignment_data)

    def update(self, assignment_id: int, data: AssignmentUpdate) -> ResourceAssignment:
        """Update an assignment.

        Validates:
        - Assignment exists
        - WBS item is editable (not submitted/approved)
        - If resource_code changing, new code exists
        """
        assignment = self.get_or_404(assignment_id)

        # Validate WBS is editable
        self._validate_wbs_editable(assignment.wbs_id)

        # Validate resource if being changed
        update_data = data.model_dump(exclude_unset=True)
        if "resource_code" in update_data and update_data["resource_code"]:
            self._validate_resource_code(update_data["resource_code"])

        self._validate_content(
            update_data.get("aii_pct", assignment.aii_pct),
            update_data.get("import_content_pct", assignment.import_content_pct),
        )

        return self.repository.update(assignment, update_data)

    def delete(self, assignment_id: int) -> bool:
        """Delete an assignment.

        Validates WBS is editable before allowing delete.
        """
        assignment = self.get_or_404(assignment_id)

        # Validate WBS is editable
        self._validate_wbs_editable(assignment.wbs_id)

        return self.repository.delete(assignment_id)

    def create_many(
        self, wbs_id: int, rows: List[dict]
    ) -> tuple[List[ResourceAssignment], List[dict]]:
        """Create every row, or none. Returns (created, errors by row number)."""
        self._validate_wbs_editable(wbs_id)
        known = {
            "resource_code": self._codes(Resource.resource_code),
            "supplier_code": self._codes(Supplier.supplier_code),
            "cost_type_code": self._codes(CostType.code),
            "region_code": self._codes(Region.code),
            "bus_area_code": self._codes(BusinessArea.code),
            "estimating_technique_code": self._codes(EstimatingTechnique.code),
        }
        valid, errors = [], []
        for number, row in enumerate(rows, 1):
            problems = {}
            try:
                data = AssignmentCreate.model_validate(row)
            except ValidationError as exc:
                for e in exc.errors():
                    problems[str(e["loc"][0]) if e["loc"] else "row"] = e["msg"]
            else:
                problems = self._row_problems(data, known)
                valid.append(data)
            errors += [
                {"row": number, "field": f, "message": m} for f, m in problems.items()
            ]
        if errors:
            return [], errors
        created = [
            ResourceAssignment(wbs_id=wbs_id, **data.model_dump()) for data in valid
        ]
        self.db.add_all(created)
        self.db.commit()
        for item in created:
            self.db.refresh(item)
        return created, []

    def _codes(self, column) -> set:
        return set(self.db.scalars(select(column)))

    @staticmethod
    def _row_problems(data: AssignmentCreate, known: Dict[str, set]) -> Dict[str, str]:
        problems = {}
        for field, codes in known.items():
            code = getattr(data, field)
            if code and code not in codes:
                problems[field] = f"'{code}' is not a known code"
        if data.best_estimate > data.likely_estimate:
            problems["best_estimate"] = "Best must not be more than likely"
        if data.likely_estimate > data.worst_estimate:
            problems["worst_estimate"] = "Worst must not be less than likely"
        if (data.aii_pct or 0) + (data.import_content_pct or 0) > 100:
            problems["import_content_pct"] = (
                "Australian and import content cannot exceed 100%"
            )
        return problems

    def copy_from(self, wbs_id: int, source_wbs_id: int) -> List[ResourceAssignment]:
        """Copy every assignment of another item, in this project or another."""
        self._validate_wbs_editable(wbs_id)
        if source_wbs_id == wbs_id or not self.wbs_repo.get(source_wbs_id):
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "Choose another item to copy from"
            )
        fields = AssignmentCreate.model_fields
        created = [
            ResourceAssignment(wbs_id=wbs_id, **{f: getattr(a, f) for f in fields})
            for a in self.repository.get_by_wbs(source_wbs_id)
        ]
        if not created:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "That item has no assignments to copy"
            )
        self.db.add_all(created)
        self.db.commit()
        for item in created:
            self.db.refresh(item)
        return created

    @staticmethod
    def _validate_content(aii_pct, import_content_pct) -> None:
        """Australian and imported shares of one line cannot exceed 100%."""
        if (aii_pct or 0) + (import_content_pct or 0) > 100:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Australian and import content cannot exceed 100%",
            )

    def _validate_wbs_editable(self, wbs_id: int) -> WBS:
        """Validate that a WBS item exists and is editable.

        Raises:
            HTTPException 404 if WBS not found
            HTTPException 409 if WBS is submitted or approved
        """
        wbs = self.wbs_repo.get(wbs_id)
        if not wbs:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="WBS item not found",
            )

        if wbs.approval_status in ("submitted", "approved"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot modify assignment: WBS item is {wbs.approval_status}",
            )

        return wbs

    def _validate_resource_code(self, resource_code: str) -> None:
        """Validate that a resource code exists.

        Raises:
            HTTPException 400 if resource not found
        """
        stmt = select(Resource).where(Resource.resource_code == resource_code)
        resource = self.db.scalars(stmt).first()
        if not resource:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Resource '{resource_code}' not found",
            )
