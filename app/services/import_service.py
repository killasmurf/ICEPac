"""
Import service — orchestrates MS Project file import.

Handles file upload to S3, Celery task dispatch, file parsing,
WBS record creation, and import status tracking.
"""

import logging
from datetime import datetime
from typing import List, Optional

from fastapi import HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.database.import_job import ImportJob, ImportStatus
from app.models.database.project import ProjectSourceFormat, ProjectStatus
from app.repositories.assignment_repository import AssignmentRepository
from app.repositories.import_job_repository import ImportJobRepository
from app.repositories.project_repository import ProjectRepository
from app.repositories.wbs_repository import WBSRepository
from app.services.mpp_parser import MPPParser
from app.services.schedule_merge import ScheduleMerge
from app.services.snapshot_service import SnapshotService
from app.utils.validators import get_content_type, sanitize_filename, validate_file

logger = logging.getLogger(__name__)


class ImportService:
    """Orchestrates MS Project file import lifecycle."""

    def __init__(self, db: Session):
        self.db = db
        self.import_repo = ImportJobRepository(db)
        self.wbs_repo = WBSRepository(db)
        self.project_repo = ProjectRepository(db)

    # ============================================================
    # Start import (called from API route)
    # ============================================================

    async def start_import(
        self,
        project_id: int,
        file: UploadFile,
        user_id: int,
    ) -> ImportJob:
        """
        Validate file, upload to S3, create ImportJob, dispatch Celery task.

        Returns the created ImportJob.
        """
        # 1. Validate project exists
        project = self.project_repo.get(project_id)
        if not project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Project not found"
            )

        # 2. Validate file
        file_contents = await file.read()
        filename = sanitize_filename(file.filename or "unknown.mpp")
        file_size = len(file_contents)

        is_valid, errors = validate_file(filename, file_size)
        if not is_valid:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid file: {'; '.join(errors)}",
            )

        # 3. Determine source format
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        format_map = {
            "mpp": ProjectSourceFormat.MPP,
            "mpx": ProjectSourceFormat.MPX,
            "xml": ProjectSourceFormat.XML,
        }
        source_format = format_map.get(ext, ProjectSourceFormat.MPP)

        # 4. Upload to S3
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        s3_key = f"projects/{project_id}/{timestamp}_{filename}"
        content_type = get_content_type(filename)

        from app.services.s3_service import s3_service

        upload_ok = await s3_service.upload_file(file_contents, s3_key, content_type)
        if not upload_ok:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to upload file to storage",
            )

        # 5. Update project metadata
        self.project_repo.update(
            project,
            {
                "source_file": filename,
                "source_format": source_format,
                "s3_key": s3_key,
                "status": ProjectStatus.IMPORTING,
            },
        )

        # 6. Create ImportJob record
        job = self.import_repo.create(
            {
                "project_id": project_id,
                "user_id": user_id,
                "filename": filename,
                "s3_key": s3_key,
                "file_size": file_size,
                "status": ImportStatus.PENDING,
                "progress": 0.0,
            }
        )

        # 7. Dispatch Celery task
        from app.tasks.mpp_tasks import process_mpp_import

        result = process_mpp_import.delay(job.id)

        # Store Celery task ID
        self.import_repo.update(job, {"celery_task_id": result.id})

        logger.info(
            "Import started: job=%d, project=%d, file=%s", job.id, project_id, filename
        )
        return job

    # ============================================================
    # Process import (called from Celery worker)
    # ============================================================

    def process_import(self, job_id: int) -> None:
        """
        Download from S3, parse with MPPParser, create WBS records.

        Called by the Celery worker with its own DB session.
        """
        job = self.import_repo.get(job_id)
        if not job:
            logger.error("Import job %d not found", job_id)
            return

        project = self.project_repo.get(job.project_id)
        if not project:
            self._fail_job(job, "Project not found")
            return

        try:
            # Update status: started
            self._update_progress(
                job, ImportStatus.PARSING, 10, started_at=datetime.utcnow()
            )

            # Download file from S3
            self._update_progress(job, ImportStatus.PARSING, 15)
            file_contents = self._download_from_s3(job.s3_key)
            if file_contents is None:
                self._fail_job(job, "Failed to download file from S3")
                return

            # Parse with MPPParser
            self._update_progress(job, ImportStatus.PARSING, 20)
            parser = MPPParser()
            parsed = parser.parse(file_contents, job.filename)
            self._update_progress(job, ImportStatus.CREATING_RECORDS, 50)

            # Merge into the existing WBS: estimates survive a revised schedule
            if self._has_estimate(job.project_id):
                SnapshotService(self.db).save(
                    job.project_id,
                    f"Before importing {job.filename}",
                    "import",
                    commit=False,
                )
            summary = ScheduleMerge(self.db, job.project_id).apply(parsed.tasks)
            self._update_progress(job, ImportStatus.CREATING_RECORDS, 95)

            # Update project metadata
            self.project_repo.update(
                project,
                {
                    "status": ProjectStatus.IMPORTED,
                    "start_date": parsed.start_date,
                    "finish_date": parsed.finish_date,
                    "baseline_start": parsed.baseline_start,
                    "baseline_finish": parsed.baseline_finish,
                    "task_count": len(parsed.tasks),
                    "resource_count": len(parsed.resources),
                },
            )

            # Mark job completed
            self._update_progress(
                job,
                ImportStatus.COMPLETED,
                100,
                completed_at=datetime.utcnow(),
                task_count=len(parsed.tasks),
                resource_count=len(parsed.resources),
                assignment_count=len(parsed.assignments),
                summary=summary,
            )

            logger.info(
                "Import completed: job=%d, tasks=%d, resources=%d, assignments=%d",
                job_id,
                len(parsed.tasks),
                len(parsed.resources),
                len(parsed.assignments),
            )

        except Exception as e:
            logger.exception("Import failed: job=%d", job_id)
            self.db.rollback()
            self._fail_job(job, str(e))
            self.project_repo.update(project, {"status": ProjectStatus.IMPORT_FAILED})

    # ============================================================
    # Status queries
    # ============================================================

    def get_import_status(self, job_id: int) -> Optional[ImportJob]:
        """Get a single import job by ID."""
        return self.import_repo.get(job_id)

    def get_project_imports(self, project_id: int) -> List[ImportJob]:
        """Get all import jobs for a project."""
        return self.import_repo.get_by_project(project_id)

    # ============================================================
    # Internal helpers
    # ============================================================

    def _download_from_s3(self, s3_key: str) -> Optional[bytes]:
        """Synchronous S3 download for Celery worker context."""
        import boto3

        try:
            session_kwargs = {"region_name": settings.AWS_REGION}
            if settings.AWS_ACCESS_KEY_ID and settings.AWS_SECRET_ACCESS_KEY:
                session_kwargs["aws_access_key_id"] = settings.AWS_ACCESS_KEY_ID
                session_kwargs["aws_secret_access_key"] = settings.AWS_SECRET_ACCESS_KEY
            if settings.S3_ENDPOINT_URL:
                session_kwargs["endpoint_url"] = settings.S3_ENDPOINT_URL
            client = boto3.client("s3", **session_kwargs)
            response = client.get_object(Bucket=settings.S3_BUCKET_NAME, Key=s3_key)
            return response["Body"].read()
        except Exception as e:
            logger.error("S3 download failed for %s: %s", s3_key, e)
            return None

    def _has_estimate(self, project_id: int) -> bool:
        return AssignmentRepository(self.db).count_by_project(project_id) > 0

    def _update_progress(
        self,
        job: ImportJob,
        status: ImportStatus,
        progress: float,
        **extra_fields,
    ) -> None:
        """Update import job progress."""
        update_data = {"status": status, "progress": progress, **extra_fields}
        self.import_repo.update(job, update_data)

    def _fail_job(self, job: ImportJob, error_message: str) -> None:
        """Mark an import job as failed."""
        self.import_repo.update(
            job,
            {
                "status": ImportStatus.FAILED,
                "error_message": error_message,
                "completed_at": datetime.utcnow(),
            },
        )
        logger.error("Import job %d failed: %s", job.id, error_message)
