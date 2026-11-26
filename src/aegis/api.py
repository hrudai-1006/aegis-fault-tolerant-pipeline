"""FastAPI service exposing Aegis pipeline (real-time)."""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field

from .config import settings
from .graph import AegisPipeline
from .eval import run_eval, run_eval_suite, save_eval
from .tracing import list_traces, load_trace, summarize_trace

app = FastAPI(title="Aegis Fault-Tolerant Multi-Agent Pipeline", version="1.0.0")

RUNS: Dict[str, Dict[str, Any]] = {}


class RunRequest(BaseModel):
    topic: Optional[str] = None
    fault_rate: float = Field(default=0.15, ge=0.0, le=1.0)
    fault_seed: int = 0
    forced_faults: List[List[str]] = Field(default_factory=list)
    recovery_enabled: bool = True
    mode: str = "live"


class EvalRequest(BaseModel):
    mode: str = "live"
    baseline: bool = False


@app.get("/health")
def health():
    # real-time readiness: attempt a 1-token probe
    from .tools import make_llm
    try:
        llm = make_llm("live")
        ok, msg = llm.health()
    except Exception as e:
        ok, msg = False, str(e)[:200]
    return {"status": "ok" if ok else "degraded", "live_available": settings.live_available,
            "model": settings.llm_model, "fallback": settings.llm_fallback_model,
            "probe": msg, "version": "1.0.0"}


@app.post("/run")
@app.post("/runs")
def create_run(req: RunRequest):
    run_id = str(uuid.uuid4())[:8]
    topic = req.topic or settings.default_topic
    forced = [tuple(x) for x in req.forced_faults] if req.forced_faults else []
    pipe = AegisPipeline(
        topic=topic, run_id=run_id, fault_rate=req.fault_rate, fault_seed=req.fault_seed,
        recovery_enabled=req.recovery_enabled, forced_faults=forced, mode=req.mode,
        trace_dir=settings.trace_dir,
    )
    final = pipe.run()
    summary = {
        "run_id": run_id,
        "topic": topic,
        "final_status": final.get("final_status"),
        "audit_verdict": final.get("audit_verdict"),
        "agent_status": final.get("agent_status"),
        "metrics": final.get("metrics"),
        "recovery_events": final.get("recovery_events"),
        "errors": final.get("errors"),
        "trace_summary": pipe.tracer.summary(),
        "model": settings.llm_model,
        "latency_ms": pipe.tracer.summary()["total_latency_ms"],
        "tokens": pipe.tracer.summary()["total_tokens"],
    }
    RUNS[run_id] = {"final": final, "summary": summary, "trace": pipe.tracer.records, "trace_file": pipe.tracer.flush()}
    return summary


@app.post("/run/stream")
def run_stream(req: RunRequest):
    run_id = str(uuid.uuid4())[:8]
    topic = req.topic or settings.default_topic
    forced = [tuple(x) for x in req.forced_faults] if req.forced_faults else []

    queue: asyncio.Queue = asyncio.Queue()
    loop = asyncio.get_event_loop()

    def cb(event):
        loop.call_soon_threadsafe(queue.put_nowait, event)

    def worker():
        try:
            pipe = AegisPipeline(
                topic=topic, run_id=run_id, fault_rate=req.fault_rate, fault_seed=req.fault_seed,
                recovery_enabled=req.recovery_enabled, forced_faults=forced, mode=req.mode,
                trace_dir=settings.trace_dir, event_callback=cb,
            )
            final = pipe.run()
            cb({"type": "done", "run_id": run_id, "final_status": final.get("final_status"),
                "audit_verdict": final.get("audit_verdict"), "trace_file": pipe.tracer.flush(),
                "trace_summary": pipe.tracer.summary()})
        except Exception as e:
            cb({"type": "error", "error": str(e)})

    async def gen():
        import threading
        t = threading.Thread(target=worker, daemon=True)
        t.start()
        yield f"data: {json.dumps({'type':'start','run_id':run_id,'topic':topic})}\n\n"
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=300)
            except asyncio.TimeoutError:
                yield f"data: {json.dumps({'type':'timeout'})}\n\n"
                break
            yield f"data: {json.dumps(event)}\n\n"
            if event.get("type") in ("done", "error"):
                break

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/runs/{run_id}")
def get_run(run_id: str):
    if run_id not in RUNS:
        raise HTTPException(status_code=404, detail="run not found")
    return RUNS[run_id]["summary"]


@app.get("/runs/{run_id}/trace")
def get_run_trace(run_id: str):
    if run_id not in RUNS:
        raise HTTPException(status_code=404, detail="run not found")
    return {"run_id": run_id, "events": RUNS[run_id]["trace"]}


@app.get("/traces")
def get_traces():
    return {"traces": list_traces(settings.trace_dir)}


@app.get("/traces/{trace_id}")
def get_trace(trace_id: str):
    # trace_id may be filename or run id
    path = None
    if Path(trace_id).exists():
        path = trace_id
    else:
        candidate = Path(settings.trace_dir) / f"trace_{trace_id}.jsonl"
        if candidate.exists():
            path = str(candidate)
        else:
            # search
            for p in Path(settings.trace_dir).glob("trace_*.jsonl"):
                if trace_id in p.name:
                    path = str(p)
                    break
    if not path:
        raise HTTPException(status_code=404, detail="trace not found")
    records = load_trace(path)
    return {"trace_id": trace_id, "path": path, "summary": summarize_trace(records), "events": records}


@app.get("/eval/summary")
def eval_summary():
    p = Path("proofs/eval_results.json")
    if not p.exists():
        raise HTTPException(status_code=404, detail="no eval results")
    return json.loads(p.read_text())


@app.post("/eval")
def run_evaluation(req: EvalRequest):
    cases = None
    p = Path("data/eval_cases.jsonl")
    if p.exists():
        cases = [json.loads(line) for line in p.read_text().splitlines() if line.strip()]
    # baseline comparison: recovery disabled
    if req.baseline:
        summary = run_eval_suite(cases, recovery_enabled=False, mode=req.mode) if cases else run_eval(mode=req.mode, recovery_enabled=False)
    else:
        summary = run_eval(mode=req.mode, cases=cases)
    path = save_eval(summary)
    compact = {k: v for k, v in summary.items() if k != "per_run"}
    compact["saved_to"] = path
    return compact


@app.get("/", response_class=HTMLResponse)
def inspector():
    return HTMLResponse(INSPECTOR_HTML)


INSPECTOR_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>Aegis Live Trace Inspector</title>
<style>
:root{--bg:#0b0c0e;--fg:#e6e6e6;--muted:#8a8f98;--line:#1f2228;--accent:#7dd3fc;--warn:#fca5a5;--ok:#86efac}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:13px;line-height:1.5}
header{padding:16px 24px;border-bottom:1px solid var(--line);display:flex;justify-content:space-between;align-items:center}
h1{font-size:14px;margin:0;letter-spacing:.08em;text-transform:uppercase}
main{display:grid;grid-template-columns:320px 1fr;gap:0;height:calc(100vh - 53px)}
aside{border-right:1px solid var(--line);padding:16px;overflow:auto}
section{padding:16px;overflow:auto}
label{display:block;color:var(--muted);font-size:11px;margin:12px 0 4px;text-transform:uppercase;letter-spacing:.06em}
textarea,input{width:100%;background:#111317;color:var(--fg);border:1px solid var(--line);padding:8px;font:inherit}
button{background:var(--fg);color:var(--bg);border:0;padding:8px 12px;cursor:pointer;font:inherit;margin-top:8px}
.row{display:flex;gap:8px}
.toggle{display:flex;align-items:center;gap:6px;margin-top:8px}
.event{border-left:2px solid var(--line);padding:6px 10px;margin:4px 0;font-size:12px}
.event.fault{border-color:var(--warn)}
.event.recovery{border-color:var(--ok)}
.event.final{border-color:var(--accent);font-weight:700}
.muted{color:var(--muted)}
pre{white-space:pre-wrap;word-break:break-word;background:#111317;padding:8px;border:1px solid var(--line);max-height:240px;overflow:auto}
</style>
</head>
<body>
<header><h1>Aegis — Live Trace Inspector</h1><span class="muted">real-time SSE</span></header>
<main>
<aside>
<label>Prompt / Topic</label>
<textarea id="topic" rows="3">Autonomous AI Agent Frameworks in Enterprise: Market Size, Efficiency Gains, and 2026 Projections</textarea>
<label>Fault rate</label>
<input id="rate" type="number" step="0.05" value="0.15"/>
<label>Forced faults (JSON array of [tool,fault])</label>
<textarea id="forced" rows="2">[]</textarea>
<div class="toggle"><input id="recovery" type="checkbox" checked/> recovery enabled</div>
<button onclick="run()">Run live</button>
<label>Trace id</label>
<input id="traceid" placeholder="run id or filename"/>
<button onclick="loadTrace()">Load trace</button>
<div id="status" class="muted" style="margin-top:12px"></div>
</aside>
<section>
<div id="events"></div>
<label>Trace summary</label>
<pre id="summary"></pre>
<label>Raw JSONL</label>
<pre id="raw"></pre>
</section>
</main>
<script>
function run(){
  const events=document.getElementById('events'); events.innerHTML='';
  const status=document.getElementById('status'); status.textContent='connecting...';
  const body={topic:document.getElementById('topic').value,fault_rate:parseFloat(document.getElementById('rate').value),
    forced_faults:JSON.parse(document.getElementById('forced').value||'[]'),recovery_enabled:document.getElementById('recovery').checked};
  const es=new EventSource('/run/stream?'+new URLSearchParams());
  // EventSource cannot POST; use fetch streaming instead
  fetch('/run/stream',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
    .then(async r=>{
      const reader=r.body.getReader(); const dec=new TextDecoder(); let buf='';
      while(true){const {done,value}=await reader.read(); if(done) break; buf+=dec.decode(value,{stream:true});
        const parts=buf.split('\n\n'); buf=parts.pop();
        for(const p of parts){ if(!p.startsWith('data:')) continue; const d=JSON.parse(p.slice(5));
          const el=document.createElement('div'); el.className='event';
          if(d.type==='fault') el.classList.add('fault');
          if(d.type==='node_end' && (d.status==='RECOVERED')) el.classList.add('recovery');
          if(d.type==='final'||d.type==='done') el.classList.add('final');
          el.textContent=JSON.stringify(d); events.appendChild(el);
          if(d.type==='done'){ status.textContent='done '+d.final_status; document.getElementById('traceid').value=d.run_id;
            loadTrace(d.run_id);}
        }
      }
    }).catch(e=>status.textContent='error '+e);
}
async function loadTrace(){
  const id=document.getElementById('traceid').value.trim(); if(!id) return;
  const r=await fetch('/traces/'+encodeURIComponent(id)); const d=await r.json();
  document.getElementById('summary').textContent=JSON.stringify(d.summary,null,2);
  document.getElementById('raw').textContent=(d.events||[]).map(e=>JSON.stringify(e)).join('\n');
}
</script>
</body>
</html>
"""
