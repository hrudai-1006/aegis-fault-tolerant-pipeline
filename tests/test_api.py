import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest
from fastapi.testclient import TestClient
from aegis.api import app

client = TestClient(app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert "status" in r.json()


@pytest.mark.live
def test_create_run():
    r = client.post("/runs", json={"fault_rate": 0.0, "mode": "live"})
    assert r.status_code == 200
    data = r.json()
    assert data["final_status"] in ("DONE", "RECOVERED")


@pytest.mark.live
def test_eval_endpoint():
    r = client.post("/eval", json={"mode": "live"})
    assert r.status_code == 200
    assert "recovery_rate" in r.json()
