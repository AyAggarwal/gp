"""Settings come from one TOML file (default `gpai.toml`); secrets are files it names. Code never reads env vars."""

from __future__ import annotations

import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ModelSettings(Strict):
    base_url: str  # an OpenAI-compatible endpoint (vLLM on the box)
    name: str  # the served model name
    api_key_file: Path | None = None  # vLLM on the box needs none


class IssuerSettings(Strict):
    issuer: str  # e.g. https://login.microsoftonline.com/<tenant>/v2.0
    discovery: str  # the OpenID configuration URL
    audience: str  # the API's application ID
    ui_client: str  # the UI's application ID: people sign in only through it
    user_scope: str = "access_as_user"


class Settings(Strict):
    database_url: str  # postgresql+psycopg://...
    files_dir: Path = Path("data/files")  # documents, content-addressed by sha256
    model: ModelSettings
    issuers: tuple[IssuerSettings, ...] = ()


def load(path: Path = Path("gpai.toml")) -> Settings:
    with path.open("rb") as f:
        return Settings.model_validate(tomllib.load(f))


def read_secret(path: Path | None) -> str | None:
    return path.read_text().strip() if path else None
