"""The platform's own tables: documents, runs and reviews.

- A Document is every input, stored once by hash; every quote an agent cites points into one.
- A Run is our record of one function call (DBOS only executes; this row is the history we keep).
- A Review is one decision on one draft: the action log, the label and the eval case at once.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Literal, get_args

from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


def now() -> datetime:
    return datetime.now(UTC)


def check_in(column: str, values: object) -> CheckConstraint:
    """A CHECK constraint holding a string column to exactly a Literal's values: one type, one constraint."""
    allowed = ", ".join(f"'{v}'" for v in get_args(values))
    return CheckConstraint(f"{column} IN ({allowed})", name=f"{column}_allowed")


def json_column(nullable: bool = False) -> Any:
    return Field(default=None, sa_column=Column(JSONB, nullable=nullable))


def timestamp(nullable: bool = False) -> Any:
    return Field(default_factory=now, sa_column=Column(DateTime(timezone=True), nullable=nullable))


DocumentKind = Literal["email", "pdf", "docx", "web", "csv", "text"]


class Document(SQLModel, table=True):
    __tablename__ = "documents"
    __table_args__ = (check_in("kind", DocumentKind),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    sha256: str = Field(unique=True, index=True)
    kind: str
    origin: str  # where it came from: a URL, mail:///messages/<id>, upload:<name>
    filename: str | None = None
    mime: str | None = None
    text: str  # the extracted text every quote must appear in
    pages: list[str] | None = json_column(nullable=True)  # text per page, when the source has pages
    created_at: datetime = timestamp()


RunStatus = Literal["succeeded", "failed"]


class Run(SQLModel, table=True):
    """One finished function call. Its id is the DBOS workflow id."""

    __tablename__ = "runs"
    __table_args__ = (check_in("status", RunStatus),)

    id: str = Field(primary_key=True)
    function: str = Field(index=True)
    version: str  # hash of the prompt, tool schemas and output schema
    model: str
    input: dict[str, Any] = json_column()
    output: dict[str, Any] | None = json_column(nullable=True)
    status: str
    error: str | None = None
    subject: str | None = Field(default=None, index=True)  # what the run was about, e.g. subcontractor:<id>
    started_at: datetime = timestamp()
    finished_at: datetime = timestamp()


ReviewStatus = Literal["pending", "accepted", "edited", "rejected"]


class Review(SQLModel, table=True):
    """One draft and its decision. Pending until someone (a person, or a calibrated judge) decides it."""

    __tablename__ = "reviews"
    __table_args__ = (
        check_in("status", ReviewStatus),
        CheckConstraint(
            "(status = 'pending') = (reviewer IS NULL AND decided_at IS NULL)", name="decided_has_reviewer"
        ),
        CheckConstraint("status <> 'edited' OR final IS NOT NULL", name="edited_has_final"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    run_id: str = Field(sa_column=Column(String, ForeignKey("runs.id"), nullable=False, index=True))
    function: str = Field(index=True)
    item: str = ""  # which part of the run's output this draft is ("" for the whole output)
    proposed: dict[str, Any] = json_column()
    final: dict[str, Any] | None = json_column(nullable=True)  # the edited value; None when accepted as proposed
    status: str = Field(default="pending", index=True)
    reason: str | None = None
    reviewer: str | None = None  # person:<oid> or judge:<function>@<version>
    blind: bool = False  # the reviewer answered without seeing the proposal
    seconds: float | None = None
    created_at: datetime = timestamp()
    decided_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))
