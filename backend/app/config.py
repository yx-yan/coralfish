"""Runtime configuration.

All secrets come from the environment (or a local, git-ignored `.env`). Nothing in this module is
ever serialised to the frontend except booleans that say whether a provider is configured.
"""

from __future__ import annotations

from functools import cached_property
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- server -------------------------------------------------------------------------------
    data_dir: Path = Field(default=REPO_ROOT / "data", alias="RESEARCHOS_DATA_DIR")
    # Where new projects get their own folder (ADR 0009): <projects_dir>/<slug>/.
    projects_dir: Path = Field(default=Path.home() / "ResearchOS", alias="RESEARCHOS_PROJECTS_DIR")
    host: str = Field(default="127.0.0.1", alias="RESEARCHOS_HOST")
    port: int = Field(default=8000, alias="RESEARCHOS_PORT")
    allowed_hosts: str = Field(default="localhost,127.0.0.1,testserver", alias="RESEARCHOS_ALLOWED_HOSTS")
    cors_origins: str = Field(default="http://localhost:5173,http://127.0.0.1:5173", alias="RESEARCHOS_CORS_ORIGINS")
    frontend_dist: Path = Field(default=REPO_ROOT / "frontend" / "dist", alias="RESEARCHOS_FRONTEND_DIST")

    # --- model access ---------------------------------------------------------------------------
    # Modes: mock | subscription | manual | live (paid API, off unless allow_paid_api) | local (planned).
    default_mode: Literal["mock", "subscription", "manual", "live"] = Field(
        default="mock", alias="RESEARCHOS_DEFAULT_MODE"
    )
    # Paid, per-token API access is an optional extension. It is never needed and never used as a fallback.
    allow_paid_api: bool = Field(default=False, alias="RESEARCHOS_ALLOW_PAID_API")
    # "personal": one person on their own machine (loopback only). Anything else disables subscription CLIs.
    deployment: Literal["personal", "shared"] = Field(default="personal", alias="RESEARCHOS_DEPLOYMENT")
    # Optional explicit paths to the vendor CLIs (default: found on PATH).
    claude_bin: str | None = Field(default=None, alias="RESEARCHOS_CLAUDE_BIN")
    codex_bin: str | None = Field(default=None, alias="RESEARCHOS_CODEX_BIN")
    gemini_bin: str | None = Field(default=None, alias="RESEARCHOS_GEMINI_BIN")
    antigravity_bin: str | None = Field(default=None, alias="RESEARCHOS_ANTIGRAVITY_BIN")
    mock_delay_ms: int = Field(default=12, alias="RESEARCHOS_MOCK_DELAY_MS")
    # Total time allowed for one model call, and the longest silence (no answer or reasoning data).
    provider_timeout_s: float = Field(default=900.0, alias="RESEARCHOS_PROVIDER_TIMEOUT_S")
    provider_idle_timeout_s: float = Field(default=120.0, alias="RESEARCHOS_PROVIDER_IDLE_TIMEOUT_S")
    retry_backoff_s: float = Field(default=1.0, alias="RESEARCHOS_RETRY_BACKOFF_S")

    openai_api_key: SecretStr | None = Field(default=None, alias="OPENAI_API_KEY")
    anthropic_api_key: SecretStr | None = Field(default=None, alias="ANTHROPIC_API_KEY")
    gemini_api_key: SecretStr | None = Field(default=None, alias="GEMINI_API_KEY")
    deepseek_api_key: SecretStr | None = Field(default=None, alias="DEEPSEEK_API_KEY")
    deepseek_base_url: str = Field(default="https://api.deepseek.com", alias="DEEPSEEK_BASE_URL")
    openai_compatible_api_key: SecretStr | None = Field(default=None, alias="OPENAI_COMPATIBLE_API_KEY")
    openai_compatible_base_url: str | None = Field(default=None, alias="OPENAI_COMPATIBLE_BASE_URL")

    # --- safety -------------------------------------------------------------------------------
    max_upload_mb: int = Field(default=20, alias="RESEARCHOS_MAX_UPLOAD_MB")
    # Arbitrary shell execution is not implemented. The flag exists so the policy is explicit.
    enable_shell: bool = Field(default=False, alias="RESEARCHOS_ENABLE_SHELL")

    @field_validator("projects_dir", mode="after")
    @classmethod
    def _expand_projects_dir(cls, v: Path) -> Path:
        return v.expanduser()

    @cached_property
    def db_path(self) -> Path:
        return self.data_dir / "researchos.db"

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
