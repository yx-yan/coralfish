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
        populate_by_name=True,
    )

    # --- server -------------------------------------------------------------------------------
    data_dir: Path = Field(default=REPO_ROOT / "data", alias="CORALFISH_DATA_DIR")
    projects_dir: Path = Field(default=Path.home() / "Coralfish", alias="CORALFISH_PROJECTS_DIR")
    host: str = Field(default="127.0.0.1", alias="CORALFISH_HOST")
    port: int = Field(default=8000, alias="CORALFISH_PORT")
    allowed_hosts: str = Field(default="localhost,127.0.0.1,testserver", alias="CORALFISH_ALLOWED_HOSTS")
    cors_origins: str = Field(default="http://localhost:5173,http://127.0.0.1:5173", alias="CORALFISH_CORS_ORIGINS")
    frontend_dist: Path = Field(default=REPO_ROOT / "frontend" / "dist", alias="CORALFISH_FRONTEND_DIST")

    # --- model access ---------------------------------------------------------------------------
    default_mode: Literal["mock", "subscription", "manual", "live"] = Field(
        default="mock", alias="CORALFISH_DEFAULT_MODE"
    )
    allow_paid_api: bool = Field(default=False, alias="CORALFISH_ALLOW_PAID_API")
    deployment: Literal["personal", "shared"] = Field(default="personal", alias="CORALFISH_DEPLOYMENT")
    claude_bin: str | None = Field(default=None, alias="CORALFISH_CLAUDE_BIN")
    codex_bin: str | None = Field(default=None, alias="CORALFISH_CODEX_BIN")
    gemini_bin: str | None = Field(default=None, alias="CORALFISH_GEMINI_BIN")
    antigravity_bin: str | None = Field(default=None, alias="CORALFISH_ANTIGRAVITY_BIN")
    mock_delay_ms: int = Field(default=12, alias="CORALFISH_MOCK_DELAY_MS")
    provider_timeout_s: float = Field(default=900.0, alias="CORALFISH_PROVIDER_TIMEOUT_S")
    provider_idle_timeout_s: float = Field(default=120.0, alias="CORALFISH_PROVIDER_IDLE_TIMEOUT_S")
    retry_backoff_s: float = Field(default=1.0, alias="CORALFISH_RETRY_BACKOFF_S")

    openai_api_key: SecretStr | None = Field(default=None, alias="OPENAI_API_KEY")
    anthropic_api_key: SecretStr | None = Field(default=None, alias="ANTHROPIC_API_KEY")
    gemini_api_key: SecretStr | None = Field(default=None, alias="GEMINI_API_KEY")
    deepseek_api_key: SecretStr | None = Field(default=None, alias="DEEPSEEK_API_KEY")
    deepseek_base_url: str = Field(default="https://api.deepseek.com", alias="DEEPSEEK_BASE_URL")
    openai_compatible_api_key: SecretStr | None = Field(default=None, alias="OPENAI_COMPATIBLE_API_KEY")
    openai_compatible_base_url: str | None = Field(default=None, alias="OPENAI_COMPATIBLE_BASE_URL")

    # --- safety -------------------------------------------------------------------------------
    max_upload_mb: int = Field(default=20, alias="CORALFISH_MAX_UPLOAD_MB")
    enable_shell: bool = Field(default=False, alias="CORALFISH_ENABLE_SHELL")

    @field_validator("projects_dir", mode="after")
    @classmethod
    def _expand_projects_dir(cls, v: Path) -> Path:
        return v.expanduser()

    @cached_property
    def db_path(self) -> Path:
        return self.data_dir / "coralfish.db"

    def allowed_host_list(self) -> list[str]:
        return [h.strip() for h in self.allowed_hosts.split(",") if h.strip()]

    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def secret_values(self) -> list[str]:
        """Every configured secret, used by the log redaction filter."""
        return [
            s.get_secret_value()
            for s in (
                self.openai_api_key,
                self.anthropic_api_key,
                self.gemini_api_key,
                self.deepseek_api_key,
                self.openai_compatible_api_key,
            )
            if s is not None and s.get_secret_value()
        ]
