"""Alembic: the URL comes from the caller (`config.attributes["url"]`) or gpai.toml. Tables are the SQLModel classes."""

from alembic import context
from sqlalchemy import create_engine
from sqlmodel import SQLModel

import gpai.models  # noqa: F401  # registers every table on SQLModel.metadata
from runtime import settings

url = context.config.attributes.get("url") or settings.load().database_url
target_metadata = SQLModel.metadata


def include_name(name: str | None, type_: str, parent_names: object) -> bool:
    return not (type_ == "schema" and name == "dbos")  # DBOS migrates its own schema


with create_engine(url).connect() as connection:
    context.configure(connection=connection, target_metadata=target_metadata, include_name=include_name)
    with context.begin_transaction():
        context.run_migrations()
