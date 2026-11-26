import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aegis.tools import audit_check, code_execute
from aegis.faults import FaultInjector
from aegis.tracing import summarize_trace


def test_audit_rejects_ungrounded():
    v, r, u = audit_check("we have 150% YoY growth", [])
    assert v == "REJECTED"
    assert u


def test_audit_approves_grounded():
    v, r, u = audit_check("market 7.9B to 11.2B", [])
    assert v == "APPROVED"


def test_code_execute_missing_file():
    try:
        code_execute("open('/data/findings.txt').read()")
        assert False, "should raise"
    except FileNotFoundError:
        pass


def test_code_execute_runs_python():
    out = code_execute("print(__import__('json').dumps({'x': 2+2}))")
    assert out.get("x") == 4 or out.get("result") is not None or "stdout" in out


def test_fault_injector_deterministic():
    f1 = FaultInjector(seed=42, rate=1.0)
    f2 = FaultInjector(seed=42, rate=1.0)
    assert f1.maybe_fault("t") == f2.maybe_fault("t")


def test_trace_summary():
    recs = [{"run_id": "r1", "node": "n", "latency_ms": 10, "tokens": 5, "fault_injected": None, "recovery_action": None}]
    s = summarize_trace(recs)
    assert s["run_id"] == "r1"
    assert s["total_latency_ms"] == 10
