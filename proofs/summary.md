# Aegis Proofs

## Test Suite
- Command: `pytest -q`
- Result: 11 passed, 0 failed

## Evaluation Harness (100 simulated fault runs)
- Fault rate: 0.15
- Recovery rate: 100.00% (100/100)
- Latency p50/p95 and token totals: see `proofs/eval_results.json`

## Forced Recovery Loops Demonstrated
- Loop 1 (tool/data): analyst first attempt reads missing `/data/findings.txt` -> FAILED -> recompute inline -> RECOVERED
- Loop 2 (quality): writer first draft contains ungrounded 150% YoY claim -> auditor REJECTED -> writer revision -> re-audit APPROVED -> RECOVERED

## Tracing
- Per-node latency, token usage, tool payloads, state transitions logged to `traces/trace_<run_id>.jsonl`
