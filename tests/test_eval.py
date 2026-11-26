import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest
from aegis.eval import run_eval


@pytest.mark.live
def test_eval_recovery_rate():
    cases = [{"id": f"t{i}", "topic": "autonomous AI agents enterprise market", "fault_rate": 0.0,
              "fault_seed": i, "expected_recoverable": True, "forced_faults": []} for i in range(3)]
    summary = run_eval(mode="live", cases=cases)
    assert summary["n_runs"] == 3
    assert "recovery_rate" in summary
