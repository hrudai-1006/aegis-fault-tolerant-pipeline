"""Configuration for Aegis (real-time, env-driven)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    nvidia_api_key: Optional[str] = None
    llm_api_key: Optional[str] = None
    llm_base_url: str = "https://integrate.api.nvidia.com/v1"
    llm_model: str = "poolside/laguna-xs-2.1"
    llm_fallback_model: str = "nvidia/nemotron-3.5-bolt-e4b"
    llm_timeout: int = 60
    llm_max_retries: int = 3
    aegis_mode: str = "live"  # live only in production; tests may override
    max_attempts: int = 3
    default_topic: str = "artificial intelligence agent"
    trace_dir: str = "traces"
    ledger_file: str = "ledger.json"
    report_file: str = "report.md"
    fault_rate: float = 0.15

    @property
    def api_key(self) -> Optional[str]:
        return self.nvidia_api_key or self.llm_api_key or os.getenv("NVIDIA_API_KEY") or os.getenv("LLM_API_KEY")

    @property
    def live_available(self) -> bool:
        return bool(self.api_key and self.llm_base_url and self.llm_model)


settings = Settings()


def project_root() -> Path:
    return Path.cwd()
