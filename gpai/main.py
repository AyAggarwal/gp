"""The composition root: it wires, and holds no behaviour.

gpai migrate            Alembic to head (DBOS migrates its own schema when it launches)
gpai serve              the API and the interactive and batch queues
gpai lab                the lab worker: the coder and landings, on the lab queue (runs as the dev user)
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

import uvicorn
from alembic import command
from alembic.config import Config
from dbos import DBOS
from pydantic_ai.models import Model
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from gpai.api.app import create_app
from gpai.api.auth import Authenticator
from gpai.apps.lab import coder, runner
from runtime import db, executor, functions, history
from runtime.functions import Catalog, Function
from runtime.settings import Settings, load, read_secret

UI_DIST = Path(__file__).parent / "ui" / "dist"

# Every function the platform runs. An app adds its functions here.
FUNCTIONS: list[Function[Any, Any]] = []


def model(settings: Settings) -> Model:
    key = read_secret(settings.model.api_key_file) or "none"
    return OpenAIChatModel(settings.model.name, provider=OpenAIProvider(base_url=settings.model.base_url, api_key=key))


def install(settings: Settings) -> Catalog:
    eng = db.engine(settings.database_url)
    catalog = Catalog(engine=eng, model=model(settings), model_name=settings.model.name)
    for fn in FUNCTIONS:
        catalog.add(fn)
    functions.install(catalog)
    return catalog


def migrate(settings: Settings) -> None:
    cfg = Config("alembic.ini")
    cfg.attributes["url"] = settings.database_url
    command.upgrade(cfg, "head")


def serve(settings: Settings, host: str, port: int) -> None:
    catalog = install(settings)
    executor.start(settings.database_url, executor_id="app", listen=["interactive", "batch"])
    DBOS.apply_schedules([history.SCHEDULE])
    app = create_app(
        catalog.engine,
        Authenticator(settings.issuers),
        after_decide={coder.CODE_REVIEW: lambda review: runner.enqueue_landing(str(review.id))},
        on_ready=lambda: runner.enqueue_runnable(catalog.engine),
        ui_dist=UI_DIST,
    )
    uvicorn.run(app, host=host, port=port)


def openapi() -> None:
    """The API's schema for the UI's typed client (gpai/ui/openapi.json)."""
    app = create_app(db.engine("postgresql+psycopg://unused@/unused"), Authenticator(()))
    print(json.dumps(app.openapi(), indent=1))


def lab(settings: Settings) -> None:
    if settings.lab is None:
        raise SystemExit("the lab worker needs a [lab] section in its settings")
    catalog = install(settings)
    coder.install(coder.Lab(catalog.engine, catalog.model, catalog.model_name, settings.lab))
    executor.start(settings.database_url, executor_id="lab", listen=["lab"])
    runner.enqueue_runnable(catalog.engine)  # anything that became runnable while no lab worker ran
    asyncio.run(_forever())


async def _forever() -> None:
    await asyncio.Event().wait()


def main() -> None:
    parser = argparse.ArgumentParser(prog="gpai")
    parser.add_argument("--config", type=Path, default=Path("gpai.toml"))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate")
    serve_cmd = sub.add_parser("serve")
    serve_cmd.add_argument("--host", default="127.0.0.1")
    serve_cmd.add_argument("--port", type=int, default=8000)
    sub.add_parser("lab")
    sub.add_parser("openapi")
    args = parser.parse_args()
    if args.command == "openapi":
        openapi()
        return
    settings = load(args.config)
    if args.command == "migrate":
        migrate(settings)
    elif args.command == "serve":
        serve(settings, args.host, args.port)
    else:
        lab(settings)


if __name__ == "__main__":
    main()
