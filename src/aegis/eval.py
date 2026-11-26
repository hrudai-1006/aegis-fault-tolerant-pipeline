"""Real-time evaluation harness for Aegis."""

from __future__ import annotations

import json
import statistics
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .graph import AegisPipeline
from .config import settings


def run_case(case: Dict[str, Any], recovery_enabled: bool = True, mode: str = "live") -> Dict[str, Any]:
    forced = case.get("forced_faults", [])
    pipe = AegisPipeline(
        topic=case.get("topic", settings.default_topic),
        run_id=case.get("id", "case"),
        fault_rate=case.get("fault_rate", settings.fault_rate),
        fault_seed=case.get("fault_seed", 0),
        max_attempts=case.get("max_attempts", 3),
        recovery_enabled=case.get("recovery_enabled", recovery_enabled),
        forced_faults=forced,
        mode=mode,
        trace_dir="traces",
    )
    t0 = time.perf_counter()
    final = pipe.run()
    elapsed = time.perf_counter() - t0
    rec = pipe.tracer.summary()
    return {
        "case_id": case.get("id"),
        "recovery_enabled": recovery_enabled,
        "final_status": final.get("final_status"),
        "audit_verdict": final.get("audit_verdict"),
        "expected_recoverable": case.get("expected_recoverable", True),
        "analyst_attempts": final.get("analyst_attempts"),
        "writer_attempts": final.get("writer_attempts"),
        "audit_attempts": final.get("audit_attempts"),
        "errors": final.get("errors", []),
        "recovery_events": final.get("recovery_events", []),
        "latency_ms": rec["total_latency_ms"],
        "tokens": rec["total_tokens"],
        "wall_time_s": round(elapsed, 2),
        "trace_file": pipe.tracer.flush(),
    }


def run_eval_suite(cases: List[Dict[str, Any]], recovery_enabled: bool = True, mode: str = "live") -> Dict[str, Any]:
    results = []
    t0 = time.perf_counter()
    for case in cases:
        results.append(run_case(case, recovery_enabled=recovery_enabled, mode=mode))
    elapsed = time.perf_counter() - t0
    recovered = sum(1 for r in results if r["final_status"] in ("DONE", "RECOVERED"))
    n = len(results)
    latencies = [r["latency_ms"] for r in results]
    tokens = [r["tokens"] for r in results]
    unrecoverable = [r for r in results if r.get("expected_recoverable") is False]
    recoverable = [r for r in results if r.get("expected_recoverable") is not False]
    recoverable_recovered = sum(1 for r in recoverable if r["final_status"] in ("DONE", "RECOVERED"))
    fail_closed = sum(1 for r in unrecoverable if r["final_status"] in ("FAILED", "NEEDS_HUMAN_REVIEW")) / max(1, len(unrecoverable)) if unrecoverable else 1.0
    return {
        "n_runs": n,
        "recovery_enabled": recovery_enabled,
        "recovery_rate": round(recovered / max(1, n), 4),
        "recoverable_recovery_rate": round(recoverable_recovered / max(1, len(recoverable)), 4),
        "recovered_runs": recovered,
        "recoverable_runs": len(recoverable),
        "recoverable_recovered_runs": recoverable_recovered,
        "failed_runs": n - recovered,
        "fail_closed_accuracy": round(fail_closed, 4),
        "latency_ms_p50": round(statistics.median(latencies), 2) if latencies else 0,
        "latency_ms_mean": round(statistics.mean(latencies), 2) if latencies else 0,
        "latency_ms_p95": round(sorted(latencies)[int(0.95 * (len(latencies) - 1))] if latencies else 0, 2),
        "tokens_mean": round(statistics.mean(tokens), 2) if tokens else 0,
        "tokens_total": sum(tokens),
        "wall_time_s": round(elapsed, 2),
        "per_run": results,
    }


def run_eval(n: int = 10, fault_rate: float = 0.15, mode: str = "live", cases: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    if cases is None:
        # default: load from data/eval_cases.jsonl if exists else build minimal
        path = Path("data/eval_cases.jsonl")
        if path.exists():
            cases = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        else:
            cases = [{"id": f"case_{i}", "topic": settings.default_topic, "fault_rate": fault_rate,
                      "fault_seed": 42 + i, "expected_recoverable": True} for i in range(n)]
    return run_eval_suite(cases, recovery_enabled=True, mode=mode)


def save_eval(summary: Dict[str, Any], path: str = "proofs/eval_results.json"):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    return path
