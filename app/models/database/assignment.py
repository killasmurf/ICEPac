"""Resource Assignment database model."""

from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import relationship

from app.core.database import Base


class ResourceAssignment(Base):
    """Resource Assignment model - maps to legacy tblResourceAssignment."""

    __tablename__ = "tblResourceAssignment"

    id = Column(Integer, primary_key=True, index=True)
    wbs_id = Column(Integer, ForeignKey("tblWBS.id"), nullable=False, index=True)
    resource_code = Column(
        String(50), ForeignKey("tblResource.resource_code"), nullable=False
    )
    supplier_code = Column(
        String(50), ForeignKey("tblSupplier.supplier_code"), nullable=True
    )
    cost_type_code = Column(String(50), ForeignKey("tblCostType.code"), nullable=True)
    region_code = Column(String(50), ForeignKey("tblRegion.code"), nullable=True)
    bus_area_code = Column(String(50), ForeignKey("tblBus_Area.code"), nullable=True)
    estimating_technique_code = Column(
        String(50), ForeignKey("tblEstimatingTechnique.code"), nullable=True
    )

    # Three-point estimation
    best_estimate = Column(Numeric(18, 2), default=0)
    likely_estimate = Column(Numeric(18, 2), default=0)
    worst_estimate = Column(Numeric(18, 2), default=0)

    # How the likely cost was built up, when it came from quantity x rate
    quantity = Column(Numeric(18, 4), nullable=True)
    unit = Column(String(50), nullable=True)
    unit_rate = Column(Numeric(18, 4), nullable=True)

    # Local content and duty. NULL means "not entered", which is not the same as 0.
    duty_pct = Column(Numeric(5, 2), nullable=True)  # rate on the imported part
    import_content_pct = Column(Numeric(5, 2), nullable=True)
    aii_pct = Column(Numeric(5, 2), nullable=True)  # Australian Industry Involvement

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    # Relationships
    wbs_item = relationship("WBS", back_populates="assignments")

    @property
    def pert_estimate(self) -> float:
        """PERT estimate: (Best + 4*Likely + Worst) / 6"""
        return float(
            (self.best_estimate + 4 * self.likely_estimate + self.worst_estimate) / 6
        )

    @property
    def std_deviation(self) -> float:
        """Standard deviation: (Worst - Best) / 6"""
        return float((self.worst_estimate - self.best_estimate) / 6)

    @property
    def duty_amount(self) -> float:
        """Duty on the imported part: PERT x import content % x duty %."""
        rate = float(self.import_content_pct or 0) * float(self.duty_pct or 0)
        return self.pert_estimate * rate / 10000

    def __repr__(self):
        return (
            f"<ResourceAssignment(id={self.id}, "
            f"wbs={self.wbs_id}, resource='{self.resource_code}')>"
        )
