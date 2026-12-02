"""The coder: one DBOS workflow per task attempt, on the lab queue.

    ready task -> worktree of main -> GLM codes in a bubblewrap sandbox -> typed answer
      NeedsDesign      -> task needs_design, the question in its note
      Done             -> scope guard -> verify (one repair if red) -> commit -> a code review waits (in_review)

Approving the code review lands the branch on main (`land_after_review`); rejecting it sends the task back to
ready with the reviewer's reason, which the next attempt reads.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from dbos import DBOS
from pydantic import BaseModel, Field
from pydantic_ai import Agent
from pydantic_ai.capabilities import LocalWorkspace
from pydantic_ai.durable_exec.dbos import DBOSDurability
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models import Model
from pydantic_ai.usage import UsageLimits
from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace
from pydantic_ai_harness import BubblewrapSandbox, Coder
from pydantic_ai_harness.bubblewrap_sandbox import BubblewrapWorkspace
from sqlalchemy import Engine

from gpai.apps.lab import git, scope, tasks
from gpai.models.tasks import Task, TaskSpec, TaskStatus
from runtime.db import session
from runtime.functions import MODEL_CALL_RETRIES, now_iso
from runtime.models import Review, Run, now
from runtime.settings import LabSettings


class SetupFailed(Exception):
    pass


CODE_REVIEW = "code_change"  # the function name code reviews carry

SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin:/usr/lib/postgresql/17/bin"
SANDBOX_ENV = {
    "PATH": SYSTEM_PATH,
    "HOME": "/tmp",
    "LANG": "C.UTF-8",
    "UV_OFFLINE": "1",
    "UV_NO_SYNC": "1",
}
SANDBOX_ARGS = ("--unshare-net", "--tmpfs", "/dev/shm")  # loopback only (verify's own Postgres), private shm


class Done(BaseModel):
    """The change is made and you ran the checks."""

    kind: Literal["done"] = "done"
    summary: str = Field(description="What you changed and why, in two or three sentences, for the reviewer.")


class NeedsDesign(BaseModel):
    """The task cannot be done as written without a design decision. Change nothing else and ask."""

    kind: Literal["needs_design"] = "needs_design"
    question: str = Field(description="The one decision you need, as a question.")
    options: list[str] = Field(description="The choices you see, each a sentence.")
    blocking_file: str | None = Field(default=None, description="The file where the question arises.")


Answer = Done | NeedsDesign


@dataclass
class Lab:
    engine: Engine
    model: Model
    model_name: str
    settings: LabSettings


_lab: Lab | None = None


def install(lab: Lab) -> None:
    global _lab
    _lab = lab


def lab() -> Lab:
    if _lab is None:
        raise RuntimeError("the lab is not installed: only the lab worker codes")
    return _lab


INSTRUCTIONS = """You are a careful software engineer working in one git worktree of the repository.
Implement exactly the task below: its goal, touching only its listed files (with the change kind listed) and its
acceptance test files. Write the acceptance tests it names, asserting what each says. Do not touch anything else,
even to fix something unrelated. Run `make fast T=<the test files>` while you work; finish when it passes.
If the task cannot be done as written without a design decision, answer NeedsDesign instead of guessing."""


def render(spec: TaskSpec, note: str | None) -> str:
    lines = [f"# {spec.title}", "", "## Goal", spec.goal, "", "## Files (only these, with these kinds)"]
    lines += [f"- {f.path} ({f.kind})" for f in spec.files]
    lines += ["", "## Acceptance tests"]
    lines += [f"- {t.path}::{t.name}: {t.asserts}" for t in spec.acceptance]
    if spec.non_goals:
        lines += ["", "## Non-goals"] + [f"- {n}" for n in spec.non_goals]
    if note:
        lines += ["", "## From the last attempt's review", note]
    return "\n".join(lines)


def sandbox_env() -> dict[str, str]:
    """The environment of every sandboxed command: the lab's tool directories first, then the system's."""
    dirs = [*lab().settings.tool_dirs, SYSTEM_PATH]
    return {**SANDBOX_ENV, "PATH": ":".join(dirs)}


def coder_agent(model: Model, checkout: Path) -> Agent[None, Answer]:
    sandbox = BubblewrapSandbox(LocalWorkspace(checkout, env=sandbox_env()), network=True, bwrap_args=SANDBOX_ARGS)
    return Agent(
        model,
        name="coder",
        instructions=INSTRUCTIONS,
        output_type=[Done, NeedsDesign],
        capabilities=[sandbox, Coder(), DBOSDurability(model_step_config=MODEL_CALL_RETRIES)],
    )


async def implement(
    agent: Agent[None, Answer], prompt: str, history: list[ModelMessage] | None, limit_s: float
) -> tuple[list[ModelMessage], Answer]:
    result = await asyncio.wait_for(
        agent.run(prompt, message_history=history, usage_limits=UsageLimits(request_limit=400)), limit_s
    )
    return result.all_messages(), result.output


# --- steps (trusted code; each is recorded, so a recovered workflow does not repeat it) ---


def start_task(task_id: int) -> tuple[dict[str, object], str | None]:
    with session(lab().engine) as s:
        task = tasks.move(s, task_id, "running")
        return task.spec, task.note


def prepare(task_id: int, attempt: str) -> str:
    """The worktree, with its environment set up from main's lockfile (outside the sandbox: it needs the network)."""
    cfg = lab().settings
    path = git.worktree(cfg.repo, cfg.worktrees, task_id, attempt)
    env = {**os.environ, "PATH": ":".join([*cfg.tool_dirs, os.environ.get("PATH", SYSTEM_PATH)])}
    done = subprocess.run(list(cfg.setup), cwd=path, env=env, capture_output=True, text=True, timeout=900)
    if done.returncode != 0:
        raise SetupFailed(f"`{' '.join(cfg.setup)}` exited {done.returncode}: {(done.stderr or done.stdout)[-800:]}")
    return str(path)


def check_scope(checkout: str, spec: dict[str, object]) -> list[str]:
    return scope.problems(TaskSpec.model_validate(spec), scope.parse_name_status(git.changes(Path(checkout))))


async def verify(checkout: str) -> tuple[bool, str]:
    cfg = lab().settings
    sandbox = BubblewrapWorkspace(
        Workspace(LocalWorkspaceBackend(Path(checkout), env=sandbox_env())), network=True, bwrap_args=SANDBOX_ARGS
    )
    result = await sandbox.run(list(cfg.verify), timeout=cfg.verify_limit_s)
    tail = "\n".join((result.stdout + result.stderr).splitlines()[-80:])
    return result.exit_code == 0, tail


def finish(task_id: int, status: TaskStatus, note: str) -> None:
    with session(lab().engine) as s:
        tasks.move(s, task_id, status, note)


def open_review(task_id: int, run_id: str, checkout: str, summary: str, verify_tail: str, started: str) -> None:
    """Commit, record the run, and put a code review in front of a person: one transaction for the rows."""
    from datetime import datetime

    commit = git.commit(Path(checkout), f"Task #{task_id}")
    stat = git.diff_stat(Path(checkout))
    patch = git.git(Path(checkout), "diff", "main...HEAD")
    proposal = {
        "task_id": task_id,
        "branch": git.branch_name(task_id),
        "commit": commit,
        "summary": summary,
        "diff_stat": stat,
        "diff": patch,
        "verify_tail": verify_tail,
    }
    cfg = lab()
    with session(cfg.engine) as s:
        if s.get(Run, run_id) is None:
            s.add(
                Run(
                    id=run_id,
                    function="coder",
                    version="coder-1",
                    model=cfg.model_name,
                    input={"task_id": task_id},
                    output={"summary": summary, "commit": commit},
                    status="succeeded",
                    subject=f"task:{task_id}",
                    started_at=datetime.fromisoformat(started),
                    finished_at=now(),
                )
            )
            s.flush()
            s.add(Review(run_id=run_id, function=CODE_REVIEW, item=str(task_id), proposed=proposal))
        tasks.move(s, task_id, "in_review", summary)


@DBOS.workflow(name="code_task")
async def code_task(task_id: int) -> str:
    """One attempt at a task. Any error the attempt does not handle itself fails the task, with the error in its note,
    so nothing is left running."""
    try:
        return await _attempt(task_id)
    except Exception as exc:
        await DBOS.run_step_async(None, fail_running, task_id, f"{type(exc).__name__}: {exc}")
        raise


def fail_running(task_id: int, note: str) -> None:
    with session(lab().engine) as s:
        task = s.get(Task, task_id)
        if task is not None and task.status == "running":
            tasks.move(s, task_id, "failed", note[-2000:])


async def _attempt(task_id: int) -> str:
    cfg = lab()
    run_id = DBOS.workflow_id or ""
    started = await DBOS.run_step_async(None, now_iso)
    spec, note = await DBOS.run_step_async(None, start_task, task_id)
    checkout = await DBOS.run_step_async(None, prepare, task_id, run_id[-8:])
    agent = coder_agent(cfg.model, Path(checkout))
    prompt = render(TaskSpec.model_validate(spec), note)

    history: list[ModelMessage] | None = None
    tail = ""
    for attempt in ("first", "repair"):
        try:
            history, answer = await implement(agent, prompt, history, cfg.settings.coder_limit_s)
        except TimeoutError:
            await DBOS.run_step_async(None, finish, task_id, "failed", "the coder ran past its time limit")
            return "failed"
        if isinstance(answer, NeedsDesign):
            note_text = f"{answer.question}\nOptions:\n" + "\n".join(f"- {o}" for o in answer.options)
            await DBOS.run_step_async(None, finish, task_id, "needs_design", note_text)
            return "needs_design"
        problems = await DBOS.run_step_async(None, check_scope, checkout, spec)
        if problems:
            if attempt == "first":
                prompt = "The scope guard refused your change. Undo these and finish again:\n" + "\n".join(problems)
                continue
            await DBOS.run_step_async(None, finish, task_id, "failed", "Out of scope:\n" + "\n".join(problems))
            return "failed"
        ok, tail = await DBOS.run_step_async(None, verify, checkout)
        if ok:
            await DBOS.run_step_async(None, open_review, task_id, run_id, checkout, answer.summary, tail, started)
            return "in_review"
        prompt = f"`{' '.join(cfg.settings.verify)}` failed. Fix it; the end of its output:\n{tail}"
    await DBOS.run_step_async(None, finish, task_id, "failed", "verify failed after its repair:\n" + tail)
    return "failed"


def land_after_review(review_id: str) -> None:
    """Called once a code review is decided: accept lands the branch; reject sends the task back with the reason."""
    cfg = lab()
    with session(cfg.engine) as s:
        review = s.get(Review, uuid.UUID(review_id))
        assert review is not None and review.function == CODE_REVIEW
        task_id = int(review.proposed["task_id"])
        if review.status == "rejected":
            tasks.move(s, task_id, "ready", review.reason)
            return
        checkout = next(cfg.settings.worktrees.glob(f"task-{task_id}-*"), None)
        if checkout is not None:
            git.remove_worktree(cfg.settings.repo, checkout)
        try:
            git.land(cfg.settings.repo, task_id, push=cfg.settings.push)
        except git.GitError as exc:
            tasks.move(s, task_id, "ready", f"Could not land on main ({exc}); redo it on the current main.")
            return
        tasks.move(s, task_id, "done")
