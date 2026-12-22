"""Copies of a whole project's estimate at a point in time."""

from datetime import datetime

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Integer, Numeric, String

from app.core.database import Base


class EstimateSnapshot(Base):
    """Read-only copy of a project's estimate, used to show what changed.

    ``data`` holds the project figures and one entry per WBS item; see
    ``SnapshotService.capture``.
    """

    __tablename__ = "tblEstimateSnapshots"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(
        Integer, ForeignKey("tblProjects.id"), nullable=False, index=True
    )
    name = Column(String(255), nullable=False)
    reason = Column(String(20), nullable=False)  # manual, approval, import
    created_by = Column(String(255), nullable=True)
    total_pert = Column(Numeric(18, 2), default=0, nullable=False)
    data = Column(JSON, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
