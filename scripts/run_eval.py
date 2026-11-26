import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from aegis.eval import run_eval, save_eval

if __name__ == "__main__":
    summary = run_eval(n=100, fault_rate=0.15, mode="mock")
    save_eval(summary)
    print("recovery_rate", summary["recovery_rate"])
    print("recovered", summary["recovered_runs"], "/", summary["n_runs"])
