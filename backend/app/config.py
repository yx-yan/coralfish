"""Runtime configuration.

All secrets come from the environment (or a local, git-ignored `.env`). Nothing in this module is
ever serialised to the frontend except booleans that say whether a provider is configured.
"""

from __future__ import annotations

import logging
import os
from functools import cached_property
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
log = logging.getLogger("coralfish.config")


def _env(name: str) -> AliasChoices:
    """Read `CORALFISH_<name>`, falling back to the legacy `RESEARCHOS_<name>` name."""
    return AliasChoices(f"CORALFISH_{name}", f"RESEARCHOS_{name}")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- server -------------------------------------------------------------------------------
    data_dir: Path = Field(default=REPO_ROOT / "data", validation_alias=_env("DATA_DIR"))
    # Where new projects get their own folder (ADR 0009): <projects_dir>/<slug>/.
    projects_dir: Path = Field(default=Path.home() / "Coralfish", validation_alias=_env("PROJECTS_DIR"))
    host: str = Field(default="127.0.0.1", validation_alias=_env("HOST"))
    port: int = Field(default=8000, validation_alias=_env("PORT"))
    allowed_hosts: str = Field(default="localhost,127.0.0.1,testserver", validation_alias=_env("ALLOWED_HOSTS"))
    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173", validation_alias=_env("CORS_ORIGINS")
    )
    frontend_dist: Path = Field(default=REPO_ROOT / "frontend" / "dist", validation_alias=_env("FRONTEND_DIST"))

    # --- model access ---------------------------------------------------------------------------
    # Modes: mock | subscription | manual | live (paid API, off unless allow_paid_api) | local (planned).
    default_mode: Literal["mock", "subscription", "manual", "live"] = Field(
        default="mock", validation_alias=_env("DEFAULT_MODE")
    )
    # Paid, per-token API access is an optional extension. It is never needed and never used as a fallback.
    allow_paid_api: bool = Field(default=False, validation_alias=_env("ALLOW_PAID_API"))
    # "personal": one person on their own machine (loopback only). Anything else disables subscription CLIs.
    deployment: Literal["personal", "shared"] = Field(default="personal", validation_alias=_env("DEPLOYMENT"))
    # Optional explicit paths to the vendor CLIs (default: found on PATH).
    claude_bin: str | None = Field(default=None, validation_alias=_env("CLAUDE_BIN"))
    codex_bin: str | None = Field(default=None, validation_alias=_env("CODEX_BIN"))
    gemini_bin: str | None = Field(default=None, validation_alias=_env("GEMINI_BIN"))
    antigravity_bin: str | None = Field(default=None, validation_alias=_env("ANTIGRAVITY_BIN"))
    mock_delay_ms: int = Field(default=12, validation_alias=_env("MOCK_DELAY_MS"))
    # Total time allowed for one model call, and the longest silence (no answer or reasoning data).
    provider_timeout_s: float = Field(default=900.0, validation_alias=_env("PROVIDER_TIMEOUT_S"))
    provider_idle_timeout_s: float = Field(default=120.0, validation_alias=_env("PROVIDER_IDLE_TIMEOUT_S"))
    retry_backoff_s: float = Field(default=1.0, validation_alias=_env("RETRY_BACKOFF_S"))

    openai_api_key: SecretStr | None = Field(default=None, alias="OPENAI_API_KEY")
    anthropic_api_key: SecretStr | None = Field(default=None, alias="ANTHROPIC_API_KEY")
    gemini_api_key: SecretStr | None = Field(default=None, alias="GEMINI_API_KEY")
    deepseek_api_key: SecretStr | None = Field(default=None, alias="DEEPSEEK_API_KEY")
    deepseek_base_url: str = Field(default="https://api.deepseek.com", alias="DEEPSEEK_BASE_URL")
    openai_compatible_api_key: SecretStr | None = Field(default=None, alias="OPENAI_COMPATIBLE_API_KEY")
    openai_compatible_base_url: str | None = Field(default=None, alias="OPENAI_COMPATIBLE_BASE_URL")

    # --- safety -------------------------------------------------------------------------------
    max_upload_mb: int = Field(default=20, validation_alias=_env("MAX_UPLOAD_MB"))
    # Arbitrary shell execution is not implemented. The flag exists so the policy is explicit.
    enable_shell: bool = Field(default=False, validation_alias=_env("ENABLE_SHELL"))

    @model_validator(mode="after")
    def _warn_legacy_env(self) -> Settings:
        # Warn once per Settings instantiation when legacy RESEARCHOS_* env vars are active.
        legacy = sorted(
            k
            for k in os.environ
            if k.startswith("RESEARCHOS_") and f"CORALFISH_{k.removeprefix('RESEARCHOS_')}" not in os.environ
        )
        if legacy:
            log.warning(
                "Using legacy environment variable(s) %s; rename to CORALFISH_*.",
                ", ".join(legacy),
            )
        return self

    @field_validator("projects_dir", mode="after")
    @classmethod
    def _expand_projects_dir(cls, v: Path) -> Path:
        return v.expanduser()

    @cached_property
    def db_path(self) -> Path:
        return self.data_dir / "coralfish.db"

    @cached_property
    def workspaces_dir(self) -> Path:
        """Folders of projects created before ADR 0009 (legacy, until the human moves them)."""
        return self.data_dir / "workspaces"

    def allowed_host_list(self) -> list[str]:
        return [h.strip() for h in self.allowed_hosts.split(",") if h.strip()]

    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def secret_values(self) -> list[str]:
        """Every configured secret, used by the log redaction filter."""
        out = []
        for s in (
            self.openai_api_key,
            self.anthropic_api_key,
            self.gemini_api_key,
            self.deepseek_api_key,
            self.openai_compatible_api_key,
        ):
            if s is not None and s.get_secret_value():
                out.append(s.get_secret_value())
        return out
