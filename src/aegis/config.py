"""Configuration for Aegis."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    gemini_api_key: Optional[str] = None
    google_api_key: Optional[str] = None
    google_cloud_project: Optional[str] = None
    gemini_model: str = "gemini-2.0-flash"
    aegis_mode: str = "auto"  # auto | live | mock
    max_attempts: int = 3
    default_topic: str = (
        "Autonomous AI Agent Frameworks in Enterprise: Market Size, Efficiency Gains, and 2026 Projections"
    )
    trace_dir: str = "traces"
    ledger_file: str = "ledger.json"
    report_file: str = "report.md"

    @property
    def api_key(self) -> Optional[str]:
        return self.gemini_api_key or self.google_api_key or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")

    @property
    def live_available(self) -> bool:
        return bool(self.api_key) and self.aegis_mode != "mock"


settings = Settings()


def project_root() -> Path:
    return Path.cwd()
