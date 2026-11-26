"""Tracing and eval harness utilities for Aegis."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .state import TraceRecord


class Tracer:
    def __init__(self, run_id: str, trace_dir: str = "traces"):
        self.run_id = run_id
        self.trace_dir = Path(trace_dir)
        self.trace_dir.mkdir(parents=True, exist_ok=True)
        self.records: List[Dict[str, Any]] = []

    def record(self, node: str, agent: str, status: str, started: float, ended: float,
               tokens: int = 0, input_preview: str = "", output_preview: str = "",
               error: Optional[str] = None, transition: str = "") -> Dict[str, Any]:
        rec: Dict[str, Any] = {
            "run_id": self.run_id,
            "node": node,
            "agent": agent,
            "status": status,
            "started_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(started)),
            "ended_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(ended)),
            "latency_ms": round((ended - started) * 1000, 2),
            "tokens": tokens,
            "input_preview": (input_preview or "")[:200],
            "output_preview": (output_preview or "")[:200],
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


def time_node(fn: Callable, *args, **kwargs):
    s = time.perf_counter()
    try:
        out = fn(*args, **kwargs)
        return out, (time.perf_counter() - s)
    except Exception as e:
        raise
