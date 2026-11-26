"""CLI entrypoint for Aegis."""

from __future__ import annotations

import argparse
import json

from rich.console import Console
from rich.table import Table

from .config import settings
from .graph import AegisPipeline
from .eval import run_eval, save_eval

console = Console()


def cmd_run(args):
    pipe = AegisPipeline(
        topic=args.topic or settings.default_topic,
        fault_rate=args.fault_rate,
        fault_seed=args.seed,
        mode=args.mode,
        trace_dir=settings.trace_dir,
    )
    final = pipe.run()
    console.print(f"[bold]Final status:[/bold] {final.get('final_status')}")
    console.print(f"Audit verdict: {final.get('audit_verdict')}")
    console.print(f"Attempts: analyst={final.get('analyst_attempts')} writer={final.get('writer_attempts')} auditor={final.get('audit_attempts')}")
    console.print(f"Trace: {pipe.tracer.flush()}")
    # write ledger
    ledger = []
    try:
        with open(settings.ledger_file) as f:
            ledger = json.load(f)
    except Exception:
        ledger = []
    for e in final.get("recovery_events", []):
        ledger.append({"agent": e["agent"], "status": "RECOVERY", "note": e["detail"]})
    with open(settings.ledger_file, "w") as f:
        json.dump(ledger, f, indent=2)


def cmd_eval(args):
    summary = run_eval(n=args.n, fault_rate=args.fault_rate, mode=args.mode)
    path = save_eval(summary)
    console.print(f"Recovery rate: {summary['recovery_rate']:.2%} ({summary['recovered_runs']}/{summary['n_runs']})")
    console.print(f"Saved: {path}")


def main():
    parser = argparse.ArgumentParser(prog="aegis")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("run")
    p.add_argument("--topic", type=str, default=None)
    p.add_argument("--fault-rate", type=float, default=0.15)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--mode", type=str, default="auto", choices=["auto", "live", "mock"])
    p.set_defaults(func=cmd_run)

    e = sub.add_parser("eval")
    e.add_argument("--n", type=int, default=100)
    e.add_argument("--fault-rate", type=float, default=0.15)
    e.add_argument("--mode", type=str, default="mock", choices=["auto", "live", "mock"])
    e.set_defaults(func=cmd_eval)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
