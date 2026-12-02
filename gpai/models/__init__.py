"""Every table. Importing this module registers them all on SQLModel.metadata (Alembic and tests rely on it)."""

from gpai.models import tasks
from runtime import models

__all__ = ["models", "tasks"]
