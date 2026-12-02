"""A function run is a DBOS workflow that leaves our own run row and one pending review per draft."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from dbos import DBOS
from pydantic import BaseModel
from pydantic_ai.models.test import TestModel
from sqlalchemy import Engine
from sqlmodel import Session, select

from runtime import executor, functions
from runtime.functions import Catalog, Function
from runtime.models import Review, Run


class Ask(BaseModel):
    company: str


class Pick(BaseModel):
    name: str
    trade: str


class Picks(BaseModel):
    picks: list[Pick]


def per_pick(out: Picks) -> dict[str, BaseModel]:
    return {str(i): p for i, p in enumerate(out.picks)}


SHORTLIST = Function(
    name="shortlist",
    input=Ask,
    output=Picks,
    instructions="Pick subcontractors.",
    drafts=per_pick,
    subject=lambda a: f"company:{a.company}",
)


@pytest.fixture
def running(engine: Engine, database_url: str) -> Iterator[Catalog]:
    model = TestModel(
        custom_output_args={"picks": [{"name": "Acme Electric", "trade": "C-10"}, {"name": "B", "trade": "C-20"}]}
    )
    cat = Catalog(engine=engine, model=model, model_name="test")
    cat.add(SHORTLIST)
    functions.install(cat)
    executor.start(database_url, executor_id="test", listen=list(executor.QUEUES))
    yield cat
    executor.stop()


async def test_run_records_the_run_and_one_pending_review_per_draft(running: Catalog, engine: Engine) -> None:
    handle = await DBOS.start_workflow_async(functions.run_function, "shortlist", {"company": "GP"})
    out = await handle.get_result()

    assert [p["name"] for p in out["picks"]] == ["Acme Electric", "B"]
    with Session(engine) as s:
        run = s.get(Run, handle.workflow_id)
        assert run is not None
        assert (run.function, run.status, run.subject, run.version) == (
            "shortlist",
            "succeeded",
            "company:GP",
            SHORTLIST.version,
        )
        reviews = s.exec(select(Review).where(Review.run_id == run.id).order_by(Review.item)).all()
        assert [(r.item, r.status, r.proposed["name"]) for r in reviews] == [
            ("0", "pending", "Acme Electric"),
            ("1", "pending", "B"),
        ]


def test_version_changes_when_the_prompt_changes() -> None:
    other = Function(name="shortlist", input=Ask, output=Picks, instructions="Pick subcontractors carefully.")
    assert other.version != SHORTLIST.version


async def test_pruning_deletes_dbos_history_but_keeps_our_runs(running: Catalog, engine: Engine) -> None:
    from datetime import UTC, datetime, timedelta

    from runtime import history

    handle = await DBOS.start_workflow_async(functions.run_function, "shortlist", {"company": "GP"})
    await handle.get_result()

    assert await history.prune_before(datetime.now(UTC) - timedelta(days=1)) == 0
    assert await history.prune_before(datetime.now(UTC) + timedelta(minutes=1)) >= 1
    assert await DBOS.list_workflows_async(workflow_ids=[handle.workflow_id]) == []
    with Session(engine) as s:
        assert s.get(Run, handle.workflow_id) is not None
