"""Approved revisions of a WBS item's estimate."""

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)

from app.core.database import Base


class EstimateRevision(Base):
    """A read-only copy of a WBS item's estimate, taken when it is approved.

    Starting a new revision reopens the live estimate for editing; this copy
    keeps what was approved.
    """

    __tablename__ = "tblEstimateRevisions"
    __table_args__ = (
        UniqueConstraint("wbs_id", "revision", name="uq_estimate_revision"),
    )

    id = Column(Integer, primary_key=True, index=True)
    wbs_id = Column(Integer, ForeignKey("tblWBS.id"), nullable=False, index=True)
    revision = Column(Integer, nullable=False)
    approver = Column(String(255), nullable=True)
    approved_at = Column(DateTime, nullable=True)
    self_approved = Column(Boolean, default=False, nullable=False)
    total_pert = Column(Numeric(18, 2), default=0, nullable=False)
    assignments = Column(JSON, nullable=False)
    risks = Column(JSON, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
