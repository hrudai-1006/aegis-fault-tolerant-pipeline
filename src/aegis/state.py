"""Shared state schema for the Aegis LangGraph pipeline."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple, TypedDict


class TraceRecord(TypedDict, total=False):
    run_id: str
    node: str
    agent: str
    status: str
    started_at: str
    ended_at: str
    latency_ms: float
    tokens: int
    input_preview: str
    output_preview: str
    error: Optional[str]
    state_transition: str


class AegisState(TypedDict, total=False):
    # inputs
    run_id: str
    topic: str
    fault_rate: float
    fault_seed: int
    max_attempts: int
    recovery_enabled: bool
    forced_faults: List[Tuple[str, str]]
    # data
    findings: List[str]
    metrics: Dict[str, Any]
    draft_report: str
    audit_verdict: str
    audit_reason: str
    # control
    analyst_attempts: int
    writer_attempts: int
    audit_attempts: int
    # stateful session reuse
    analyst_env_id: str
    analyst_prev_ix: str
    writer_env_id: str
    writer_prev_ix: str
    # status tracking
    agent_status: Dict[str, str]
    errors: List[str]
    recovery_events: List[Dict[str, Any]]
    # tracing
    trace: List[TraceRecord]
    # final
    final_status: str
    report_path: str


def initial_state(run_id: str, topic: str, fault_rate: float = 0.15, fault_seed: int = 0, max_attempts: int = 3,
                  recovery_enabled: bool = True, forced_faults=None) -> AegisState:
    return {
        "run_id": run_id,
        "topic": topic,
        "fault_rate": fault_rate,
        "fault_seed": fault_seed,
        "max_attempts": max_attempts,
        "recovery_enabled": recovery_enabled,
        "forced_faults": forced_faults or [],
        "findings": [],
        "metrics": {},
        "draft_report": "",
        "audit_verdict": "",
        "audit_reason": "",
        "analyst_attempts": 0,
        "writer_attempts": 0,
        "audit_attempts": 0,
        "analyst_env_id": "",
        "analyst_prev_ix": "",
        "writer_env_id": "",
        "writer_prev_ix": "",
        "agent_status": {
            "research-agent": "PENDING",
            "analyst-agent": "PENDING",
            "writer-agent": "PENDING",
            "auditor-agent": "PENDING",
        },
        "errors": [],
        "recovery_events": [],
        "trace": [],
        "final_status": "PENDING",
        "report_path": "",
    }
