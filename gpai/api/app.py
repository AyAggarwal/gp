"""The HTTP API: reviews (the one write path), tasks, runs. People are signed in by Entra; everything a person
decides is recorded with their id."""

import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import Engine
from sqlmodel import Session, col, select

from gpai.api.auth import Authenticator, AuthError, Person
from gpai.apps.lab import tasks
from gpai.models.tasks import Task, TaskBlocker, TaskSpec
from runtime.models import Review, Run
from runtime.reviews import Decision, ReviewError, decide

AfterDecide = Callable[[Review], None]


class NewTask(BaseModel):
    spec: TaskSpec
    blocked_by: list[int] = []
    ready: bool = False


class TaskView(BaseModel):
    id: int
    title: str
    status: str
    note: str | None
    spec: dict[str, Any]
    blocked_by: list[int]


def create_app(
    engine: Engine,
    auth: Authenticator,
    *,
    after_decide: dict[str, AfterDecide] | None = None,
    on_ready: Callable[[], object] = lambda: None,
    ui_dist: Path | None = None,
) -> FastAPI:
    """`after_decide` maps a function name to what happens once one of its reviews is decided (code reviews land);
    `on_ready` runs when a task may have become runnable."""
    app = FastAPI(title="gpai")
    effects = after_decide or {}

    def db() -> Iterator[Session]:
        with Session(engine) as s:
            yield s  # a route that writes commits; anything else rolls back on close

    def person(authorization: Annotated[str | None, Header()] = None) -> Person:
        try:
            return auth.person(authorization)
        except AuthError as exc:
            raise HTTPException(401, str(exc)) from exc

    DB = Annotated[Session, Depends(db)]
    Me = Annotated[Person, Depends(person)]

    @app.get("/auth/config")
    def sign_in() -> dict[str, str] | None:
        """What the UI needs to sign people in: the first trusted issuer."""
        for issuer, _keys in auth.issuers.values():
            scope = f"openid profile offline_access api://{issuer.audience}/{issuer.user_scope}"
            return {"authority": issuer.issuer, "client_id": issuer.ui_client, "scope": scope}
        return None

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/me")
    def me(who: Me) -> dict[str, str]:
        return {"id": who.id, "name": who.name}

    @app.get("/api/reviews")
    def reviews(s: DB, _: Me, status: str = "pending", function: str | None = None) -> list[Review]:
        q = select(Review).where(Review.status == status)
        if function:
            q = q.where(Review.function == function)
        return list(s.exec(q.order_by(col(Review.created_at))).all())

    @app.post("/api/reviews/{review_id}/decide")
    def decide_review(review_id: uuid.UUID, decision: Decision, s: DB, who: Me) -> Review:
        try:
            review = decide(s, review_id, decision, who.reviewer)
        except ReviewError as exc:
            raise HTTPException(409, str(exc)) from exc
        s.commit()  # the decision stands before its effect starts
        s.refresh(review)
        effect = effects.get(review.function)
        if effect is not None:
            effect(review)
        return review

    @app.get("/api/runs/{run_id}")
    def run(run_id: str, s: DB, _: Me) -> Run:
        found = s.get(Run, run_id)
        if found is None:
            raise HTTPException(404, "no such run")
        return found

    @app.get("/api/tasks")
    def list_tasks(s: DB, _: Me) -> list[TaskView]:
        return [view(s, t) for t in s.exec(select(Task).order_by(col(Task.id))).all()]

    @app.post("/api/tasks")
    def create_task(new: NewTask, s: DB, who: Me) -> TaskView:
        try:
            task = tasks.create(s, new.spec, created_by=who.reviewer, blocked_by=new.blocked_by)
            if new.ready:
                tasks.move(s, task.id or 0, "ready")
        except tasks.TaskError as exc:
            raise HTTPException(409, str(exc)) from exc
        out = view(s, task)
        s.commit()
        on_ready()
        return out

    @app.post("/api/tasks/{task_id}/ready")
    def make_ready(task_id: int, s: DB, _: Me) -> TaskView:
        try:
            task = tasks.move(s, task_id, "ready")
        except tasks.TaskError as exc:
            raise HTTPException(409, str(exc)) from exc
        out = view(s, task)
        s.commit()
        on_ready()
        return out

    if ui_dist is not None and ui_dist.is_dir():
        app.mount("/assets", StaticFiles(directory=ui_dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def ui(path: str) -> FileResponse:
            if path.startswith(("api/", "auth/")):
                raise HTTPException(404, "not found")
            return FileResponse(ui_dist / "index.html")  # the UI routes every page itself

    return app


def view(s: Session, task: Task) -> TaskView:
    blockers = s.exec(select(TaskBlocker.blocked_by).where(TaskBlocker.task_id == task.id)).all()
    return TaskView(
        id=task.id or 0, title=task.title, status=task.status, note=task.note, spec=task.spec, blocked_by=list(blockers)
    )
