import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest
from aegis.graph import AegisPipeline


@pytest.mark.live
def test_pipeline_recovers():
    pipe = AegisPipeline(topic="test topic", fault_rate=0.0, fault_seed=1, mode="live", recovery_enabled=True)
    final = pipe.run()
    assert final["final_status"] in ("DONE", "RECOVERED"), final["final_status"]
    assert final["audit_verdict"] == "APPROVED"


@pytest.mark.live
def test_forced_loops_occur():
    pipe = AegisPipeline(topic="test topic", fault_rate=0.0, fault_seed=2, mode="live")
    final = pipe.run()
    assert final["analyst_attempts"] >= 2
    assert final["writer_attempts"] >= 2
    assert final["audit_attempts"] >= 2


@pytest.mark.live
def test_trace_written():
    pipe = AegisPipeline(topic="test topic", fault_rate=0.0, fault_seed=3, mode="live", trace_dir="traces")
    pipe.run()
    assert pipe.tracer.records
    node_names = [r["node"] for r in pipe.tracer.records]
    for n in ["research", "analyst", "writer", "auditor", "finalize"]:
        assert n in node_names, n
