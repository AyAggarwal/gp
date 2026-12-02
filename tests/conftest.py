"""Tests run against a real, throwaway Postgres (pytest-postgresql), migrated by Alembic like production."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from pytest_postgresql import factories
from sqlalchemy import Engine, text

from runtime import db

postgresql_proc = factories.postgresql_proc(executable="/usr/lib/postgresql/17/bin/pg_ctl")
postgresql = factories.postgresql("postgresql_proc")


@pytest.fixture
def database_url(postgresql: Any) -> str:
    info = postgresql.info
    return f"postgresql+psycopg://{info.user}:{info.password or ''}@{info.host}:{info.port}/{info.dbname}"


@pytest.fixture
def engine(database_url: str) -> Iterator[Engine]:
    cfg = Config("alembic.ini")
    cfg.attributes["url"] = database_url
    command.upgrade(cfg, "head")
    eng = db.engine(database_url)
    yield eng
    eng.dispose()


def count(engine: Engine, sql: str) -> int:
    with engine.connect() as c:
        return int(c.execute(text(sql)).scalar_one())
