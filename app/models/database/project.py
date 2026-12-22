"""Project database model."""

import enum
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime
from sqlalchemy import Enum as SQLEnum
from sqlalchemy import ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import relationship

from app.core.database import Base


def _enum_values(enum_cls):
    return [member.value for member in enum_cls]


class ProjectStatus(str, enum.Enum):
    """Project lifecycle status."""

    DRAFT = "draft"
    IMPORTING = "importing"
    IMPORTED = "imported"
    IMPORT_FAILED = "import_failed"
    ACTIVE = "active"
    ARCHIVED = "archived"


class ProjectSourceFormat(str, enum.Enum):
    """Source file format."""

    MPP = "mpp"
    MPX = "mpx"
    XML = "xml"
    MANUAL = "manual"


class Project(Base):
    """Project model - maps to legacy tblProjects."""

    __tablename__ = "tblProjects"

    id = Column(Integer, primary_key=True, index=True)
    project_name = Column(String(255), nullable=False, index=True)
    project_manager = Column(String(255), nullable=True)
    description = Column(Text, nullable=True)
    archived = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    # Source file tracking (Phase 3)
    source_file = Column(String(500), nullable=True)
    # Persist enum *values* ('mpp'), matching the PostgreSQL types created by
    # the migrations (see user.py for the full explanation).
    source_format = Column(
        SQLEnum(ProjectSourceFormat, values_callable=_enum_values), nullable=True
    )
    s3_key = Column(String(1000), nullable=True)
    status = Column(
        SQLEnum(ProjectStatus, values_callable=_enum_values),
        default=ProjectStatus.DRAFT,
        nullable=False,
    )

    # Project schedule dates (from MS Project)
    start_date = Column(DateTime, nullable=True)
    finish_date = Column(DateTime, nullable=True)
    baseline_start = Column(DateTime, nullable=True)
    baseline_finish = Column(DateTime, nullable=True)

    # Cached counts for quick display
    task_count = Column(Integer, default=0)
    resource_count = Column(Integer, default=0)

    # Duty is always recorded; this adds it to every item and project total.
    include_duty_in_totals = Column(Boolean, default=False, nullable=False)
    # Local content (AII) the bid must reach, as a percentage of cost.
    local_content_target_pct = Column(Numeric(5, 2), nullable=True)

    # Owner FK to users table
    owner_id = Column(Integer, ForeignKey("tblUsers.id"), nullable=True)

    # Relationships
    owner = relationship("User", foreign_keys=[owner_id])
    wbs_items = relationship(
        "WBS", back_populates="project", cascade="all, delete-orphan"
    )
    import_jobs = relationship(
        "ImportJob", back_populates="project", cascade="all, delete-orphan"
    )
    snapshots = relationship("EstimateSnapshot", cascade="all, delete-orphan")
    project_risks = relationship(
        "Risk", back_populates="project", cascade="all, delete-orphan"
    )

    def __repr__(self):
        return f"<Project(id={self.id}, name='{self.project_name}')>"
