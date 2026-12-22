"""Create, edit, move and delete WBS items."""

import re
from typing import Dict, List, Optional

from fastapi import HTTPException, status
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.models.database.assignment import ResourceAssignment
from app.models.database.estimate_revision import EstimateRevision
from app.models.database.project import Project
from app.models.database.risk import Risk
from app.models.database.wbs import WBS
from app.models.schemas.wbs import WBSCreate, WBSUpdate

LOCKED = ("submitted", "approved")


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, detail)


class WBSTree:
    """A project's items in memory, with the relations editing needs."""

    def __init__(self, items: List[WBS]):
        self.by_id: Dict[int, WBS] = {w.id: w for w in items}
        self._children: Dict[Optional[int], List[WBS]] = {}
        for w in sorted(items, key=lambda w: (w.sort_order, w.id)):
            self._children.setdefault(w.parent_id, []).append(w)

    def children(self, parent_id: Optional[int]) -> List[WBS]:
        """Items under a parent, in display order, as they were loaded."""
        return self._children.get(parent_id, [])

    def subtree(self, item: WBS) -> List[WBS]:
        """The item and everything under it, parents first."""
        found = [item]
        for node in found:
            found.extend(self.children(node.id))
        return found


class WBSService:
    def __init__(self, db: Session):
        self.db = db

    def _tree(self, project_id: int) -> WBSTree:
        stmt = select(WBS).where(WBS.project_id == project_id)
        return WBSTree(list(self.db.scalars(stmt)))

    def _parent(self, tree: WBSTree, parent_id: Optional[int]) -> Optional[WBS]:
        if parent_id is None:
            return None
        parent = tree.by_id.get(parent_id)
        if parent is None:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "The parent item is not in this project"
            )
        return parent

    @staticmethod
    def _next_code(tree: WBSTree, parent: Optional[WBS], skip: Optional[WBS]) -> str:
        """Next free number under ``parent``: 1.2 with children 1.2.1 gives 1.2.2."""
        prefix = f"{parent.wbs_code}." if parent and parent.wbs_code else ""
        used = [0]
        for w in tree.children(parent.id if parent else None):
            match = re.fullmatch(re.escape(prefix) + r"(\d+)", w.wbs_code or "")
            if match and w is not skip:
                used.append(int(match.group(1)))
        return f"{prefix}{max(used) + 1}"

    def create(self, project_id: int, data: WBSCreate) -> WBS:
        tree = self._tree(project_id)
        parent = self._parent(tree, data.parent_id)
        siblings = tree.children(data.parent_id)
        values = data.model_dump()
        values["wbs_code"] = data.wbs_code or self._next_code(tree, parent, None)
        item = WBS(
            project_id=project_id,
            outline_level=parent.outline_level + 1 if parent else 0,
            sort_order=siblings[-1].sort_order + 1 if siblings else 0,
            approval_status="draft",
            **values,
        )
        self.db.add(item)
        if parent:
            parent.is_summary = True
        self._count(project_id, len(tree.by_id) + 1)
        self.db.commit()
        self.db.refresh(item)
        return item

    def update(self, item: WBS, data: WBSUpdate) -> WBS:
        if item.approval_status in LOCKED:
            raise _conflict(f"Cannot edit: this item is {item.approval_status}")
        values = data.model_dump(exclude_unset=True)
        if values.get("wbs_title", "x") is None:
            del values["wbs_title"]
        if "parent_id" in values:
            parent_id = values.pop("parent_id")
            if parent_id != item.parent_id:
                self._move(item, parent_id, keep_code="wbs_code" in values)
        for name, value in values.items():
            setattr(item, name, value)
        self.db.commit()
        self.db.refresh(item)
        return item

    def _move(self, item: WBS, parent_id: Optional[int], keep_code: bool) -> None:
        tree = self._tree(item.project_id)
        parent = self._parent(tree, parent_id)
        subtree = tree.subtree(item)
        if parent in subtree:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "An item cannot be moved inside itself"
            )
        old_parent = tree.by_id.get(item.parent_id)
        old_code = item.wbs_code
        new_code = old_code if keep_code else self._next_code(tree, parent, item)
        siblings = tree.children(parent_id)
        shift = (parent.outline_level + 1 if parent else 0) - item.outline_level

        item.parent_id = parent_id
        item.sort_order = siblings[-1].sort_order + 1 if siblings else 0
        for node in subtree:
            node.outline_level += shift
            # Children numbered under the old code follow it: 1.2.3 -> 2.1.3
            if old_code and (node.wbs_code or "").startswith(f"{old_code}."):
                node.wbs_code = new_code + node.wbs_code.removeprefix(old_code)
        item.wbs_code = new_code
        if parent:
            parent.is_summary = True
        if old_parent and tree.children(old_parent.id) == [item]:
            old_parent.is_summary = False

    def reorder(self, item: WBS, direction: str) -> WBS:
        """Swap with the previous or next item under the same parent."""
        siblings = self._tree(item.project_id).children(item.parent_id)
        for position, node in enumerate(siblings):  # also repairs duplicates
            node.sort_order = position
        here = siblings.index(item)
        there = here + (1 if direction == "down" else -1)
        if 0 <= there < len(siblings):
            siblings[there].sort_order, item.sort_order = here, there
        self.db.commit()
        self.db.refresh(item)
        return item

    def delete(self, item: WBS) -> int:
        """Delete an item with everything under it; returns how many items."""
        tree = self._tree(item.project_id)
        subtree = tree.subtree(item)
        ids = [w.id for w in subtree]
        locked = [w for w in subtree if w.approval_status in LOCKED]
        if locked:
            raise _conflict(
                f"Cannot delete: {locked[0].wbs_code or locked[0].wbs_title} "
                f"is {locked[0].approval_status}"
            )
        kept = select(EstimateRevision.id).where(EstimateRevision.wbs_id.in_(ids))
        if self.db.scalars(kept).first() is not None:
            raise _conflict("Cannot delete: an approved revision is on record")

        parent = tree.by_id.get(item.parent_id)
        project_id = item.project_id
        if parent and len(tree.children(parent.id)) == 1:
            parent.is_summary = False
        self._count(project_id, len(tree.by_id) - len(ids))
        self.db.flush()
        options = {"synchronize_session": "fetch"}
        for model in (ResourceAssignment, Risk):
            stmt = delete(model).where(model.wbs_id.in_(ids))
            self.db.execute(stmt.execution_options(**options))
        unlink = update(WBS).where(WBS.id.in_(ids)).values(parent_id=None)
        self.db.execute(unlink.execution_options(**options))
        remove = delete(WBS).where(WBS.id.in_(ids))
        self.db.execute(remove.execution_options(**options))
        self.db.commit()
        return len(ids)

    def _count(self, project_id: int, count: int) -> None:
        self.db.get(Project, project_id).task_count = count
