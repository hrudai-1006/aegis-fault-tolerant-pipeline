"""CLI entrypoint for Aegis (real-time)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from rich.console import Console

from .config import settings
from .graph import AegisPipeline
from .eval import run_eval, save_eval, run_eval_suite
from .tracing import load_trace, summarize_trace

console = Console()


def cmd_run(args):
    pipe = AegisPipeline(
        topic=args.topic or settings.default_topic,
        fault_rate=args.fault_rate,
        fault_seed=args.seed,
        recovery_enabled=not args.no_recovery,
        forced_faults=[tuple(x.split(",")) for x in args.forced] if args.forced else [],
        mode=args.mode,
        trace_dir=settings.trace_dir,
    )
    final = pipe.run()
    console.print(f"[bold]Final status:[/bold] {final.get('final_status')}")
    console.print(f"Audit verdict: {final.get('audit_verdict')}")
    console.print(f"Attempts: analyst={final.get('analyst_attempts')} writer={final.get('writer_attempts')} auditor={final.get('audit_attempts')}")
    console.print(f"Trace: {pipe.tracer.flush()}")


def cmd_eval(args):
    cases = None
    p = Path("data/eval_cases.jsonl")
    if p.exists():
        cases = [json.loads(line) for line in p.read_text().splitlines() if line.strip()]
    if args.baseline:
        summary = run_eval_suite(cases, recovery_enabled=False, mode=args.mode) if cases else run_eval(mode=args.mode, recovery_enabled=False)
    else:
        summary = run_eval(mode=args.mode, cases=cases)
    path = save_eval(summary)
    console.print(f"Recovery rate: {summary['recovery_rate']:.2%} ({summary['recovered_runs']}/{summary['n_runs']})")
    console.print(f"Fail-closed accuracy: {summary.get('fail_closed_accuracy', 'n/a')}")
    console.print(f"Saved: {path}")


def cmd_serve(args):
    import uvicorn
    uvicorn.run("aegis.api:app", host=args.host, port=args.port, reload=args.reload, app_dir="src")


def cmd_health(args):
    from .tools import make_llm
    llm = make_llm(args.mode)
    ok, msg = llm.health()
    console.print(f"LLM health: {'OK' if ok else 'FAIL'} - {msg}")
    console.print(f"Base URL: {settings.llm_base_url}")
    console.print(f"Model: {settings.llm_model}")


def cmd_inspect(args):
    # resolve trace
    path = None
    if Path(args.trace_id).exists():
        path = args.trace_id
    else:
        cand = Path(settings.trace_dir) / f"trace_{args.trace_id}.jsonl"
        if cand.exists():
            path = str(cand)
        else:
            for p in Path(settings.trace_dir).glob("trace_*.jsonl"):
                if args.trace_id in p.name:
                    path = str(p)
                    break
    if not path:
        console.print(f"[red]trace not found: {args.trace_id}[/red]")
        sys.exit(1)
    records = load_trace(path)
    console.print(json.dumps(summarize_trace(records), indent=2))
    for r in records:
        console.print(f"{r.get('node'):18} {r.get('status'):10} {r.get('latency_ms'):8}ms {r.get('fault_injected') or ''}")


def main():
    parser = argparse.ArgumentParser(prog="aegis")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("run")
    p.add_argument("--topic", type=str, default=None)
    p.add_argument("--fault-rate", type=float, default=settings.fault_rate)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--mode", type=str, default="live", choices=["live"])
    p.add_argument("--no-recovery", action="store_true")
    p.add_argument("--forced", action="append", default=[], help="forced fault as tool,fault")
    p.set_defaults(func=cmd_run)

    e = sub.add_parser("eval")
    e.add_argument("--mode", type=str, default="live", choices=["live"])
    e.add_argument("--baseline", action="store_true")
    p.set_defaults(func=cmd_eval)
    e.set_defaults(func=cmd_eval)

    s = sub.add_parser("serve")
    s.add_argument("--host", type=str, default="0.0.0.0")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--reload", action="store_true")
    s.set_defaults(func=cmd_serve)

    h = sub.add_parser("health")
    h.add_argument("--mode", type=str, default="live", choices=["live"])
    h.set_defaults(func=cmd_health)

    i = sub.add_parser("inspect")
    i.add_argument("trace_id")
    i.set_defaults(func=cmd_inspect)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
