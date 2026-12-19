"""Application configuration and path management for C2RS."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


class Settings(BaseSettings):
    """Centralized configuration loaded from environment variables and defaults."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Paths
    base_dir: Path = Field(default=BASE_DIR)
    input_dir: Path = Field(default=BASE_DIR / "input")
    output_dir: Path = Field(default=BASE_DIR / "output")
    workspace_dir: Path = Field(default=BASE_DIR / "workspace")
    reports_dir: Path = Field(default=BASE_DIR / "reports")

    # LLM settings
    llm_provider: str = Field(default="gemini")
    gemini_api_key: Optional[str] = Field(default=None)
    gemini_backup_api_key: Optional[str] = Field(default=None)
    gemini_model: str = Field(default="gemini-2.5-flash")
    gemini_fallback_model: Optional[str] = Field(default="gemini-3.5-flash-lite")
    llm_timeout_seconds: int = Field(default=60, ge=5, le=600)
    llm_max_retries: int = Field(default=3, ge=0, le=10)

    # Compilation & execution settings
    max_compile_retries: int = Field(default=3, ge=0, le=10)
    execution_timeout_seconds: int = Field(default=10, ge=1, le=120)
    max_memory_mb: int = Field(default=256, ge=32, le=4096)

    # Tooling overrides (optional paths)
    gcc_path: str = Field(default="gcc")
    rustc_path: str = Field(default="rustc")
    cargo_path: str = Field(default="cargo")
    clang_path: str = Field(default="clang")

    # Hybrid C2Rust / Native libclang baseline integration
    # baseline_engine: "native" (default, 100% Windows), "auto" (c2rust then native), "c2rust", or "none"
    baseline_engine: str = Field(default="native")
    enable_c2rust_baseline: bool = Field(default=True)
    c2rust_path: str = Field(
        default=r"C:\Users\manoj\OneDrive\Documents\c2rust-master\target\release\c2rust"
    )
    use_wsl_for_c2rust: bool = Field(default=True)

    # Logging
    log_level: str = Field(default="INFO")

    def ensure_directories(self) -> None:
        """Create required runtime directories if they do not exist."""
        for directory in (
            self.input_dir,
            self.output_dir,
            self.workspace_dir,
            self.reports_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)


def configure_logging(level: str = "INFO") -> logging.Logger:
    """Configure structured logging for the migration system."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(
        level=numeric_level,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    return logging.getLogger("c2rs")
