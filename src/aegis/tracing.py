"""Real-time tracing and trace loading for Aegis."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional


class Tracer:
    def __init__(self, run_id: str, trace_dir: str = "traces"):
        self.run_id = run_id
        self.trace_dir = Path(trace_dir)
        self.trace_dir.mkdir(parents=True, exist_ok=True)
        self.records: List[Dict[str, Any]] = []

    def record(self, node: str, agent: str, status: str, started: float, ended: float,
               tokens: int = 0, model: str = "", event_type: str = "node",
               fault_injected: Optional[str] = None, recovery_action: Optional[str] = None,
               attempt: int = 1, input_preview: str = "", output_preview: str = "",
               error: Optional[str] = None, transition: str = "") -> Dict[str, Any]:
        rec: Dict[str, Any] = {
            "run_id": self.run_id,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(started)),
            "model": model,
            "node": node,
            "agent": agent,
            "event_type": event_type,
            "status": status,
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(started)),
            "ended_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(ended)),
            "duration_ms": round((ended - started) * 1000, 2),
            "latency_ms": round((ended - started) * 1000, 2),
            "attempt": attempt,
            "fault_injected": fault_injected,
            "recovery_action": recovery_action,
            "token_usage": tokens,
            "tokens": tokens,
            "input_preview": (input_preview or "")[:500],
            "output_preview": (output_preview or "")[:500],
            "error": error,
            "state_transition": transition,
        }
        self.records.append(rec)
        return rec

    def flush(self, filename: Optional[str] = None):
        path = self.trace_dir / (filename or f"trace_{self.run_id}.jsonl")
        with open(path, "w", encoding="utf-8") as f:
            for r in self.records:
                f.write(json.dumps(r) + "\n")
        return str(path)

    def summary(self) -> Dict[str, Any]:
        total_latency = sum(r["latency_ms"] for r in self.records)
        total_tokens = sum(r["tokens"] for r in self.records)
        return {
            "run_id": self.run_id,
            "nodes": len(self.records),
            "total_latency_ms": round(total_latency, 2),
            "total_tokens": total_tokens,
            "avg_latency_ms": round(total_latency / max(1, len(self.records)), 2),
        }


def load_trace(path: str) -> List[Dict[str, Any]]:
    records = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def summarize_trace(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not records:
        return {}
    total_latency = sum(r.get("latency_ms", 0) for r in records)
    total_tokens = sum(r.get("tokens", 0) for r in records)
    faults = [r for r in records if r.get("fault_injected")]
    recoveries = [r for r in records if r.get("recovery_action")]
    return {
        "run_id": records[0].get("run_id"),
        "events": len(records),
        "total_latency_ms": round(total_latency, 2),
        "total_tokens": total_tokens,
        "faults": len(faults),
        "recoveries": len(recoveries),
        "nodes": sorted(set(r.get("node") for r in records)),
    }


def list_traces(trace_dir: str = "traces") -> List[str]:
    p = Path(trace_dir)
    if not p.exists():
        return []
    return sorted(str(x) for x in p.glob("trace_*.jsonl"))
