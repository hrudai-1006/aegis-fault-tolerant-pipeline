import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aegis.eval import run_eval


def test_eval_recovery_rate():
    summary = run_eval(n=20, fault_rate=0.15, mode="mock")
    assert summary["recovery_rate"] >= 0.90, summary["recovery_rate"]
    assert summary["recovered_runs"] + summary["failed_runs"] == 20
