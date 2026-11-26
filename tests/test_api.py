import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fastapi.testclient import TestClient
from aegis.api import app

client = TestClient(app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_create_run():
    r = client.post("/runs", json={"fault_rate": 0.0, "mode": "mock"})
    assert r.status_code == 200
    data = r.json()
    assert data["final_status"] in ("DONE", "RECOVERED")
    assert data["audit_verdict"] == "APPROVED"


def test_eval_endpoint():
    r = client.post("/eval", json={"n": 5, "fault_rate": 0.1, "mode": "mock"})
    assert r.status_code == 200
    assert r.json()["recovery_rate"] >= 0.8
