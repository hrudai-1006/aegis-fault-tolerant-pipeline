"""FastAPI service exposing Aegis pipeline."""

from __future__ import annotations

import uuid
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .config import settings
from .graph import AegisPipeline
from .eval import run_eval, save_eval

app = FastAPI(title="Aegis Fault-Tolerant Multi-Agent Pipeline", version="1.0.0")

RUNS: Dict[str, Dict[str, Any]] = {}


class RunRequest(BaseModel):
    topic: Optional[str] = None
    fault_rate: float = Field(default=0.15, ge=0.0, le=1.0)
    fault_seed: int = 0
    mode: str = "auto"


class EvalRequest(BaseModel):
    n: int = Field(default=100, ge=1, le=1000)
    fault_rate: float = Field(default=0.15, ge=0.0, le=1.0)
    mode: str = "mock"


@app.get("/health")
def health():
    return {"status": "ok", "mode": settings.aegis_mode, "live_available": settings.live_available}


@app.post("/runs")
def create_run(req: RunRequest):
    run_id = str(uuid.uuid4())[:8]
    topic = req.topic or settings.default_topic
    pipe = AegisPipeline(
        topic=topic,
        run_id=run_id,
        fault_rate=req.fault_rate,
        fault_seed=req.fault_seed,
        mode=req.mode,
        trace_dir=settings.trace_dir,
    )
    final = pipe.run()
    summary = {
        "run_id": run_id,
        "topic": topic,
        "final_status": final.get("final_status"),
        "audit_verdict": final.get("audit_verdict"),
        "agent_status": final.get("agent_status"),
        "metrics": final.get("metrics"),
        "recovery_events": final.get("recovery_events"),
        "errors": final.get("errors"),
        "trace_summary": pipe.tracer.summary(),
    }
    RUNS[run_id] = {"final": final, "summary": summary, "trace": pipe.tracer.records}
    return summary


@app.get("/runs/{run_id}")
def get_run(run_id: str):
    if run_id not in RUNS:
        raise HTTPException(status_code=404, detail="run not found")
    return RUNS[run_id]["summary"]


@app.get("/runs/{run_id}/trace")
def get_trace(run_id: str):
    if run_id not in RUNS:
        raise HTTPException(status_code=404, detail="run not found")
    return {"run_id": run_id, "events": RUNS[run_id]["trace"]}


@app.post("/eval")
def run_evaluation(req: EvalRequest):
    summary = run_eval(n=req.n, fault_rate=req.fault_rate, mode=req.mode)
    path = save_eval(summary)
    # strip per_run for response size? keep counts
    compact = {k: v for k, v in summary.items() if k != "per_run"}
    compact["saved_to"] = path
    return compact
