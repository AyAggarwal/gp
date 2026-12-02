"""DBOS only executes; our `runs` and `reviews` tables keep the history. So DBOS's own records of workflows that
ended more than RETAIN_DAYS ago are deleted, every night, all of them."""

from __future__ import annotations

from datetime import datetime, timedelta

from dbos import DBOS
from dbos._dbos import ScheduleInput

RETAIN_DAYS = 30
BATCH = 1000
ENDED = ["SUCCESS", "ERROR", "CANCELLED", "MAX_RECOVERY_ATTEMPTS_EXCEEDED"]


async def prune_before(cutoff: datetime) -> int:
    """Delete workflows that ended before `cutoff`, in batches. Returns how many went."""
    total = 0
    while True:
        old = await DBOS.list_workflows_async(
            status=ENDED, completed_before=cutoff.isoformat(), limit=BATCH, load_input=False, load_output=False
        )
        ids = [w.workflow_id for w in old]
        if not ids:
            return total
        await DBOS.delete_workflows_async(ids, delete_children=True)
        total += len(ids)


@DBOS.workflow(name="prune_history")
async def prune_history(at: datetime, _context: object) -> None:
    await DBOS.run_step_async(None, prune_before, at - timedelta(days=RETAIN_DAYS))


SCHEDULE: ScheduleInput = {
    "schedule_name": "prune_history",
    "workflow_fn": prune_history,
    "schedule": "17 3 * * *",
    "cron_timezone": "America/Los_Angeles",
    "queue_name": "batch",
}
