"""The task graph, its transitions and the scope guard."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from sqlalchemy import Engine

from gpai.apps.lab import scope, tasks
from gpai.models.tasks import TaskSpec
from runtime.db import session


def spec(title: str = "Outreach drafts", files: list[dict[str, str]] | None = None) -> TaskSpec:
    return TaskSpec.model_validate(
        {
            "title": title,
            "goal": "Draft one outreach email per approved subcontractor.",
            "files": files or [{"path": "gpai/apps/sourcing/outreach.py", "kind": "create"}],
            "acceptance": [
                {
                    "path": "tests/apps/test_outreach.py",
                    "name": "test_one_draft_per_approved_sub",
                    "asserts": "each approved subcontractor gets exactly one pending draft review",
                }
            ],
        }
    )


def test_a_malformed_spec_is_refused_when_written() -> None:
    with pytest.raises(ValidationError):
        TaskSpec.model_validate({"title": "x", "goal": "y", "files": [], "acceptance": []})
    with pytest.raises(ValidationError):
        spec(files=[{"path": "../etc/passwd", "kind": "edit"}])


def test_runnable_waits_for_every_blocker_to_be_done(engine: Engine) -> None:
    with session(engine) as s:
        a = tasks.create(s, spec("Task A first"), created_by="claude")
        b = tasks.create(s, spec("Task B second"), created_by="claude", blocked_by=[a.id or 0])
        tasks.move(s, a.id or 0, "ready")
        tasks.move(s, b.id or 0, "ready")
        assert [t.title for t in tasks.runnable(s)] == ["Task A first"]
        for step in ("running", "in_review", "done"):
            tasks.move(s, a.id or 0, step)
        assert [t.title for t in tasks.runnable(s)] == ["Task B second"]


def test_cycles_and_skipped_transitions_are_refused(engine: Engine) -> None:
    with session(engine) as s:
        a = tasks.create(s, spec("Task A first"), created_by="claude")
        b = tasks.create(s, spec("Task B second"), created_by="claude", blocked_by=[a.id or 0])
        with pytest.raises(tasks.TaskError, match="cycle"):
            tasks.block(s, a.id or 0, b.id or 0)
        with pytest.raises(tasks.TaskError, match="cannot go from planned to done"):
            tasks.move(s, a.id or 0, "done")


def test_scope_guard_refuses_unlisted_files_and_wrong_kinds() -> None:
    s = spec(files=[{"path": "gpai/apps/sourcing/outreach.py", "kind": "create"}])
    ok = scope.parse_name_status("A\tgpai/apps/sourcing/outreach.py\nA\ttests/apps/test_outreach.py\n")
    assert scope.problems(s, ok) == []
    bad = scope.parse_name_status("M\tgpai/apps/sourcing/outreach.py\nM\truntime/functions.py\n")
    assert scope.problems(s, bad) == [
        "gpai/apps/sourcing/outreach.py: the task says create, the change is edit",
        "runtime/functions.py: not in the task's files (edit)",
    ]
