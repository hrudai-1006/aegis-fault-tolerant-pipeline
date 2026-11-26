"""Pydantic schemas for agent inputs/outputs and tool payloads."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class Finding(BaseModel):
    text: str
    source: Optional[str] = None


class ResearchOutput(BaseModel):
    findings: List[str] = Field(default_factory=list)


class MetricsOutput(BaseModel):
    cagr: Optional[float] = None
    market_2025: Optional[float] = None
    market_2026: Optional[float] = None
    market_2035: Optional[float] = None
    roi: Optional[float] = None
    notes: List[str] = Field(default_factory=list)


class AuditVerdict(BaseModel):
    verdict: str  # APPROVED | REJECTED
    reason: str = ""
    unsupported_claims: List[str] = Field(default_factory=list)


class ToolPayload(BaseModel):
    tool: str
    args: Dict[str, Any] = Field(default_factory=dict)
    result: Any = None
    error: Optional[str] = None
    latency_ms: float = 0.0


class TraceEvent(BaseModel):
    run_id: str
    node: str
    agent: str
    status: str
    latency_ms: float
    tokens: int = 0
    transition: str = ""
