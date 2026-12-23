"""Portal settings from the environment (prefix ``OPENSUITE_``) and secrets from files.

A secret ``name`` is read from the file that ``OPENSUITE_<NAME>_FILE`` names, else from
``/run/secrets/<name>`` (where compose mounts it).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated, Any, Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    RedisDsn,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic.fields import FieldInfo
from pydantic_settings import (
    BaseSettings,
    NoDecode,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from .producers.models import ProducerKey

ENV_PREFIX = "OPENSUITE_"
SECRETS_DIR = Path("/run/secrets")
# The model of each provider while OPENSUITE_LLM_MODEL names none.
_DEFAULT_MODELS = {"anthropic": "claude-haiku-5-5", "openai": "muse-glimmer-gptq"}
_MIN_WEB_TOKEN = 32


class MissingSecretError(ValueError):
    """A secret is needed and was not provided."""


def secret_variable(name: str) -> str:
    """The variable that names the file of a secret."""
    return f"{ENV_PREFIX}{name.upper()}_FILE"


def _zone_exists(name: str) -> bool:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    return True


def read_secret(name: str) -> str | None:
    """The secret's value, or None when no file was given.

    Raises:
        ValueError: a file was given and cannot be read, or it is empty.
    """
    named = os.environ.get(secret_variable(name))
    path = Path(named) if named else SECRETS_DIR / name
    if not named and not path.is_file():
        return None
    try:
        value = path.read_text(encoding="utf-8").rstrip("\r\n")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"{secret_variable(name)}: cannot read ({type(exc).__name__})") from None
    if not value:
        raise ValueError(f"{secret_variable(name)}: the file of secret {name} is empty")
    return value


class SecretFiles(PydanticBaseSettingsSource):
    """A settings source that fills every ``SecretStr`` field from its file."""

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        """The value of one field, when it is a secret and has a file."""
        is_secret = field.annotation == SecretStr | None
        return (read_secret(field_name) if is_secret else None), field_name, False

    def __call__(self) -> dict[str, Any]:
        """Every secret that has a file."""
        found = (
            self.get_field_value(field, name)
            for name, field in self.settings_cls.model_fields.items()
        )
        return {key: value for value, key, _ in found if value is not None}


class OpLibrary(BaseModel):
    """One OpenProcessor library and the name of the secret that holds its reader key."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    slug: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    secret_name: str = Field(pattern=r"^[a-z0-9_]{1,64}$")
    key: SecretStr | None = None


def _split(value: object) -> object:
    if isinstance(value, str):
        return tuple(part.strip() for part in value.split(",") if part.strip())
    return value


class PortalSettings(BaseSettings):
    """Settings of the portal's API, worker and beat.

    Secrets are optional here so that a process without one still starts; whatever needs it asks
    with :meth:`secret`, which fails with the place to put it.
    """

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX, env_ignore_empty=True, hide_input_in_errors=True, extra="ignore"
    )

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    db_host: str = "postgres"
    db_port: int = Field(default=5432, ge=1, le=65535)
    db_name: str = "opensuite"
    db_user: str = "opensuite"
    db_password: SecretStr | None = None
    db_pool_size: int = Field(default=10, ge=1, le=50)
    db_pool_timeout_s: float = Field(default=2.0, gt=0, le=30)
    db_statement_timeout_ms: int = Field(default=2000, ge=1, le=600_000)

    redis_url: RedisDsn = RedisDsn("redis://redis:6379/0")
    session_redis_db: int = Field(default=1, ge=0, le=15)

    require_signin: bool = True
    # Set: a sign-in gate is in front of the web page. The API does not read the file.
    gate_secret_file: str = ""
    web_api_token: SecretStr | None = None
    session_max_age_s: int = Field(default=2_592_000, ge=60)
    session_secret: SecretStr | None = None
    cursor_secret: SecretStr | None = None
    tool_token_sha256: SecretStr | None = None
    household_passphrase_argon2: SecretStr | None = None

    models_dir: Path = Path("/mnt/nas/ai/models/opensuite")
    embed_model: str = "BAAI/bge-small-en-v1.5"
    embed_revision: str = ""
    embed_threads: int = Field(default=4, ge=1, le=64)
    embed_batch: int = Field(default=256, ge=1, le=2048)
    vector_index_min_rows: int = Field(default=100_000, ge=1)
    vector_index_rows_per_list: int = Field(default=500, ge=1)
    vector_index_build_threads: int = Field(default=2, ge=1, le=255)

    sync_interval_s: int = Field(default=120, ge=10)
    sync_refresh_per_pass: int = Field(default=25, ge=0, le=1000)
    sync_full_every_s: int = Field(default=86_400, ge=60)
    sync_backoff_max_s: int = Field(default=900, ge=1)
    sync_max_delete_fraction: float = Field(default=0.2, ge=0, le=1)
    sync_delete_floor: int = Field(default=3, ge=0)  # never held back at or under this many
    max_response_bytes: int = Field(default=8_388_608, ge=1024, le=67_108_864)

    enabled_producers: Annotated[tuple[ProducerKey, ...], NoDecode] = (
        "opentranscribe",
        "openaudio",
        "openprocessor",
        "ring-detector",
        "openpapers",
    )

    ot_mode: Literal["current"] = "current"
    ot_url: AnyHttpUrl = AnyHttpUrl("http://opentranscribe-api:8080")
    ot_username: str = ""
    ot_password: SecretStr | None = None
    ot_timeout_s: float = Field(default=15.0, gt=0, le=120)
    ot_max_rps: float = Field(default=5.0, gt=0, le=100)

    oa_mode: Literal["current"] = "current"
    oa_url: AnyHttpUrl = AnyHttpUrl("http://host.docker.internal:5474")
    oa_host_header: str = ""
    oa_timeout_s: float = Field(default=15.0, gt=0, le=120)
    oa_max_rps: float = Field(default=5.0, gt=0, le=100)

    op_mode: Literal["current"] = "current"
    op_url: AnyHttpUrl = AnyHttpUrl("http://openprocessor-api:4603")
    op_libraries: Annotated[tuple[OpLibrary, ...], NoDecode] = ()
    op_timeout_s: float = Field(default=15.0, gt=0, le=120)
    op_max_rps: float = Field(default=10.0, gt=0, le=100)

    ring_url: AnyHttpUrl = AnyHttpUrl("http://ring-detector-api:8000")
    ring_place: str = Field(default="", max_length=80)
    ring_timeout_s: float = Field(default=15.0, gt=0, le=120)
    ring_max_rps: float = Field(default=5.0, gt=0, le=100)

    papers_url: AnyHttpUrl = AnyHttpUrl("http://openpapers-api:8000")
    papers_timeout_s: float = Field(default=15.0, gt=0, le=120)
    papers_max_rps: float = Field(default=5.0, gt=0, le=100)

    search_candidates: int = Field(default=200, ge=1, le=1000)
    rrf_k: int = Field(default=60, ge=1)
    merge_gap_s: float = Field(default=5.0, ge=0)
    page_size: int = Field(default=20, ge=1, le=50)
    live_deadline_ms: int = Field(default=800, ge=1, le=10_000)

    llm_provider: Literal["anthropic", "openai"] = "anthropic"
    llm_url: AnyHttpUrl = AnyHttpUrl("http://vllm-glimmer-gptq:8000/v1")
    llm_model: str = ""
    llm_reasoning_effort: Literal["low", "medium", "high", "xhigh"] = "low"
    llm_api_key: SecretStr | None = None
    llm_timeout_s: float = Field(default=120.0, gt=0, le=600)
    llm_first_token_timeout_s: float = Field(default=30.0, gt=0, le=600)
    ask_max_moments: int = Field(default=12, ge=1, le=50)
    ask_concurrency: int = Field(default=2, ge=1, le=16)
    timezone: str = Field(default="", max_length=80)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Arguments first, then the environment, then the secret files."""
        return init_settings, env_settings, SecretFiles(settings_cls)

    @field_validator("enabled_producers", mode="before")
    @classmethod
    def _split_producers(cls, value: object) -> object:
        return _split(value)

    @field_validator("op_libraries", mode="before")
    @classmethod
    def _parse_libraries(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        libraries = []
        for part in value.split(","):
            if not part.strip():
                continue
            slug, _, name = part.strip().partition(":")
            library = OpLibrary(slug=slug, secret_name=name)
            key = read_secret(library.secret_name)
            libraries.append(library.model_copy(update={"key": SecretStr(key) if key else None}))
        return tuple(libraries)

    @model_validator(mode="after")
    def _libraries_are_distinct(self) -> Self:
        slugs = [library.slug for library in self.op_libraries]
        if len(set(slugs)) != len(slugs):
            raise ValueError("op_libraries: a library is listed twice")
        return self

    @model_validator(mode="after")
    def _model_of_the_provider(self) -> Self:
        self.llm_model = self.llm_model or _DEFAULT_MODELS[self.llm_provider]
        return self

    @model_validator(mode="after")
    def _household_time_zone(self) -> Self:
        if self.timezone:
            if not _zone_exists(self.timezone):
                raise ValueError("timezone: not a time zone name, such as America/New_York")
            return self
        # TZ may also hold a POSIX rule or a file's path, which name no zone here.
        system = os.environ.get("TZ", "")
        self.timezone = system if system and _zone_exists(system) else "UTC"
        return self

    @model_validator(mode="after")
    def _a_gate_needs_the_web_token(self) -> Self:
        if self.gate_secret_file and len(self.secret("web_api_token")) < _MIN_WEB_TOKEN:
            raise ValueError(f"web_api_token: needs at least {_MIN_WEB_TOKEN} characters")
        return self

    def secret(self, name: str) -> str:
        """The value of a secret that the caller cannot work without.

        Raises:
            MissingSecretError: it was not provided.
        """
        value: SecretStr | None = getattr(self, name)
        if value is None:
            raise MissingSecretError(
                f"secret {name} is not set: give {secret_variable(name)} or {SECRETS_DIR / name}"
            )
        return value.get_secret_value()
