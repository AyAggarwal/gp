"""Starting DBOS. Order matters: construct, choose queues, launch, register queues; all before the asyncio loop runs
work. No pinned application version: after a deploy, old runs finish on the code that started them.
"""

from __future__ import annotations

from collections.abc import Sequence

from dbos import DBOS, DBOSConfig

APPLICATION_NAME = "gpai"

# Queue -> how many runs it holds at once. Interactive work goes first on the model too (request priority).
QUEUES: dict[str, int] = {"interactive": 6, "batch": 4, "lab": 2}


def config(database_url: str, *, executor_id: str) -> DBOSConfig:
    return DBOSConfig(
        name=APPLICATION_NAME,
        system_database_url=database_url,
        dbos_system_schema="dbos",
        executor_id=executor_id,
        run_migrations=True,
        enable_otlp=False,
    )


def start(database_url: str, *, executor_id: str, listen: Sequence[str]) -> None:
    """Launch this process's executor, dequeuing `listen`. Recovers its own unfinished workflows."""
    DBOS(config=config(database_url, executor_id=executor_id))
    DBOS.listen_queues(list(listen))
    DBOS.launch()
    for name, concurrency in QUEUES.items():
        DBOS.register_queue(name, global_concurrency=concurrency)


def stop() -> None:
    DBOS.destroy()
