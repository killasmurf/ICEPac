"""Merge an imported schedule into a project without losing its estimates.

Tasks are matched on the MS Project unique ID. A matched item keeps its
assignments, risks and approval and takes the new schedule fields. An item that
is no longer in the schedule is deleted only if it holds no estimating work;
otherwise it stays, flagged ``removed_from_schedule``, for someone to decide.
Everything happens in one transaction, so a failure changes nothing.
"""

from typing import Any, Dict, List, Set

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.models.database.assignment import ResourceAssignment
from app.models.database.estimate_revision import EstimateRevision
from app.models.database.risk import Risk
from app.models.database.wbs import WBS
from app.services.mpp_parser import ParsedTask

# Longest list of items reported per category; the counts are always complete.
MAX_LISTED = 100


class DifferentScheduleError(ValueError):
    """The file does not look like a newer version of the same schedule."""


def _fields(task: ParsedTask) -> Dict[str, Any]:
    return {
        "wbs_code": task.wbs_code,
        "wbs_title": task.name,
        "outline_level": task.outline_level,
        "schedule_start": task.start,
        "schedule_finish": task.finish,
        "baseline_start": task.baseline_start,
        "baseline_finish": task.baseline_finish,
        "late_start": task.late_start,
        "late_finish": task.late_finish,
        "actual_start": task.actual_start,
        "actual_finish": task.actual_finish,
        "duration": task.duration,
        "duration_units": task.duration_units,
        "percent_complete": task.percent_complete,
        "cost": task.cost,
        "baseline_cost": task.baseline_cost,
        "is_milestone": task.is_milestone,
        "is_summary": task.is_summary,
        "is_critical": task.is_critical,
        "resource_names": task.resource_names,
        "notes": task.notes,
    }


class ScheduleMerge:
    def __init__(self, db: Session, project_id: int):
        self.db = db
        self.project_id = project_id

    def apply(self, tasks: List[ParsedTask]) -> Dict[str, Any]:
        """Merge ``tasks`` and commit; returns a summary for the import job."""
        existing = list(
            self.db.scalars(
                select(WBS).where(WBS.project_id == self.project_id).order_by(WBS.id)
            )
        )
        worked_on = self._ids_with_work(existing)
        by_uid: Dict[int, WBS] = {}
        for item in existing:
            if item.task_unique_id is not None:
                by_uid.setdefault(item.task_unique_id, item)

        self._check_same_schedule(tasks, by_uid, worked_on)

        result: Dict[int, WBS] = {}
        added, renamed = 0, []
        for position, task in enumerate(tasks):
            item = by_uid.get(task.unique_id)
            if item is None:
                item = WBS(project_id=self.project_id, task_unique_id=task.unique_id)
                self.db.add(item)
                added += 1
            elif item.wbs_title != task.name:
                renamed.append(
                    {
                        "wbs_code": task.wbs_code,
                        "from": item.wbs_title,
                        "to": task.name,
                        "has_estimate": item.id in worked_on,
                    }
                )
            for name, value in _fields(task).items():
                setattr(item, name, value)
            item.removed_from_schedule = False
            item.sort_order = position
            result[task.unique_id] = item
        self.db.flush()  # new items get their ids

        for task in tasks:
            parent = result.get(task.parent_unique_id)
            item = result[task.unique_id]
            item.parent_id = parent.id if parent is not None else None

        matched = {item.id for item in result.values()}
        # Items added in ICEPac were never in the schedule, so they just stay.
        missing = [
            w for w in existing if w.id not in matched and w.task_unique_id is not None
        ]
        kept = [item for item in missing if item.id in worked_on]
        dropped = [item for item in missing if item.id not in worked_on]
        for item in kept:
            item.removed_from_schedule = True
        # Scheduled items come first, in schedule order; the rest keep theirs.
        others = [w for w in existing if w.id not in matched]
        for position, item in enumerate(
            sorted(others, key=lambda w: (w.sort_order, w.id)), len(tasks)
        ):
            item.sort_order = position
        self.db.flush()
        self._delete([item.id for item in dropped])

        summary = {
            "added": added,
            "updated": len(result) - added,
            "removed": len(dropped),
            "kept_not_in_schedule": len(kept),
            "renamed": len(renamed),
            "kept_items": [
                {"id": w.id, "wbs_code": w.wbs_code, "wbs_title": w.wbs_title}
                for w in kept[:MAX_LISTED]
            ],
            "renamed_items": renamed[:MAX_LISTED],
        }
        self.db.commit()
        return summary

    def _ids_with_work(self, items: List[WBS]) -> Set[int]:
        """Ids holding an assignment, a risk, an approved copy or an approval."""
        ids = {w.id for w in items if (w.approval_status or "draft") != "draft"}
        ids |= {
            w.id for w in items if w.requirements or w.assumptions or w.basis_sources
        }
        # Parents of items added in ICEPac stay, or those items lose their place.
        parents = {w.id: w.parent_id for w in items}
        for w in items:
            node = w.parent_id if w.task_unique_id is None else None
            while node is not None and node not in ids:
                ids.add(node)
                node = parents.get(node)
        in_project = select(WBS.id).where(WBS.project_id == self.project_id)
        for column in (ResourceAssignment.wbs_id, Risk.wbs_id, EstimateRevision.wbs_id):
            ids |= set(self.db.scalars(select(column).where(column.in_(in_project))))
        return ids

    @staticmethod
    def _check_same_schedule(
        tasks: List[ParsedTask], by_uid: Dict[int, WBS], worked_on: Set[int]
    ) -> None:
        """Refuse a file whose IDs match but whose estimated tasks are different.

        Unique IDs are only unique within one file, so another project's file
        would silently move estimates onto unrelated tasks.
        """
        estimated = [
            (by_uid[t.unique_id], t)
            for t in tasks
            if t.unique_id in by_uid and by_uid[t.unique_id].id in worked_on
        ]
        changed = [
            1
            for item, t in estimated
            if item.wbs_title != t.name and item.wbs_code != t.wbs_code
        ]
        if len(estimated) >= 2 and len(changed) * 2 > len(estimated):
            raise DifferentScheduleError(
                f"This looks like a different schedule: {len(changed)} of "
                f"{len(estimated)} estimated tasks have a new name and a new WBS "
                "code. Nothing was changed. Import it into a new project instead."
            )

    def _delete(self, ids: List[int]) -> None:
        if not ids:
            return
        # Core statements: an ORM delete would cascade to children that moved.
        self.db.execute(
            update(WBS)
            .where(WBS.project_id == self.project_id, WBS.parent_id.in_(ids))
            .values(parent_id=None)
            .execution_options(synchronize_session="fetch")
        )
        self.db.execute(
            delete(WBS)
            .where(WBS.id.in_(ids))
            .execution_options(synchronize_session="fetch")
        )
