"""The task graph. A task is a typed spec with blockers; it runs when it is ready and every blocker is done.

Transitions (anything else is refused):
    planned -> ready            a person or Claude makes it ready
    ready -> running            the runner takes it
    running -> in_review        the coder finished and verify passed: a code review waits
    running -> needs_design     the coder answered NeedsDesign
    running -> failed           verify failed after its repair, or the scope guard refused the change
    in_review -> done           the review was approved and the change merged
    in_review -> ready          changes were requested: it runs again
    needs_design -> ready       the question was answered (the spec edited)
    failed -> ready             tried again
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import text
from sqlmodel import Session, select

from gpai.models.tasks import Task, TaskBlocker, TaskSpec, TaskStatus
from runtime.models import now

TRANSITIONS: dict[str, set[str]] = {
    "planned": {"ready"},
    "ready": {"running"},
    "running": {"in_review", "needs_design", "failed"},
    "in_review": {"done", "ready"},
    "needs_design": {"ready"},
    "failed": {"ready"},
    "done": set(),
}


class TaskError(Exception):
    pass


def create(s: Session, spec: TaskSpec, *, created_by: str, blocked_by: Sequence[int] = ()) -> Task:
    task = Task(title=spec.title, spec=spec.model_dump(mode="json"), created_by=created_by)
    s.add(task)
    s.flush()
    assert task.id is not None
    for b in blocked_by:
        if s.get(Task, b) is None:
            raise TaskError(f"task {b} does not exist")
        s.add(TaskBlocker(task_id=task.id, blocked_by=b))
    s.flush()
    return task


def block(s: Session, task_id: int, blocked_by: int) -> None:
    """Add an edge; refused if it would make a cycle."""
    if blocked_by == task_id or task_id in upstream(s, blocked_by):
        raise TaskError(f"#{task_id} blocked by #{blocked_by} would make a cycle")
    s.add(TaskBlocker(task_id=task_id, blocked_by=blocked_by))
    s.flush()


def upstream(s: Session, task_id: int) -> set[int]:
    """Every task `task_id` waits on, directly or through others."""
    rows = s.connection().execute(
        text(
            """
            WITH RECURSIVE up(id) AS (
                SELECT blocked_by FROM task_blockers WHERE task_id = :t
                UNION
                SELECT b.blocked_by FROM task_blockers b JOIN up ON b.task_id = up.id
            ) SELECT id FROM up
            """
        ),
        {"t": task_id},
    )
    return {r[0] for r in rows}


def move(s: Session, task_id: int, to: TaskStatus, note: str | None = None) -> Task:
    task = s.exec(select(Task).where(Task.id == task_id).with_for_update()).one_or_none()
    if task is None:
        raise TaskError(f"no task #{task_id}")
    if to not in TRANSITIONS[task.status]:
        raise TaskError(f"task #{task_id} cannot go from {task.status} to {to}")
    task.status = to
    if note is not None:
        task.note = note
    task.updated_at = now()
    s.add(task)
    s.flush()
    return task


def runnable(s: Session) -> list[Task]:
    """Ready tasks whose blockers are all done, oldest first."""
    stmt = text(
        """
        SELECT t.id FROM tasks t
        WHERE t.status = 'ready'
          AND NOT EXISTS (
            SELECT 1 FROM task_blockers b JOIN tasks u ON u.id = b.blocked_by
            WHERE b.task_id = t.id AND u.status <> 'done')
        ORDER BY t.created_at, t.id
        """
    )
    ids = [r[0] for r in s.connection().execute(stmt)]
    return [t for i in ids if (t := s.get(Task, i)) is not None]


def spec_of(task: Task) -> TaskSpec:
    return TaskSpec.model_validate(task.spec)
