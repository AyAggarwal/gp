"""Coding tasks: typed rows with a dependency graph. Claude writes them; the coder runs them; a review lands them."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator
from pydantic import Field as PydField
from sqlalchemy import CheckConstraint, Column, ForeignKey, Integer
from sqlmodel import Field, SQLModel

from runtime.models import check_in, json_column, timestamp

TaskStatus = Literal["planned", "ready", "running", "in_review", "needs_design", "done", "failed"]
ChangeKind = Literal["edit", "create", "delete"]


class FileChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str
    kind: ChangeKind

    @field_validator("path")
    @classmethod
    def relative(cls, v: str) -> str:
        if v.startswith("/") or ".." in v.split("/") or not v.strip():
            raise ValueError("a path is relative to the repository root, without '..'")
        return v


class TestSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str  # tests/apps/sourcing/test_outreach.py
    name: str  # test_send_requires_approved_review
    asserts: str = PydField(min_length=10)  # one sentence: what it proves

    @field_validator("path")
    @classmethod
    def under_tests(cls, v: str) -> str:
        if not v.startswith("tests/") or not v.endswith(".py"):
            raise ValueError("an acceptance test lives in a tests/**/*.py file")
        return v


class TaskSpec(BaseModel):
    """What a task asks for. Validated when it is written, so nothing lints it later."""

    model_config = ConfigDict(extra="forbid")
    title: str = PydField(min_length=5, max_length=120)
    goal: str = PydField(min_length=10)  # one behaviour change
    files: list[FileChange] = PydField(min_length=1)  # the only files the coder may touch, besides its tests
    acceptance: list[TestSpec] = PydField(min_length=1)
    non_goals: list[str] = []

    def allowed_paths(self) -> dict[str, ChangeKind | Literal["test"]]:
        allowed: dict[str, ChangeKind | Literal["test"]] = {f.path: f.kind for f in self.files}
        for t in self.acceptance:
            allowed.setdefault(t.path, "test")
        return allowed


class Task(SQLModel, table=True):
    __tablename__ = "tasks"
    __table_args__ = (check_in("status", TaskStatus),)

    id: int | None = Field(default=None, primary_key=True)
    title: str
    spec: dict[str, object] = json_column()  # a TaskSpec
    status: str = Field(default="planned", index=True)
    note: str | None = None  # the last outcome: a NeedsDesign question, a failure, a summary
    created_by: str
    created_at: datetime = timestamp()
    updated_at: datetime = timestamp()


class TaskBlocker(SQLModel, table=True):
    """An edge in the task graph: `task_id` waits until `blocked_by` is done."""

    __tablename__ = "task_blockers"
    __table_args__ = (CheckConstraint("task_id <> blocked_by", name="not_self"),)

    task_id: int = Field(sa_column=Column(Integer, ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True))
    blocked_by: int = Field(sa_column=Column(Integer, ForeignKey("tasks.id"), primary_key=True))
