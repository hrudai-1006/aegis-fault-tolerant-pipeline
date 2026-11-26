import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aegis.graph import AegisPipeline


def test_pipeline_recovers():
    pipe = AegisPipeline(topic="test topic", fault_rate=0.0, fault_seed=1, mode="mock")
    final = pipe.run()
    assert final["final_status"] in ("DONE", "RECOVERED"), final["final_status"]
    assert final["audit_verdict"] == "APPROVED"


def test_forced_loops_occur():
    pipe = AegisPipeline(topic="test topic", fault_rate=0.0, fault_seed=2, mode="mock")
    final = pipe.run()
    assert final["analyst_attempts"] >= 2, "Loop1 should force a retry"
    assert final["writer_attempts"] >= 2, "Loop2 should force a revision"
    assert final["audit_attempts"] >= 2, "Re-audit should occur"


def test_trace_written():
    pipe = AegisPipeline(topic="test topic", fault_rate=0.0, fault_seed=3, mode="mock", trace_dir="traces")
    pipe.run()
    assert pipe.tracer.records, "trace records should exist"
    node_names = [r["node"] for r in pipe.tracer.records]
    for n in ["research", "analyst", "writer", "auditor", "finalize"]:
        assert n in node_names, n
