"""Evaluation harness: run N simulated fault scenarios and compute recovery metrics."""

from __future__ import annotations

import json
import statistics
import time
from pathlib import Path
from typing import Any, Dict, List

from .graph import AegisPipeline
from .config import settings


def run_eval(n: int = 100, fault_rate: float = 0.15, base_seed: int = 42, mode: str = "mock") -> Dict[str, Any]:
    results: List[Dict[str, Any]] = []
    t0 = time.perf_counter()
    for i in range(n):
        seed = base_seed + i
        pipe = AegisPipeline(
            topic=settings.default_topic,
            run_id=f"eval_{i}",
            fault_rate=fault_rate,
            fault_seed=seed,
            max_attempts=3,
            mode=mode,
            trace_dir="traces",
        )
        final = pipe.run()
        rec = pipe.tracer.summary()
        results.append({
            "run_id": final.get("run_id"),
            "final_status": final.get("final_status"),
            "audit_verdict": final.get("audit_verdict"),
            "analyst_attempts": final.get("analyst_attempts"),
            "writer_attempts": final.get("writer_attempts"),
            "audit_attempts": final.get("audit_attempts"),
            "errors": final.get("errors", []),
            "recovery_events": final.get("recovery_events", []),
            "latency_ms": rec["total_latency_ms"],
            "tokens": rec["total_tokens"],
        })
    elapsed = time.perf_counter() - t0

    recovered = sum(1 for r in results if r["final_status"] in ("DONE", "RECOVERED"))
    recovery_rate = recovered / max(1, n)
    latencies = [r["latency_ms"] for r in results]
    tokens = [r["tokens"] for r in results]
    summary = {
        "n_runs": n,
        "fault_rate": fault_rate,
        "recovery_rate": round(recovery_rate, 4),
        "recovered_runs": recovered,
        "failed_runs": n - recovered,
        "latency_ms_p50": round(statistics.median(latencies), 2) if latencies else 0,
        "latency_ms_mean": round(statistics.mean(latencies), 2) if latencies else 0,
        "latency_ms_p95": round(sorted(latencies)[int(0.95 * (len(latencies) - 1))] if latencies else 0, 2),
        "tokens_mean": round(statistics.mean(tokens), 2) if tokens else 0,
        "tokens_total": sum(tokens),
        "wall_time_s": round(elapsed, 2),
        "per_run": results,
    }
    return summary


def save_eval(summary: Dict[str, Any], path: str = "proofs/eval_results.json"):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    return path
