"""Putting work on the lab queue. Nothing polls: a task is enqueued the moment it can run (made ready, or its last
blocker landed), and a decided code review is landed by the lab worker, which owns the git checkout."""

from __future__ import annotations

from dbos import DBOS, SetWorkflowID
from sqlalchemy import Engine

from gpai.apps.lab import coder, tasks
from runtime.db import session


def enqueue_runnable(engine: Engine) -> list[int]:
    """Enqueue every runnable task. The workflow id names the task and when it became ready, so enqueuing the same
    readiness twice starts one run."""
    with session(engine) as s:
        due = [(t.id, t.updated_at) for t in tasks.runnable(s) if t.id is not None]
    for task_id, ready_at in due:
        with SetWorkflowID(f"task-{task_id}-{int(ready_at.timestamp() * 1000)}"):
            DBOS.enqueue_workflow("lab", coder.code_task, task_id)
    return [t for t, _ in due]


@DBOS.workflow(name="land_review")
async def land_review(review_id: str) -> None:
    await DBOS.run_step_async(None, coder.land_after_review, review_id)
    enqueue_runnable(coder.lab().engine)  # its dependents may be runnable now


def enqueue_landing(review_id: str) -> None:
    with SetWorkflowID(f"land-{review_id}"):
        DBOS.enqueue_workflow("lab", land_review, review_id)
