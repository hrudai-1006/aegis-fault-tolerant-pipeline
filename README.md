# Aegis: Fault-Tolerant Multi-Agent Pipeline

LangGraph + Gemini API + FastAPI • Google DeepMind Hackathon Oct 2026

A stateful 4-agent pipeline (research → analyst → writer → auditor) with two forced-failure recovery loops, self-reflection checkpoints, a tracing/eval harness, and a FastAPI service.

## Features
- **Stateful LangGraph pipeline** with `MemorySaver` checkpointing and conditional recovery edges.
- **Two recovery loops**: tool/data failure (missing file → inline recompute) and quality failure (auditor rejection → writer revision → re-audit).
- **Self-reflection checkpoints** after research and during audit.
- **Tracing** of per-node latency, token usage, tool payloads, state transitions (JSONL).
- **Eval harness** running 100 simulated fault scenarios → recovery rate metric.
- **FastAPI** service (`/runs`, `/eval`, `/health`).
- **Mock + live modes** (Gemini API when key available).

## Quickstart
```bash
pip install -r requirements.txt
python -m pytest -q
python scripts/run_eval.py
uvicorn aegis.api:app --app-dir src --reload
```

CLI:
```bash
PYTHONPATH=src python -m aegis.main run --mode mock
PYTHONPATH=src python -m aegis.main eval --n 100 --mode mock
```

## Proofs
See `proofs/summary.md` and `proofs/eval_results.json`. Tests in `tests/`.
