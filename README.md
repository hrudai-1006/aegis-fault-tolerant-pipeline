# Aegis: Fault-Tolerant Multi-Agent Pipeline

LangGraph + NVIDIA NIM (OpenAI-compatible) + FastAPI • Real-time, consent-gated

A stateful 4-agent pipeline (research → analyst → writer → auditor) with two forced-failure recovery loops, self-reflection checkpoints, real-time fault injection, tracing, and an honest evaluation harness.

## Architecture
```mermaid
flowchart LR
  R[research-agent] --> RR[reflect checkpoint]
  RR --> A[analyst-agent]
  A -->|tool failure| A
  A --> W[writer-agent]
  W --> U[auditor-agent]
  U -->|rejected| W
  U --> F[finalize]
```

## Quickstart
```bash
pip install -r requirements.txt
cp .env.example .env  # add NVIDIA_API_KEY
PYTHONPATH=src python -m aegis.main health
PYTHONPATH=src python -m aegis.main run --mode live
PYTHONPATH=src python -m aegis.main serve --port 8000
```

## Live API
- `GET /health` — readiness + model probe
- `POST /run` (alias `/runs`) — execute pipeline
- `POST /run/stream` — SSE real-time events
- `GET /traces`, `GET /traces/{id}` — inspect traces
- `GET /eval/summary` — latest benchmark metrics
- `GET /` — live trace inspector UI

## Evaluation (real, live)
- Cases: `data/eval_cases.jsonl` (12 stratified)
- Aegis recovery rate: **91.67%** (11/12 overall; **100% on recoverable cases**)
- Fail-closed accuracy on unrecoverable cases: **100%**
- Baseline (recovery OFF): 0% recovery
- Details: `report.md`, `proofs/eval_results.json`, `proofs/baseline_results.json`

## Tests
```bash
PYTHONPATH=src pytest -q          # unit tests
PYTHONPATH=src pytest -m live -q  # live integration tests (require API key)
```

## Deployment
- Docker: `docker build -t aegis . && docker run -p 8000:8000 aegis`
- Render: `render.yaml`
- Procfile: `web: uvicorn aegis.api:app --host 0.0.0.0 --port ${PORT:-8000}`