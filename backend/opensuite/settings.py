"""Settings read from the environment (prefix ``OPENSUITE_``)."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings of the API."""

    model_config = SettingsConfigDict(env_prefix="OPENSUITE_", env_ignore_empty=True)

    config_dir: Path = Path("config")
    probe_host: str = "host.docker.internal"
    probe_interval_s: float = Field(default=30.0, gt=0)
    probe_timeout_s: float = Field(default=3.0, gt=0)
    slow_after_s: float = Field(default=1.5, gt=0)
    probe_concurrency: int = Field(default=8, ge=1, le=64)
