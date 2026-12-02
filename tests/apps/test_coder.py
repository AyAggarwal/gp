"""The coder end to end, with a scripted model: a task runs in its own worktree and sandbox, passes the scope guard
and verify, waits as a code review, and lands on main when the review is accepted."""

from __future__ import annotations

import json
import subprocess
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from dbos import DBOS
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, DeltaToolCalls, FunctionModel
from sqlalchemy import Engine
from sqlmodel import Session, select

from gpai.apps.lab import coder, tasks
from gpai.models.tasks import Task, TaskSpec
from runtime import executor
from runtime.db import session
from runtime.models import Review
from runtime.reviews import Decision, decide
from runtime.settings import LabSettings


def script(files: dict[str, str], final: str) -> FunctionModel:
    """Write each file with the coder's write_file tool, then answer with `final` (an output tool's name suffix)."""

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        returned = sum(isinstance(p, ToolReturnPart) for m in messages for p in getattr(m, "parts", []))
        writes = list(files.items())
        if returned < len(writes):
            path, content = writes[returned]
            return ModelResponse(parts=[ToolCallPart("write_file", {"path": path, "content": content})])
        tool = next(t for t in info.output_tools if t.name.endswith(final))
        args = {"summary": "Added hello."} if final == "Done" else {"question": "Which name?", "options": ["a", "b"]}
        return ModelResponse(parts=[ToolCallPart(tool.name, args)])

    async def stream(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[DeltaToolCalls]:
        for i, part in enumerate(respond(messages, info).parts):
            assert isinstance(part, ToolCallPart)
            yield {i: DeltaToolCall(name=part.tool_name, json_args=json.dumps(part.args), tool_call_id=f"c{i}")}

    return FunctionModel(respond, stream_function=stream)


def make_repo(tmp: Path) -> Path:
    repo = tmp / "repo"
    repo.mkdir()
    for cmd in (["init", "-q", "-b", "main"], ["commit", "-q", "--allow-empty", "-m", "start"]):
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *cmd], check=True)
    return repo


@pytest.fixture
def lab(engine: Engine, database_url: str, tmp_path: Path) -> Iterator[coder.Lab]:
    settings = LabSettings(
        repo=make_repo(tmp_path),
        worktrees=tmp_path / "work",
        setup=("true",),
        verify=("test", "-f", "hello.txt"),
        push=False,
    )
    lab = coder.Lab(engine=engine, model=script({}, "Done"), model_name="scripted", settings=settings)
    coder.install(lab)
    executor.start(database_url, executor_id="test", listen=list(executor.QUEUES))
    yield lab
    executor.stop()


def ready_task(engine: Engine) -> int:
    spec = TaskSpec.model_validate(
        {
            "title": "Say hello",
            "goal": "Add hello.txt so the greeting exists.",
            "files": [{"path": "hello.txt", "kind": "create"}],
            "acceptance": [{"path": "tests/test_hello.py", "name": "test_hello", "asserts": "hello.txt says hi"}],
        }
    )
    with session(engine) as s:
        task = tasks.create(s, spec, created_by="claude")
        assert task.id is not None
        tasks.move(s, task.id, "ready")
        return task.id


async def test_a_task_lands_on_main_after_its_review_is_accepted(lab: coder.Lab, engine: Engine) -> None:
    lab.model = script({"hello.txt": "hi\n"}, "Done")
    task_id = ready_task(engine)

    handle = await DBOS.start_workflow_async(coder.code_task, task_id)
    assert await handle.get_result() == "in_review"

    with Session(engine) as s:
        review = s.exec(select(Review).where(Review.function == coder.CODE_REVIEW)).one()
        assert review.proposed["diff_stat"].strip().startswith("hello.txt")
    with session(engine) as s:
        decide(s, review.id, Decision(verdict="accept"), "person:1")
    coder.land_after_review(str(review.id))

    with Session(engine) as s:
        assert s.get(Task, task_id).status == "done"  # type: ignore[union-attr]
    shown = subprocess.run(["git", "-C", str(lab.settings.repo), "show", "main:hello.txt"], capture_output=True)
    assert shown.stdout == b"hi\n"


async def test_out_of_scope_changes_fail_the_task(lab: coder.Lab, engine: Engine) -> None:
    lab.model = script({"hello.txt": "hi\n", "other.py": "x = 1\n"}, "Done")
    task_id = ready_task(engine)

    handle = await DBOS.start_workflow_async(coder.code_task, task_id)
    assert await handle.get_result() == "failed"
    with Session(engine) as s:
        task = s.get(Task, task_id)
        assert task is not None and task.status == "failed"
        assert "other.py: not in the task's files" in (task.note or "")


async def test_needs_design_parks_the_task_with_its_question(lab: coder.Lab, engine: Engine) -> None:
    lab.model = script({}, "NeedsDesign")
    task_id = ready_task(engine)

    handle = await DBOS.start_workflow_async(coder.code_task, task_id)
    assert await handle.get_result() == "needs_design"
    with Session(engine) as s:
        task = s.get(Task, task_id)
        assert task is not None and task.status == "needs_design" and "Which name?" in (task.note or "")


def test_the_prompt_carries_the_last_reviews_reason() -> None:
    spec = TaskSpec.model_validate(
        {
            "title": "Say hello",
            "goal": "Add hello.txt so the greeting exists.",
            "files": [{"path": "hello.txt", "kind": "create"}],
            "acceptance": [{"path": "tests/test_hello.py", "name": "test_hello", "asserts": "hello.txt says hi"}],
        }
    )
    assert "Use a capital H." in coder.render(spec, "Use a capital H.")


async def test_main_moving_on_while_the_coder_works_is_not_the_tasks_change(lab: coder.Lab, engine: Engine) -> None:
    scripted = script({"hello.txt": "hi\n"}, "Done")
    moved: list[bool] = []

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        if not moved:  # someone lands other work on main mid-run
            repo = str(lab.settings.repo)
            (lab.settings.repo / "other.txt").write_text("landed meanwhile\n")
            for cmd in (["add", "other.txt"], ["commit", "-qm", "other work"]):
                subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", *cmd], check=True)
            moved.append(True)
        assert scripted.function is not None
        return scripted.function(messages, info)  # type: ignore[return-value]  # the scripted reply is synchronous

    assert scripted.stream_function is not None
    lab.model = FunctionModel(respond, stream_function=scripted.stream_function)
    task_id = ready_task(engine)

    handle = await DBOS.start_workflow_async(coder.code_task, task_id)
    assert await handle.get_result() == "in_review"
    with Session(engine) as s:
        review = s.exec(select(Review).where(Review.function == coder.CODE_REVIEW)).one()
        assert "other.txt" not in review.proposed["diff"]


async def test_a_setup_error_fails_the_task_instead_of_leaving_it_running(lab: coder.Lab, engine: Engine) -> None:
    lab.settings = lab.settings.model_copy(update={"setup": ("false",)})
    task_id = ready_task(engine)

    handle = await DBOS.start_workflow_async(coder.code_task, task_id)
    with pytest.raises(coder.SetupFailed):
        await handle.get_result()
    with Session(engine) as s:
        task = s.get(Task, task_id)
        assert task is not None and task.status == "failed" and "SetupFailed" in (task.note or "")
